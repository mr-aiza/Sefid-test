from __future__ import annotations

import math
import os
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from ortools.sat.python import cp_model
from pydantic import BaseModel, Field
from shapely.geometry import box
from shapely.prepared import prep

# Coordinates are the same 1200x1000 SVG coordinate system used by index.html.
FLOOR = box(230, 175, 970, 825)
STAGE = box(790, 410, 970, 565)
BRIDAL = box(230, 405, 302, 540)
VIP_ITEMS = [
    {"id": 1, "type": "vip", "chairs": 10, "w": 150, "h": 67.5, "x": 315, "y": 405, "rot": 0, "zone": "vip-fixed"},
    {"id": 2, "type": "vip", "chairs": 10, "w": 150, "h": 67.5, "x": 315, "y": 472.5, "rot": 0, "zone": "vip-fixed"},
]
DONUT_SLOTS = [
    (340, 200, 150, 150, "upper-left"),
    (555, 200, 150, 150, "upper-right"),
    (340, 645, 150, 150, "lower-left"),
    (555, 645, 150, 150, "lower-right"),
]
RECT_SLOTS = [
    (480, 373, 135, 69, "upper-band"),
    (480, 555, 135, 69, "lower-band"),
]
CLEARANCE = 3.0


class SolveRequest(BaseModel):
    guests: int = Field(ge=1, le=500)
    round_capacity: int = Field(default=10, ge=0, le=20)
    donuts: int = Field(default=0, ge=0, le=2)
    donut_capacity: int = Field(default=16, ge=10, le=20)
    rectangles: int = Field(default=0, ge=0, le=2)
    rect_capacity: int = Field(default=10, ge=8, le=15)
    variant: int = Field(default=0, ge=0, le=10000)
    time_limit_seconds: float = Field(default=5.0, ge=0.2, le=20.0)


class LayoutItem(BaseModel):
    id: int
    type: Literal["vip", "round", "donut", "rect"]
    chairs: int
    w: float
    h: float
    x: float
    y: float
    rot: float = 0
    zone: str
    edge: str | None = None


app = FastAPI(title="Bagh Sefid Layout Engine", version="0.1.0")
allowed_origins = [
    "https://mr-aiza.github.io",
    "http://localhost:3000",
    "http://127.0.0.1:5500",
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)


def _inside_floor(g) -> bool:
    return FLOOR.covers(g)


def _candidate_is_clear(g, fixed_geometries) -> bool:
    if not _inside_floor(g):
        return False
    # Keep a little breathing room around fixed stage and bridal areas.
    if g.buffer(6).intersects(STAGE) or g.buffer(4).intersects(BRIDAL):
        return False
    return all(not g.buffer(CLEARANCE / 2).intersects(fg) for fg in fixed_geometries)


def _build_candidates(variant: int):
    candidates = []
    fixed = [box(315, 405, 465, 472.5), box(315, 472.5, 465, 540)]

    def add(kind, x, y, w, h, zone, edge="special", rank=0):
        geom = box(x, y, x + w, y + h)
        if _candidate_is_clear(geom, fixed):
            candidates.append({
                "type": kind, "x": float(x), "y": float(y),
                "w": float(w), "h": float(h), "zone": zone,
                "edge": edge, "geom": geom, "rank": int(rank),
            })

    donut_order = list(range(4))
    shift = variant % 4
    donut_order = donut_order[shift:] + donut_order[:shift]
    for i in donut_order:
        x, y, w, h, zone = DONUT_SLOTS[i]
        add("donut", x, y, w, h, zone, rank=10 + i)

    rect_order = [0, 1] if variant % 2 == 0 else [1, 0]
    for i in rect_order:
        x, y, w, h, zone = RECT_SLOTS[i]
        add("rect", x, y, w, h, zone, rank=20 + i)

    # A staggered grid gives the solver many legal round-table positions.
    offset = (variant % 5) * 3
    y = 179
    row = 0
    while y <= 743:
        stagger = 39 if row % 2 else 0
        x = 234 + stagger + offset
        while x <= 888:
            edge_distance = min(x - 230, y - 175, 970 - (x + 78), 825 - (y + 78))
            edge = "perimeter" if edge_distance < 24 else "inner"
            zone = (
                "ul" if x + 39 < 600 and y + 39 < 500 else
                "ll" if x + 39 < 600 else
                "ur" if y + 39 < 500 else "lr"
            )
            # Prefer edge positions, with a small deterministic variation per run.
            rank = (0 if edge == "perimeter" else 45) + int(max(0, edge_distance) * 0.15)
            rank += ((round(x / 17) * 13 + round(y / 19) * 7 + variant * 11) % 17)
            add("round", x, y, 78, 78, zone, edge=edge, rank=rank)
            x += 84
        y += 84
        row += 1
    return candidates


