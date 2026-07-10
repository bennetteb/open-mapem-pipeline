"""Module 2: Parses the raw Module 1 bundle into normalised CandidateIntersection objects, confirming signalised intersections by OSM/BCC spatial co-location."""
from __future__ import annotations

import logging
from typing import Any, Optional

import geopandas as gpd
import networkx as nx
from shapely.geometry import LineString, Point

from config import CROSSING_MATCH_RADIUS_M, CRS_GDA2020_MGA56, CRS_WGS84, SIGNAL_MATCH_RADIUS_M
from schema import (
    BCCSignal,
    CandidateIntersection,
    OSMNode,
    RawIngestionBundle,
    Road,
    TurnRestriction,
)

logger = logging.getLogger(__name__)


# OSM attribute parsers

def _parse_lanes(tags: dict[str, Any]) -> Optional[int]:
    """Extract lane count; handles 'lanes:forward' style values."""
    raw = tags.get("lanes")
    if raw is None:
        return None
    try:
        return int(str(raw).split(";")[0].strip())
    except (ValueError, TypeError):
        return None


def _parse_maxspeed(tags: dict[str, Any]) -> Optional[int]:
    """Parse maxspeed tag to km/h integer; handles national/urban keywords."""
    raw = tags.get("maxspeed")
    if raw is None:
        return None
    s = str(raw).lower().replace("km/h", "").replace("kph", "").strip()
    if s == "national":
        return 110
    if s == "urban":
        return 50
    try:
        return int(s)
    except ValueError:
        return None


# OSM element parsers

def parse_osm_signal_nodes(raw: list[dict[str, Any]]) -> list[OSMNode]:
    nodes = []
    for el in raw:
        if el.get("type") != "node":
            continue
        lat, lon = el["lat"], el["lon"]
        nodes.append(OSMNode(
            osm_id=el["id"],
            lat=lat,
            lon=lon,
            tags=el.get("tags", {}),
            geometry=Point(lon, lat),
        ))
    logger.debug("Parsed %d OSM signal nodes", len(nodes))
    return nodes


def parse_osm_crossing_nodes(raw: list[dict[str, Any]]) -> list[OSMNode]:
    nodes = []
    for el in raw:
        if el.get("type") != "node":
            continue
        lat, lon = el["lat"], el["lon"]
        nodes.append(OSMNode(
            osm_id=el["id"],
            lat=lat,
            lon=lon,
            tags=el.get("tags", {}),
            geometry=Point(lon, lat),
        ))
    logger.debug("Parsed %d OSM crossing nodes", len(nodes))
    return nodes


def parse_osm_roads(graph: Any) -> list[Road]:
    """Build Road objects from every edge in the osmnx MultiDiGraph."""
    roads = []
    for u, v, _key, data in graph.edges(data=True, keys=True):
        if "geometry" in data:
            geom: LineString = data["geometry"]
        else:
            u_data, v_data = graph.nodes[u], graph.nodes[v]
            geom = LineString([(u_data["x"], u_data["y"]), (v_data["x"], v_data["y"])])

        osmid = data.get("osmid")
        if osmid is None:
            logger.debug("Edge (%s->%s) has no osmid; skipping", u, v)
            continue
        if isinstance(osmid, list):
            osmid = osmid[0]

        highway = data.get("highway", "unclassified")
        if isinstance(highway, list):
            highway = highway[0]

        name = data.get("name")
        if isinstance(name, list):
            name = name[0]

        roads.append(Road(
            osm_id=osmid,
            name=name,
            highway=highway,
            lanes=_parse_lanes(data),
            maxspeed=_parse_maxspeed(data),
            oneway=bool(data.get("oneway", False)),
            geometry=geom,
            tags={k: v for k, v in data.items() if k != "geometry"},
        ))
    logger.debug("Parsed %d road segments from OSM graph", len(roads))
    return roads


def parse_osm_turn_restrictions(raw: list[dict[str, Any]]) -> list[TurnRestriction]:
    """Parse turn-restriction relations; skips any with incomplete membership."""
    restrictions = []
    for el in raw:
        if el.get("type") != "relation":
            continue
        tags = el.get("tags", {})
        members = el.get("members", [])

        from_way = next(
            (m["ref"] for m in members
             if m.get("role") == "from" and m.get("type") == "way"), None
        )
        via_node = next(
            (m["ref"] for m in members
             if m.get("role") == "via" and m.get("type") == "node"), None
        )
        to_way = next(
            (m["ref"] for m in members
             if m.get("role") == "to" and m.get("type") == "way"), None
        )

        if from_way is None or via_node is None or to_way is None:
            continue

        restrictions.append(TurnRestriction(
            osm_id=el["id"],
            restriction_type=tags.get("restriction", "unknown"),
            from_way_id=from_way,
            via_node_id=via_node,
            to_way_id=to_way,
        ))
    logger.debug("Parsed %d turn restrictions", len(restrictions))
    return restrictions


