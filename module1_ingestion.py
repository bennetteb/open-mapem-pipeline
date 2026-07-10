"""Module 1: Data ingestion from OSM (osmnx/Overpass), BCC Opendatasoft, and TMR CSV, with local caching."""
from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path
from typing import Any, Optional

import osmnx as ox
import pandas as pd
import requests

from config import (
    BCC_API_BASE,
    BCC_API_PAGE_SIZE,
    BCC_SIGNALS_DATASET,
    CACHE_DIR,
    DEFAULT_BBOX,
    OVERPASS_API_URL,
    OVERPASS_TIMEOUT_S,
    TMR_SPEED_CSV,
)
from schema import RawIngestionBundle

logger = logging.getLogger(__name__)

# Cache helpers

def _bbox_hash(bbox: dict[str, float]) -> str:
    key = f"{bbox['south']:.6f},{bbox['west']:.6f},{bbox['north']:.6f},{bbox['east']:.6f}"
    return hashlib.md5(key.encode()).hexdigest()[:10]


def _query_hash(query: str) -> str:
    return hashlib.md5(query.encode()).hexdigest()[:10]


def _cache_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.debug("Wrote cache: %s", path.name)


def _load_json(path: Path) -> Optional[Any]:
    if path.exists():
        logger.debug("Cache hit: %s", path.name)
        return json.loads(path.read_text(encoding="utf-8"))
    return None


# OSM road graph via osmnx

def ingest_osm_graph(
    bbox: dict[str, float],
    cache_dir: Path = CACHE_DIR,
) -> Any:
    """Download the OSM drive network as a networkx MultiDiGraph, reusing the cached GraphML for the same bbox."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    graph_path = cache_dir / f"osm_graph_{_bbox_hash(bbox)}.graphml"

    if graph_path.exists():
        logger.info("Loading cached OSM graph from %s", graph_path.name)
        return ox.load_graphml(graph_path)

    logger.info("Downloading OSM drive graph for bbox %s", bbox)
    graph = ox.graph_from_bbox(
        bbox=(bbox["west"], bbox["south"], bbox["east"], bbox["north"]),
        network_type="drive",
        truncate_by_edge=True,
    )
    ox.save_graphml(graph, graph_path)
    logger.info(
        "Saved OSM graph (%d nodes, %d edges) to %s",
        graph.number_of_nodes(), graph.number_of_edges(), graph_path.name,
    )
    return graph


# Overpass API helpers

def _overpass_query(query: str, cache_dir: Path) -> dict[str, Any]:
    """Run an Overpass query, returning the parsed JSON. Results are cached."""
    cache_path = cache_dir / f"overpass_{_query_hash(query)}.json"
    cached = _load_json(cache_path)
    if cached is not None:
        return cached

    logger.info("Querying Overpass API (hash %s)", _query_hash(query))
    resp = requests.post(
        OVERPASS_API_URL,
        data={"data": query},
        headers={"User-Agent": "open-mapem-pipeline/1.0"},
        timeout=OVERPASS_TIMEOUT_S,
    )
    resp.raise_for_status()
    data = resp.json()
    _cache_json(cache_path, data)
    return data


def _bbox_str(bbox: dict[str, float]) -> str:
    """Overpass bounding box format: south,west,north,east."""
    return f"{bbox['south']},{bbox['west']},{bbox['north']},{bbox['east']}"


def ingest_osm_signal_nodes(
    bbox: dict[str, float],
    cache_dir: Path = CACHE_DIR,
) -> list[dict[str, Any]]:
    """Fetch OSM nodes tagged highway=traffic_signals within bbox."""
    query = (
        f"[out:json][timeout:{OVERPASS_TIMEOUT_S}];\n"
        f'node["highway"="traffic_signals"]({_bbox_str(bbox)});\n'
        f"out body;\n"
    )
    elements = _overpass_query(query, cache_dir).get("elements", [])
    logger.info("Ingested %d OSM signal nodes", len(elements))
    return elements


def ingest_osm_crossing_nodes(
    bbox: dict[str, float],
    cache_dir: Path = CACHE_DIR,
) -> list[dict[str, Any]]:
    """Fetch OSM nodes tagged highway=crossing within bbox."""
    query = (
        f"[out:json][timeout:{OVERPASS_TIMEOUT_S}];\n"
        f'node["highway"="crossing"]({_bbox_str(bbox)});\n'
        f"out body;\n"
    )
    elements = _overpass_query(query, cache_dir).get("elements", [])
    logger.info("Ingested %d OSM crossing nodes", len(elements))
    return elements


def ingest_osm_turn_restrictions(
    bbox: dict[str, float],
    cache_dir: Path = CACHE_DIR,
) -> list[dict[str, Any]]:
    """Fetch OSM turn-restriction relations within bbox; recursive descent (>;) pulls member geometry, but only relation elements are returned."""
    query = (
        f"[out:json][timeout:{OVERPASS_TIMEOUT_S}];\n"
        f'relation["type"="restriction"]({_bbox_str(bbox)});\n'
        f"(._;>;);\n"
        f"out body;\n"
    )
    elements = _overpass_query(query, cache_dir).get("elements", [])
    relations = [e for e in elements if e.get("type") == "relation"]
    logger.info("Ingested %d OSM turn-restriction relations", len(relations))
    return relations


# BCC Opendatasoft REST API

def _bcc_records_all(
    dataset_id: str,
    where: Optional[str],
    cache_path: Path,
) -> list[dict[str, Any]]:
    """Paginate through every record in a BCC Opendatasoft dataset."""
    cached = _load_json(cache_path)
    if cached is not None:
        return cached

    url = f"{BCC_API_BASE}/{dataset_id}/records"
    records: list[dict[str, Any]] = []
    offset = 0

    while True:
        params: dict[str, Any] = {"limit": BCC_API_PAGE_SIZE, "offset": offset}
        if where:
            params["where"] = where

        logger.debug("BCC GET %s (offset=%d)", url, offset)
        resp = requests.get(url, params=params, timeout=30)
        resp.raise_for_status()

        batch: list[dict[str, Any]] = resp.json().get("results", [])
        records.extend(batch)

        if len(batch) < BCC_API_PAGE_SIZE:
            break

        offset += BCC_API_PAGE_SIZE
        time.sleep(0.2)   # polite delay between pages

    logger.info("Fetched %d records from BCC dataset '%s'", len(records), dataset_id)
    _cache_json(cache_path, records)
    return records


def ingest_bcc_signals(
    bbox: Optional[dict[str, float]] = None,
    cache_dir: Path = CACHE_DIR,
) -> list[dict[str, Any]]:
    """Fetch and cache all BCC traffic signal locations, then filter by bbox in Python (the v2.1 ODSQL API lacks geo operators)."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / "bcc_signals_all.json"

    records = _bcc_records_all(BCC_SIGNALS_DATASET, None, cache_path)

    if bbox:
        records = [
            r for r in records
            if (
                bbox["south"] <= r.get("geo_point_2d", {}).get("lat", 999) <= bbox["north"]
                and bbox["west"] <= r.get("geo_point_2d", {}).get("lon", 999) <= bbox["east"]
            )
        ]

    return records


