# Bagh Sefid Layout Engine

Python API for the Bagh Sefid wedding-hall layout assistant.

## Endpoints

- `GET /health` — service health check.
- `POST /solve` — calculate one valid layout using OR-Tools CP-SAT and Shapely geometry.

Example request:

```json
{
  "guests": 234,
  "round_capacity": 9,
  "donuts": 1,
  "donut_capacity": 16,
  "rectangles": 1,
  "rect_capacity": 10,
  "variant": 0,
  "time_limit_seconds": 5
}
```

## Run locally

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8080
```

## Deploy to Google Cloud Run

From this directory, build and deploy the container with Google Cloud CLI:

```bash
gcloud run deploy bagh-sefid-layout-engine \
  --source . \
  --region europe-west1 \
  --allow-unauthenticated
```

After deployment, set the returned service URL in the website's smart-layout configuration before enabling remote solving.

## Important

- Coordinates use the current 1200x1000 SVG coordinate system from the website.
- The two VIP tables are fixed in the backend.
- Donut and rectangular tables are restricted to the dedicated positions currently represented in the website code.
- This is the first solver integration baseline. It returns one plan per request; multi-plan diversity, richer chair/aisle geometry, and DEAP-based evolution are subsequent steps.
