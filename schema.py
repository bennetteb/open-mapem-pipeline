"""Internal data schema shared across all pipeline modules."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from shapely.geometry import LineString, Point


@dataclass
class OSMNode:
    osm_id: int
    lat: float
    lon: float
    tags: dict[str, Any]
    geometry: Point


@dataclass
class Road:
    osm_id: int
    name: Optional[str]
    highway: str
    lanes: Optional[int]
    maxspeed: Optional[int]
    oneway: bool
    geometry: LineString
    tags: dict[str, Any]


@dataclass
class TurnRestriction:
    osm_id: int
    restriction_type: str
    from_way_id: int
    via_node_id: int
    to_way_id: int


@dataclass
class BCCSignal:
    signal_id: str
    lat: float
    lon: float
    geometry: Point
    attributes: dict[str, Any]


@dataclass
class TMRSpeedRecord:
    road_id: Optional[str]
    road_name: Optional[str]
    speed_kmh: int
    attributes: dict[str, Any]


@dataclass
class RawIngestionBundle:
    """All raw outputs from Module 1, passed unchanged into Module 2."""
    osm_graph: Any                               # networkx MultiDiGraph from osmnx
    osm_signal_nodes: list[dict[str, Any]]       # Overpass elements (type=node)
    osm_crossing_nodes: list[dict[str, Any]]     # Overpass elements (type=node)
    osm_turn_restrictions: list[dict[str, Any]]  # Overpass elements (type=relation)
    bcc_signals: list[dict[str, Any]]            # BCC Opendatasoft records
    tmr_speed_records: list[dict[str, Any]]      # TMR CSV rows as dicts
    bbox: dict[str, float]


@dataclass
class CandidateIntersection:
    """A normalised signalised intersection candidate output by Module 2."""
    osm_node_id: int
    location: Point                              # WGS84 (lon, lat)
    osm_tags: dict[str, Any]
    approach_roads: list[Road] = field(default_factory=list)
    turn_restrictions: list[TurnRestriction] = field(default_factory=list)
    pedestrian_crossings: list[OSMNode] = field(default_factory=list)
    # BCC co-location result
    bcc_signal_id: Optional[str] = None
    bcc_location: Optional[Point] = None
    bcc_match_distance_m: Optional[float] = None
    bcc_attributes: dict[str, Any] = field(default_factory=dict)
    confirmed_signalised: bool = False