# BCC record parser

def _extract_bcc_coords(record: dict[str, Any]) -> Optional[tuple[float, float]]:
    """Return (lat, lon) from a BCC Opendatasoft record, trying common field names."""
    geo = record.get("geo_point_2d")
    if isinstance(geo, dict):
        lat = geo.get("lat") or geo.get("latitude")
        lon = geo.get("lon") or geo.get("longitude")
        if lat is not None and lon is not None:
            try:
                return float(lat), float(lon)
            except (TypeError, ValueError):
                pass

    for lat_key in ("lat", "latitude", "y"):
        for lon_key in ("lon", "longitude", "x"):
            if lat_key in record and lon_key in record:
                try:
                    return float(record[lat_key]), float(record[lon_key])
                except (TypeError, ValueError):
                    pass
    return None


def parse_bcc_signals(raw: list[dict[str, Any]]) -> list[BCCSignal]:
    signals = []
    skipped = 0
    for rec in raw:
        coords = _extract_bcc_coords(rec)
        if coords is None:
            skipped += 1
            continue
        lat, lon = coords
        signal_id = str(
            rec.get("id")
            or rec.get("signal_id")
            or rec.get("site_number")
            or rec.get("objectid")
            or id(rec)
        )
        signals.append(BCCSignal(
            signal_id=signal_id,
            lat=lat,
            lon=lon,
            geometry=Point(lon, lat),
            attributes={k: v for k, v in rec.items() if k != "geo_point_2d"},
        ))
    if skipped:
        logger.warning("Skipped %d BCC records with no usable coordinates", skipped)
    logger.debug("Parsed %d BCC signals", len(signals))
    return signals


# Spatial helpers

def _build_bcc_gdf(signals: list[BCCSignal]) -> gpd.GeoDataFrame:
    """Project BCC signals to GDA2020/MGA56 for metric distance operations."""
    return gpd.GeoDataFrame(
        [{"signal_id": s.signal_id, "attributes": s.attributes} for s in signals],
        geometry=[s.geometry for s in signals],
        crs=CRS_WGS84,
    ).to_crs(CRS_GDA2020_MGA56)


def _match_bcc_to_osm(
    osm_signal: OSMNode,
    bcc_gdf: gpd.GeoDataFrame,
) -> Optional[tuple[str, float, Point]]:
    """Return (bcc_signal_id, distance_m, bcc_wgs84_point) if the nearest BCC record is within SIGNAL_MATCH_RADIUS_M, else None."""
    if bcc_gdf.empty:
        return None

    osm_proj = (
        gpd.GeoSeries([osm_signal.geometry], crs=CRS_WGS84)
        .to_crs(CRS_GDA2020_MGA56)
        .iloc[0]
    )

    distances = bcc_gdf.geometry.distance(osm_proj)
    idx = int(distances.idxmin())
    min_dist = float(distances[idx])

    if min_dist > SIGNAL_MATCH_RADIUS_M:
        return None

    row = bcc_gdf.loc[idx]
    bcc_wgs84 = (
        gpd.GeoSeries([row.geometry], crs=CRS_GDA2020_MGA56)
        .to_crs(CRS_WGS84)
        .iloc[0]
    )
    return str(row["signal_id"]), min_dist, Point(bcc_wgs84.x, bcc_wgs84.y)


def _find_approach_roads(
    osm_node_id: int,
    graph: Any,
    all_roads: list[Road],
) -> list[Road]:
    """Return Road objects for every edge incident to osm_node_id in the graph."""
    incident: set[int] = set()
    for u, v, _key, data in graph.edges(data=True, keys=True):
        if u != osm_node_id and v != osm_node_id:
            continue
        osmid = data.get("osmid")
        if osmid is None:
            continue
        if isinstance(osmid, list):
            incident.update(osmid)
        else:
            incident.add(osmid)
    return [r for r in all_roads if r.osm_id in incident]


