# Open MAPEM Pipeline

Generates Map Extended Message (MAPEM) intersection payloads for signalised intersections in South-East Queensland, built entirely from open geospatial data. The pipeline removes the reliance on subscription commercial map products by recovering MAPEM-required intersection attributes from OpenStreetMap, Brisbane City Council open data, and Queensland Transport and Main Roads datasets.

## Pipeline

1. **Data ingestion** (`module1_ingestion.py`) — done. Queries OSM (osmnx and Overpass), the BCC Opendatasoft API, and a local TMR CSV. All responses are cached locally.
2. **Parsing and normalisation** (`module2_normalisation.py`) — done. Converts raw records to a unified schema and confirms signalised intersections by spatially co-locating OSM signal nodes with BCC signal records.
3. **Attribute enrichment** — planned. Synthesises MAPEM attributes not directly available from open sources (lane polylines, crossing polylines).
4. **MAPEM serialisation** — planned. Encodes each intersection as a schema-conformant binary MAPEM payload plus human-readable JSON.

## Setup

```bash
pip install -r requirements.txt
```

The TMR speed-limit data is not bundled. Download the "Speed Limits - Queensland" dataset from [data.qld.gov.au](https://www.data.qld.gov.au/) and save it as `data/tmr/speed_limits.csv`.

## Usage

```bash
# Ingest the default Brisbane CBD bounding box (results cached in cache/)
python module1_ingestion.py

# Custom bounding box
python module1_ingestion.py --north -27.45 --south -27.48 --east 153.04 --west 153.01

# Run ingestion plus normalisation and print candidate intersections
python module2_normalisation.py
```

## Tests

```bash
python -m pytest tests/
```

## Data sources and licensing

- [OpenStreetMap](https://www.openstreetmap.org/) via osmnx and the Overpass API. OSM-derived outputs carry the Open Database Licence (ODbL), including attribution and share-alike requirements.
- [Brisbane City Council open data](https://data.brisbane.qld.gov.au/) (traffic signal locations).
- [Queensland Government open data](https://www.data.qld.gov.au/) (TMR speed limits).
