"""Unit tests for Module 1: Data Ingestion."""
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from module1_ingestion import (
    _bbox_hash,
    _bbox_str,
    _cache_json,
    _load_json,
    _query_hash,
    ingest_bcc_signals,
    ingest_osm_crossing_nodes,
    ingest_osm_signal_nodes,
    ingest_osm_turn_restrictions,
    ingest_tmr_speed_limits,
)

BBOX = {"north": -27.455, "south": -27.480, "east": 153.045, "west": 153.010}

OVERPASS_SIGNALS = {
    "elements": [
        {"type": "node", "id": 1, "lat": -27.460, "lon": 153.020,
         "tags": {"highway": "traffic_signals"}},
        {"type": "node", "id": 2, "lat": -27.465, "lon": 153.030,
         "tags": {"highway": "traffic_signals"}},
    ]
}

OVERPASS_CROSSINGS = {
    "elements": [
        {"type": "node", "id": 3, "lat": -27.461, "lon": 153.021,
         "tags": {"highway": "crossing"}},
    ]
}

OVERPASS_RESTRICTIONS = {
    "elements": [
        {
            "type": "relation", "id": 10,
            "tags": {"type": "restriction", "restriction": "no_left_turn"},
            "members": [
                {"type": "way",  "ref": 100, "role": "from"},
                {"type": "node", "ref": 1,   "role": "via"},
                {"type": "way",  "ref": 200, "role": "to"},
            ],
        }
    ]
}


# Cache helpers

def test_bbox_hash_is_deterministic():
    assert _bbox_hash(BBOX) == _bbox_hash(BBOX)


def test_bbox_hash_differs_for_different_bboxes():
    other = {**BBOX, "north": -27.000}
    assert _bbox_hash(BBOX) != _bbox_hash(other)


def test_bbox_str_order():
    result = _bbox_str(BBOX)
    assert result == f"{BBOX['south']},{BBOX['west']},{BBOX['north']},{BBOX['east']}"


def test_cache_json_roundtrip(tmp_path):
    path = tmp_path / "sub" / "data.json"
    payload = {"key": [1, 2, 3], "nested": {"a": "b"}}
    _cache_json(path, payload)
    assert _load_json(path) == payload


def test_load_json_returns_none_for_missing(tmp_path):
    assert _load_json(tmp_path / "nonexistent.json") is None


def test_query_hash_differs_for_different_queries():
    assert _query_hash("query A") != _query_hash("query B")


# OSM signal nodes

@patch("module1_ingestion.requests.post")
def test_ingest_osm_signal_nodes_returns_nodes(mock_post, tmp_path):
    mock_post.return_value = MagicMock(json=MagicMock(return_value=OVERPASS_SIGNALS))
    mock_post.return_value.raise_for_status = MagicMock()

    nodes = ingest_osm_signal_nodes(BBOX, cache_dir=tmp_path)

    assert len(nodes) == 2
    assert nodes[0]["id"] == 1
    assert nodes[1]["tags"]["highway"] == "traffic_signals"


@patch("module1_ingestion.requests.post")
def test_ingest_osm_signal_nodes_caches_response(mock_post, tmp_path):
    mock_post.return_value = MagicMock(json=MagicMock(return_value=OVERPASS_SIGNALS))
    mock_post.return_value.raise_for_status = MagicMock()

    ingest_osm_signal_nodes(BBOX, cache_dir=tmp_path)
    ingest_osm_signal_nodes(BBOX, cache_dir=tmp_path)

    assert mock_post.call_count == 1   # second call served from cache


# OSM crossing nodes

@patch("module1_ingestion.requests.post")
def test_ingest_osm_crossing_nodes(mock_post, tmp_path):
    mock_post.return_value = MagicMock(json=MagicMock(return_value=OVERPASS_CROSSINGS))
    mock_post.return_value.raise_for_status = MagicMock()

    nodes = ingest_osm_crossing_nodes(BBOX, cache_dir=tmp_path)

    assert len(nodes) == 1
    assert nodes[0]["tags"]["highway"] == "crossing"


# OSM turn restrictions

@patch("module1_ingestion.requests.post")
def test_ingest_osm_turn_restrictions_only_returns_relations(mock_post, tmp_path):
    response_with_ways = {
        "elements": [
            *OVERPASS_RESTRICTIONS["elements"],
            {"type": "way",  "id": 100, "nodes": [1, 2]},
            {"type": "node", "id": 1,   "lat": -27.460, "lon": 153.020},
        ]
    }
    mock_post.return_value = MagicMock(json=MagicMock(return_value=response_with_ways))
    mock_post.return_value.raise_for_status = MagicMock()

    relations = ingest_osm_turn_restrictions(BBOX, cache_dir=tmp_path)

    assert len(relations) == 1
    assert relations[0]["type"] == "relation"
    assert relations[0]["tags"]["restriction"] == "no_left_turn"


# BCC signals

@patch("module1_ingestion.requests.get")
def test_ingest_bcc_signals_single_page(mock_get, tmp_path):
    mock_get.return_value = MagicMock(
        json=MagicMock(return_value={
            "results": [{"id": "S1", "geo_point_2d": {"lat": -27.460, "lon": 153.020}}]
        })
    )
    mock_get.return_value.raise_for_status = MagicMock()

    records = ingest_bcc_signals(BBOX, cache_dir=tmp_path)

    assert len(records) == 1
    assert records[0]["id"] == "S1"


@patch("module1_ingestion.requests.get")
def test_ingest_bcc_signals_paginates(mock_get, tmp_path):
    """Two pages: first full (100 records), second partial (1 record)."""
    page1 = {"results": [{"id": str(i)} for i in range(100)]}
    page2 = {"results": [{"id": "100"}]}
    mock_get.return_value.raise_for_status = MagicMock()
    mock_get.return_value.json.side_effect = [page1, page2]

    records = ingest_bcc_signals(cache_dir=tmp_path)

    assert len(records) == 101
    assert mock_get.call_count == 2


@patch("module1_ingestion.requests.get")
def test_ingest_bcc_signals_uses_cache(mock_get, tmp_path):
    mock_get.return_value = MagicMock(
        json=MagicMock(return_value={"results": [{"id": "S1"}]})
    )
    mock_get.return_value.raise_for_status = MagicMock()

    ingest_bcc_signals(BBOX, cache_dir=tmp_path)
    ingest_bcc_signals(BBOX, cache_dir=tmp_path)

    assert mock_get.call_count == 1


# TMR speed limits

def test_ingest_tmr_missing_csv_returns_empty(tmp_path):
    assert ingest_tmr_speed_limits(tmp_path / "no_such_file.csv") == []


def test_ingest_tmr_reads_csv(tmp_path):
    csv = tmp_path / "speed_limits.csv"
    csv.write_text("ROAD_NAME,SPEED_LIMIT\nMain St,60\nHighway 1,100\n")

    records = ingest_tmr_speed_limits(csv)

    assert len(records) == 2
    assert records[0]["ROAD_NAME"] == "Main St"
    assert records[1]["SPEED_LIMIT"] == 100


def test_ingest_tmr_handles_null_values(tmp_path):
    csv = tmp_path / "speed_limits.csv"
    csv.write_text("ROAD_NAME,SPEED_LIMIT\n,60\nHighway 1,\n")

    records = ingest_tmr_speed_limits(csv)

    assert records[0]["ROAD_NAME"] is None
    assert records[1]["SPEED_LIMIT"] is None