# TMR speed-limit CSV

def ingest_tmr_speed_limits(
    csv_path: Path = TMR_SPEED_CSV,
) -> list[dict[str, Any]]:
    """Load TMR speed-limit data from the local CSV (download "Speed Limits - Queensland" from data.qld.gov.au to config.TMR_SPEED_CSV)."""
    if not csv_path.exists():
        logger.warning(
            "TMR speed-limits CSV not found at %s. "
            "Download from the Queensland Government open data portal and save it there. "
            "Proceeding without TMR speed data.",
            csv_path,
        )
        return []

    df = pd.read_csv(csv_path, low_memory=False)
    records = df.astype(object).where(pd.notnull(df), None).to_dict(orient="records")
    logger.info("Loaded %d TMR speed-limit records from %s", len(records), csv_path.name)
    return records


# Top-level entry point

def ingest_all(
    bbox: dict[str, float] = DEFAULT_BBOX,
    cache_dir: Path = CACHE_DIR,
    tmr_csv_path: Path = TMR_SPEED_CSV,
) -> RawIngestionBundle:
    """Run all ingestion steps and return a RawIngestionBundle for Module 2."""
    logger.info("Module 1 ingestion starting (bbox %s)", bbox)
    cache_dir.mkdir(parents=True, exist_ok=True)

    graph = ingest_osm_graph(bbox, cache_dir)
    signal_nodes = ingest_osm_signal_nodes(bbox, cache_dir)
    crossing_nodes = ingest_osm_crossing_nodes(bbox, cache_dir)
    turn_restrictions = ingest_osm_turn_restrictions(bbox, cache_dir)
    bcc_signals = ingest_bcc_signals(bbox, cache_dir)
    tmr_records = ingest_tmr_speed_limits(tmr_csv_path)

    logger.info("Module 1 ingestion complete.")
    return RawIngestionBundle(
        osm_graph=graph,
        osm_signal_nodes=signal_nodes,
        osm_crossing_nodes=crossing_nodes,
        osm_turn_restrictions=turn_restrictions,
        bcc_signals=bcc_signals,
        tmr_speed_records=tmr_records,
        bbox=bbox,
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Open MAPEM Pipeline - Module 1: data ingestion")
    parser.add_argument("--north", type=float, default=DEFAULT_BBOX["north"])
    parser.add_argument("--south", type=float, default=DEFAULT_BBOX["south"])
    parser.add_argument("--east",  type=float, default=DEFAULT_BBOX["east"])
    parser.add_argument("--west",  type=float, default=DEFAULT_BBOX["west"])
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO)

    bbox = {
        "north": args.north, "south": args.south,
        "east": args.east,   "west":  args.west,
    }
    b = ingest_all(bbox)
    print(f"OSM graph      : {b.osm_graph.number_of_nodes()} nodes, "
          f"{b.osm_graph.number_of_edges()} edges")
    print(f"Signal nodes   : {len(b.osm_signal_nodes)}")
    print(f"Crossing nodes : {len(b.osm_crossing_nodes)}")
    print(f"Turn restr.    : {len(b.osm_turn_restrictions)}")
    print(f"BCC signals    : {len(b.bcc_signals)}")
    print(f"TMR records    : {len(b.tmr_speed_records)}")