def _solve(req: SolveRequest):
    if req.round_capacity == 0 and req.donuts == 0 and req.rectangles == 0:
        raise HTTPException(status_code=422, detail="At least one table type must be enabled.")

    candidates = _build_candidates(req.variant)
    donut_indices = [i for i, c in enumerate(candidates) if c["type"] == "donut"]
    rect_indices = [i for i, c in enumerate(candidates) if c["type"] == "rect"]
    round_indices = [i for i, c in enumerate(candidates) if c["type"] == "round"]

    if len(donut_indices) < req.donuts:
        raise HTTPException(status_code=422, detail="Not enough valid dedicated donut positions.")
    if len(rect_indices) < req.rectangles:
        raise HTTPException(status_code=422, detail="Not enough valid dedicated rectangular positions.")

    model = cp_model.CpModel()
    selected = [model.NewBoolVar(f"table_{i}") for i in range(len(candidates))]
    model.Add(sum(selected[i] for i in donut_indices) == req.donuts)
    model.Add(sum(selected[i] for i in rect_indices) == req.rectangles)

    if req.round_capacity == 0:
        model.Add(sum(selected[i] for i in round_indices) == 0)

    # Reject any pair of placements whose buffered footprints intersect.
    buffered = [c["geom"].buffer(CLEARANCE / 2) for c in candidates]
    for i in range(len(candidates)):
        for j in range(i + 1, len(candidates)):
            if buffered[i].intersects(buffered[j]):
                model.Add(selected[i] + selected[j] <= 1)

    round_count = sum(selected[i] for i in round_indices)
    capacity_expr = 20 + req.donuts * req.donut_capacity + req.rectangles * req.rect_capacity
    if req.round_capacity:
        capacity_expr += req.round_capacity * round_count

    max_capacity = 20 + req.donuts * req.donut_capacity + req.rectangles * req.rect_capacity + req.round_capacity * len(round_indices)
    gap = model.NewIntVar(0, max(max_capacity, req.guests) + 1, "capacity_gap")
    model.Add(capacity_expr - req.guests <= gap)
    model.Add(req.guests - capacity_expr <= gap)

    # Capacity fit dominates. Secondary cost favors perimeter-first placement,
    # while the variant changes tie-breaking to produce alternative layouts.
    aesthetic_cost = sum(
        (candidates[i]["rank"] + ((i + req.variant * 7) % 5)) * selected[i]
        for i in range(len(candidates))
    )
    model.Minimize(gap * 100000 + aesthetic_cost)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = req.time_limit_seconds
    solver.parameters.num_search_workers = 8
    solver.parameters.random_seed = req.variant + 1
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return {"valid": False, "reason": "No valid layout found under the current constraints."}

    items = [dict(item) for item in VIP_ITEMS]
    next_id = 3
    for i, candidate in enumerate(candidates):
        if solver.Value(selected[i]):
            cap = (
                req.round_capacity if candidate["type"] == "round" else
                req.donut_capacity if candidate["type"] == "donut" else
                req.rect_capacity
            )
            items.append({
                "id": next_id, "type": candidate["type"], "chairs": cap,
                "w": candidate["w"], "h": candidate["h"],
                "x": candidate["x"], "y": candidate["y"], "rot": 0,
                "zone": candidate["zone"], "edge": candidate["edge"],
            })
            next_id += 1

    capacity = sum(item["chairs"] for item in items)
    rounds = [item for item in items if item["type"] == "round"]
    return {
        "valid": True,
        "items": items,
        "capacity": capacity,
        "guests": req.guests,
        "gap": abs(capacity - req.guests),
        "exact": capacity == req.guests,
        "score": int(solver.ObjectiveValue()),
        "solver_status": "optimal" if status == cp_model.OPTIMAL else "feasible",
        "analysis": {
            "rounds": len(rounds),
            "perimeter_rounds": sum(1 for item in rounds if item.get("edge") == "perimeter"),
            "donuts": req.donuts,
            "rectangles": req.rectangles,
            "fixed_vip_tables": 2,
            "capacity": capacity,
            "guest_gap": abs(capacity - req.guests),
        },
    }


@app.get("/health")
def health():
    return {"ok": True, "service": "bagh-sefid-layout-engine", "version": app.version}


@app.post("/solve")
def solve(req: SolveRequest):
    try:
        return _solve(req)
    except HTTPException:
        raise
    except Exception as exc:
        # Keep implementation details in server logs, not in public responses.
        print(f"layout solve failed: {exc}", flush=True)
        raise HTTPException(status_code=500, detail="Layout calculation failed.") from exc
