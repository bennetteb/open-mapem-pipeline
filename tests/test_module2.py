"""Unit tests for Module 2: Parsing and Normalisation."""
import pytest
import networkx as nx
from shapely.geometry import LineString, Point

from module2_normalisation import (
    _extract_bcc_coords,
    _find_turn_restrictions,
    _parse_lanes,
    _parse_maxspeed,
    normalise,
    parse_bcc_signals,
    parse_osm_crossing_nodes,
    parse_osm_roads,
    parse_osm_signal_nodes,
    parse_osm_turn_restrictions,
)
from schema import RawIngestionBundle, TurnRestriction

# Shared test fixtures

RAW_SIGNAL_NODES = [
    {"type": "node", "id": 101, "lat": -27.460, "lon": 153.020,
     "tags": {"highway": "traffic_signals"}},
    {"type": "node", "id": 102, "lat": -27.465, "lon": 153.030,
     "tags": {"highway": "traffic_signals", "name": "Chapel St"}},
    {"type": "way", "id": 999, "tags": {}},   # non-node, must be ignored
]

RAW_CROSSING_NODES = [
    {"type": "node", "id": 201, "lat": -27.4601, "lon": 153.0201,
     "tags": {"highway": "crossing"}},
]

RAW_RESTRICTIONS = [
    {
        "type": "relation", "id": 301,
        "tags": {"type": "restriction", "restriction": "no_left_turn"},
        "members": [
            {"type": "way",  "ref": 10, "role": "from"},
            {"type": "node", "ref": 101, "role": "via"},
            {"type": "way",  "ref": 20, "role": "to"},
        ],
    },
    {
        "type": "relation", "id": 302,
        "tags": {"type": "restriction", "restriction": "only_straight_on"},
        "members": [
            {"type": "way",  "ref": 30, "role": "from"},
            {"type": "node", "ref": 102, "role": "via"},
            {"type": "way",  "ref": 40, "role": "to"},
        ],
    },
    {
        "type": "relation", "id": 303,
        "tags": {"type": "restriction"},
        "members": [
            {"type": "way", "ref": 50, "role": "from"},
            # missing via and to -> must be skipped
        ],
    },
]

RAW_BCC_RECORDS = [
    {"id": "BCC001", "geo_point_2d": {"lat": -27.460, "lon": 153.020},
     "location": "Test Intersection"},
    {"id": "BCC002", "lat": -27.465, "lon": 153.030},
    {"id": "BCC003"},    # no coordinates -> must be skipped
]


def _make_graph() -> nx.MultiDiGraph:
    """Minimal osmnx-style MultiDiGraph for testing."""
    G = nx.MultiDiGraph()
    G.add_node(101, x=153.020, y=-27.460)
    G.add_node(102, x=153.030, y=-27.465)
    G.add_node(103, x=153.025, y=-27.455)
    G.add_edge(101, 103, osmid=10, highway="primary", oneway=True,
               geometry=LineString([(153.020, -27.460), (153.025, -27.455)]))
    G.add_edge(103, 101, osmid=11, highway="primary", oneway=True,
               geometry=LineString([(153.025, -27.455), (153.020, -27.460)]))
    G.add_edge(102, 103, osmid=20, highway="secondary", oneway=False, lanes="2")
    return G


def _make_bundle(**overrides) -> RawIngestionBundle:
    defaults = dict(
        osm_graph=_make_graph(),
        osm_signal_nodes=RAW_SIGNAL_NODES,
        osm_crossing_nodes=RAW_CROSSING_NODES,
        osm_turn_restrictions=RAW_RESTRICTIONS,
        bcc_signals=RAW_BCC_RECORDS,
        tmr_speed_records=[],
        bbox={"north": -27.45, "south": -27.48, "east": 153.05, "west": 153.01},
    )
    return RawIngestionBundle(**{**defaults, **overrides})


# _parse_lanes

@pytest.mark.parametrize("tags,expected", [
    ({"lanes": "2"},    2),
    ({"lanes": 3},      3),
    ({"lanes": "2;1"},  2),
    ({},                None),
    ({"lanes": "abc"},  None),
])
def test_parse_lanes(tags, expected):
    assert _parse_lanes(tags) == expected


# _parse_maxspeed