def _find_nearby_crossings(
    location: Point,
    crossing_nodes: list[OSMNode],
    radius_m: float = CROSSING_MATCH_RADIUS_M,
) -> list[OSMNode]:
    """Return crossing nodes within radius_m metres of the intersection."""
    if not crossing_nodes:
        return []

    loc_proj = (
        gpd.GeoSeries([location], crs=CRS_WGS84)
        .to_crs(CRS_GDA2020_MGA56)
        .iloc[0]
    )
    crossings_proj = (
        gpd.GeoSeries([c.geometry for c in crossing_nodes], crs=CRS_WGS84)
        .to_crs(CRS_GDA2020_MGA56)
    )

    return [
        node for node, geom in zip(crossing_nodes, crossings_proj)
        if loc_proj.distance(geom) <= radius_m
    ]


def _find_turn_restrictions(
    osm_node_id: int,
    restrictions: list[TurnRestriction],
) -> list[TurnRestriction]:
    return [r for r in restrictions if r.via_node_id == osm_node_id]


# Top-level entry point

def normalise(bundle: RawIngestionBundle) -> list[CandidateIntersection]:
    """Transform a RawIngestionBundle into normalised CandidateIntersection objects."""
    logger.info("Module 2 normalisation starting")

    signal_nodes = parse_osm_signal_nodes(bundle.osm_signal_nodes)
    crossing_nodes = parse_osm_crossing_nodes(bundle.osm_crossing_nodes)
    all_roads = parse_osm_roads(bundle.osm_graph)
    restrictions = parse_osm_turn_restrictions(bundle.osm_turn_restrictions)
    bcc_signals = parse_bcc_signals(bundle.bcc_signals)

    bcc_gdf = _build_bcc_gdf(bcc_signals) if bcc_signals else gpd.GeoDataFrame()

    logger.info(
        "Parsed: %d signal nodes | %d crossing nodes | %d road segments | "
        "%d turn restrictions | %d BCC signals",
        len(signal_nodes), len(crossing_nodes), len(all_roads),
        len(restrictions), len(bcc_signals),
    )

    candidates: list[CandidateIntersection] = []
    working_bcc_gdf = bcc_gdf.copy() if not bcc_gdf.empty else bcc_gdf

    for node in signal_nodes:
        candidate = CandidateIntersection(
            osm_node_id=node.osm_id,
            location=node.geometry,
            osm_tags=node.tags,
            approach_roads=_find_approach_roads(node.osm_id, bundle.osm_graph, all_roads),
            turn_restrictions=_find_turn_restrictions(node.osm_id, restrictions),
            pedestrian_crossings=_find_nearby_crossings(node.geometry, crossing_nodes),
        )

        match = _match_bcc_to_osm(node, working_bcc_gdf)
        if match:
            sig_id, dist_m, bcc_pt = match
            bcc_rec = next((s for s in bcc_signals if s.signal_id == sig_id), None)
            candidate.bcc_signal_id = sig_id
            candidate.bcc_location = bcc_pt
            candidate.bcc_match_distance_m = dist_m
            candidate.bcc_attributes = bcc_rec.attributes if bcc_rec else {}
            candidate.confirmed_signalised = True
            working_bcc_gdf = working_bcc_gdf[working_bcc_gdf["signal_id"] != sig_id]

        candidates.append(candidate)

    confirmed = sum(1 for c in candidates if c.confirmed_signalised)
    logger.info(
        "Normalisation complete: %d candidates (%d confirmed signalised by BCC match)",
        len(candidates), confirmed,
    )
    return candidates


if __name__ == "__main__":
    import argparse
    import logging as _logging

    from module1_ingestion import ingest_all

    parser = argparse.ArgumentParser(description="Open MAPEM Pipeline - Module 2: normalisation")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    _logging.basicConfig(level=_logging.DEBUG if args.verbose else _logging.INFO)

    bundle = ingest_all()
    candidates = normalise(bundle)
    confirmed = sum(1 for c in candidates if c.confirmed_signalised)
    print(f"\nCandidate intersections : {len(candidates)}")
    print(f"Confirmed (BCC match)   : {confirmed}")
    for c in candidates:
        status = "BCC+OSM" if c.confirmed_signalised else "OSM-only"
        dist = f"{c.bcc_match_distance_m:.1f}m" if c.bcc_match_distance_m else "--"
        print(
            f"  [{status:7s}] osm={c.osm_node_id} "
            f"({c.location.y:.4f},{c.location.x:.4f})  "
            f"roads={len(c.approach_roads)} "
            f"crossings={len(c.pedestrian_crossings)} "
            f"restrictions={len(c.turn_restrictions)} "
            f"bcc_dist={dist}"
        )
