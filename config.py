"""Project-wide configuration constants."""
from pathlib import Path

ROOT = Path(__file__).parent

CACHE_DIR = ROOT / "cache"
DATA_DIR = ROOT / "data"
TMR_DIR = DATA_DIR / "tmr"

# Default bounding box: Brisbane CBD (small reproducible test area)
DEFAULT_BBOX: dict[str, float] = {
    "north": -27.456,
    "south": -27.478,
    "east":  153.038,
    "west":  153.014,
}

# CRS definitions
CRS_WGS84 = "EPSG:4326"
CRS_GDA2020_MGA56 = "EPSG:7856"   # local projected CRS for Brisbane / SEQ

# Threshold (metres) for co-locating an OSM signal node with a BCC record
SIGNAL_MATCH_RADIUS_M = 30.0

# Threshold (metres) for associating a pedestrian crossing with a signalised intersection
CROSSING_MATCH_RADIUS_M = 50.0

# Overpass API
OVERPASS_API_URL = "https://overpass-api.de/api/interpreter"
OVERPASS_TIMEOUT_S = 120

# BCC Opendatasoft REST API  (v2.1)
# Browse datasets at: https://data.brisbane.qld.gov.au/explore
BCC_API_BASE = "https://data.brisbane.qld.gov.au/api/explore/v2.1/catalog/datasets"
BCC_SIGNALS_DATASET = "traffic-management-signal-locations"
BCC_API_PAGE_SIZE = 100

# TMR speed-limit CSV: download from data.qld.gov.au and place here
TMR_SPEED_CSV = TMR_DIR / "speed_limits.csv"