@pytest.mark.parametrize("tags,expected", [
    ({"maxspeed": "60"},          60),
    ({"maxspeed": "100 km/h"},    100),
    ({"maxspeed": "national"},    110),
    ({"maxspeed": "urban"},       50),
    ({},                          None),
    ({"maxspeed": "variable"},    None),
])
def test_parse_maxspeed(tags, expected):
    assert _parse_maxspeed(tags) == expected


# parse_osm_signal_nodes

def test_parse_osm_signal_nodes_filters_non_nodes():
    result = parse_osm_signal_nodes(RAW_SIGNAL_NODES)
    assert len(result) == 2
    assert {n.osm_id for n in result} == {101, 102}


def test_parse_osm_signal_nodes_geometry():
    result = parse_osm_signal_nodes(RAW_SIGNAL_NODES)
    n101 = next(n for n in result if n.osm_id == 101)
    assert isinstance(n101.geometry, Point)
    assert n101.geometry.x == pytest.approx(153.020)
    assert n101.geometry.y == pytest.approx(-27.460)


def test_parse_osm_signal_nodes_preserves_tags():
    result = parse_osm_signal_nodes(RAW_SIGNAL_NODES)
    n102 = next(n for n in result if n.osm_id == 102)
    assert n102.tags["name"] == "Chapel St"


# parse_osm_crossing_nodes

def test_parse_osm_crossing_nodes():
    result = parse_osm_crossing_nodes(RAW_CROSSING_NODES)
    assert len(result) == 1
    assert result[0].osm_id == 201
    assert result[0].tags["highway"] == "crossing"


# parse_osm_roads

def test_parse_osm_roads_count():
    G = _make_graph()
    assert len(parse_osm_roads(G)) == G.number_of_edges()


def test_parse_osm_roads_geometry_is_linestring():
    roads = parse_osm_roads(_make_graph())
    assert all(isinstance(r.geometry, LineString) for r in roads)


def test_parse_osm_roads_reconstructs_missing_geometry():
    G = nx.MultiDiGraph()
    G.add_node(1, x=153.0, y=-27.0)
    G.add_node(2, x=153.1, y=-27.1)
    G.add_edge(1, 2, osmid=99, highway="residential", oneway=False)
    roads = parse_osm_roads(G)
    assert len(roads) == 1
    assert isinstance(roads[0].geometry, LineString)


def test_parse_osm_roads_lanes_parsed():
    roads = parse_osm_roads(_make_graph())
    r = next((r for r in roads if r.osm_id == 20), None)
    assert r is not None
    assert r.lanes == 2


def test_parse_osm_roads_osmid_list_takes_first():
    G = nx.MultiDiGraph()
    G.add_node(1, x=153.0, y=-27.0)
    G.add_node(2, x=153.1, y=-27.1)
    G.add_edge(1, 2, osmid=[5, 6, 7], highway="primary", oneway=True,
               geometry=LineString([(153.0, -27.0), (153.1, -27.1)]))
    roads = parse_osm_roads(G)
    assert roads[0].osm_id == 5


# parse_osm_turn_restrictions

def test_parse_osm_turn_restrictions_skips_incomplete():
    result = parse_osm_turn_restrictions(RAW_RESTRICTIONS)
    assert len(result) == 2


def test_parse_osm_turn_restrictions_values():
    result = parse_osm_turn_restrictions(RAW_RESTRICTIONS)
    r301 = next(r for r in result if r.osm_id == 301)
    assert r301.restriction_type == "no_left_turn"
    assert r301.from_way_id == 10
    assert r301.via_node_id == 101
    assert r301.to_way_id == 20


def test_parse_osm_turn_restrictions_ignores_non_relations():
    raw = [{"type": "way", "id": 1, "tags": {}}]
    assert parse_osm_turn_restrictions(raw) == []


# _extract_bcc_coords

@pytest.mark.parametrize("record,expected", [
    ({"geo_point_2d": {"lat": -27.46, "lon": 153.02}},  (-27.46, 153.02)),
    ({"lat": -27.46, "lon": 153.02},                    (-27.46, 153.02)),
    ({"latitude": -27.46, "longitude": 153.02},         (-27.46, 153.02)),
    ({},                                                None),
    ({"geo_point_2d": {}},                              None),
])
def test_extract_bcc_coords(record, expected):
    assert _extract_bcc_coords(record) == expected


# parse_bcc_signals

def test_parse_bcc_signals_skips_no_coords():
    result = parse_bcc_signals(RAW_BCC_RECORDS)
    assert len(result) == 2
    assert {s.signal_id for s in result} == {"BCC001", "BCC002"}


def test_parse_bcc_signals_geometry_is_point():
    result = parse_bcc_signals(RAW_BCC_RECORDS)
    assert all(isinstance(s.geometry, Point) for s in result)


def test_parse_bcc_signals_coordinates():
    result = parse_bcc_signals(RAW_BCC_RECORDS)
    s1 = next(s for s in result if s.signal_id == "BCC001")
    assert s1.lat == pytest.approx(-27.460)
    assert s1.lon == pytest.approx(153.020)


# _find_turn_restrictions

def test_find_turn_restrictions_by_via_node():
    restrictions = [
        TurnRestriction(301, "no_left_turn", 10, 101, 20),
        TurnRestriction(302, "only_straight_on", 30, 102, 40),
    ]
    result = _find_turn_restrictions(101, restrictions)
    assert len(result) == 1
    assert result[0].osm_id == 301


def test_find_turn_restrictions_empty_when_no_match():
    restrictions = [TurnRestriction(301, "no_left_turn", 10, 101, 20)]
    assert _find_turn_restrictions(999, restrictions) == []


# normalise (integration)

def test_normalise_candidate_count():
    candidates = normalise(_make_bundle())
    assert len(candidates) == 2   # 2 signal node type=node in RAW_SIGNAL_NODES


def test_normalise_confirmed_signalised_exact_match():
    """BCC001 at (-27.460,153.020) should co-locate with OSM node 101 at same coords."""
    candidates = normalise(_make_bundle())
    c101 = next(c for c in candidates if c.osm_node_id == 101)
    assert c101.confirmed_signalised is True
    assert c101.bcc_signal_id == "BCC001"
    assert c101.bcc_match_distance_m == pytest.approx(0.0, abs=1.0)


def test_normalise_second_intersection_also_confirmed():
    """BCC002 at (-27.465,153.030) should match OSM node 102."""
    candidates = normalise(_make_bundle())
    c102 = next(c for c in candidates if c.osm_node_id == 102)
    assert c102.confirmed_signalised is True
    assert c102.bcc_signal_id == "BCC002"


def test_normalise_no_bcc_data_yields_unconfirmed():
    candidates = normalise(_make_bundle(bcc_signals=[]))
    assert all(not c.confirmed_signalised for c in candidates)


def test_normalise_approach_roads_populated():
    candidates = normalise(_make_bundle())
    c101 = next(c for c in candidates if c.osm_node_id == 101)
    assert len(c101.approach_roads) > 0


def test_normalise_turn_restrictions_linked():
    candidates = normalise(_make_bundle())
    c101 = next(c for c in candidates if c.osm_node_id == 101)
    assert len(c101.turn_restrictions) == 1
    assert c101.turn_restrictions[0].restriction_type == "no_left_turn"


def test_normalise_osm_tags_preserved():
    candidates = normalise(_make_bundle())
    c102 = next(c for c in candidates if c.osm_node_id == 102)
    assert c102.osm_tags.get("name") == "Chapel St"


def test_normalise_pedestrian_crossings_populated():
    """Crossing node 201 at (-27.4601, 153.0201) is ~15 m from signal node 101."""
    candidates = normalise(_make_bundle())
    c101 = next(c for c in candidates if c.osm_node_id == 101)
    assert len(c101.pedestrian_crossings) >= 1
    assert any(c.osm_id == 201 for c in c101.pedestrian_crossings)


def test_normalise_bcc_not_matched_twice():
    """A single BCC record must not confirm two different OSM nodes."""
    G = nx.MultiDiGraph()
    G.add_node(501, x=153.020, y=-27.460)
    G.add_node(502, x=153.020, y=-27.460)

    bundle = _make_bundle(
        osm_graph=G,
        osm_signal_nodes=[
            {"type": "node", "id": 501, "lat": -27.460, "lon": 153.020, "tags": {}},
            {"type": "node", "id": 502, "lat": -27.460, "lon": 153.020, "tags": {}},
        ],
        osm_crossing_nodes=[],
        osm_turn_restrictions=[],
        bcc_signals=[{"id": "SOLE", "geo_point_2d": {"lat": -27.460, "lon": 153.020}}],
    )
    candidates = normalise(bundle)
    confirmed = [c for c in candidates if c.confirmed_signalised]
    assert len(confirmed) == 1
