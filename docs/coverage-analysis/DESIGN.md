# Metro coverage — diagnosis and principled design

Goal (from Jehan, 2026-05-25): *"increase radar coverage in a few areas so we can
see what better coverage looks like; optimizing node placement and tower choice
guides real-world deployment."* Every plane should be a blue dot; not every blue
dot needs a plane.

This is a **joint sensor-geometry + flight-planning** problem. Node placement
alone cannot solve it — proven below.

## 1. What "coverage" actually means here

- A simulated aircraft is always a **blue dot** (ground-truth overlay; on testmap
  it renders all aircraft). `frontend/.../domains.ts:25`.
- It becomes a **detected plane** (airplane icon) only when it carries a
  `position_source` or `multinode` flag — i.e. some node tracks it.
  `LiveAircraftMap.tsx:1134`.
- Single-node tracking already yields a (degraded, dashed) icon
  (`single_node_ellipse_arc`). Multinode yields a precise purple fix.

So "better coverage" = (O1) planes near a metro are in ≥1 node beam most of the
time → continuous detection; (O2) enough ≥2-node overlap with **good geometry**
→ precise multinode fixes; (O3) realistic node sites + flight paths; (O4) keep all
functionality (anomalies, ADS-B, dark/drone, clutter, training export, solo nodes).

## 2. Root cause — the association-vs-conditioning tension

Multinode association (`retina-analytics/association.py`) decides two nodes see
the same target using a **raw Doppler-difference gate**: `|f_a − f_b| ≤ 90 Hz`
(30 Hz base × 3, lines 112/296/311).

For a shared illuminator, per-node bistatic Doppler is

```
f_i = (fc/c) · v · (û_tx + û_rx_i)        # û_tx common to all RX
```

so the node-to-node difference is `(fc/c)·v·(û_rx_i − û_rx_j)` — it grows with the
**angular separation of the RX as seen from the target**.

The same vector `b_i = û_tx + û_rx_i` is the **gradient of bistatic range** (rows
of the position/velocity Jacobian). Therefore:

| RX layout | Doppler agreement (assoc) | `b_i` spread (GDOP / vel obs) |
|---|---|---|
| Co-located (current 2 km cluster) | agrees → **associates** | `b_i` near-parallel → **degenerate** |
| Spread (ring around metro) | diverges → **fails 90 Hz gate** | well-conditioned → **precise** |

The gate rewards exactly the geometry that makes the solve fail. This is why the
current "cluster" produces multinode in name only (it rails velocity to the
±300 m/s box corner = the 825 kt bug) and why a naive spread ring produces zero
multinode.

## 3. Evidence (`geometry_sandbox.py`, `coverage_maps.png`)

Atlanta cell, target 10 km / 250 m/s, association = raw 90 Hz gate:

```
                              cov>=1  cov>=2 | assoc>=2 | medGDOP medσmin velObs
CURRENT cluster (4 RX, 2km)     8.3%   7.7%      7.7%      27.12   0.037   0.0%
RING k=6 r=20km  (VHF 195MHz)  42.9%  19.1%     17.9%      3.55    0.284  44.5%
RING k=6 r=20km  (UHF 575MHz)  42.9%  19.1%      0.8%      3.55    0.284  44.5%
RING k=6 r=20km  (GEO gate)    42.9%  19.1%     19.1%      3.55    0.284  44.5%
```

- Ring beats cluster ~**8× on GDOP** (3.55 vs 27) and turns velocity from
  unobservable (σ_min 0.037, rails) to observable (0.284).
- **Illuminator band matters:** at FM/VHF the raw gate barely binds up to ~20 km
  rings (assoc ≈ cov) — multinode fires under the *existing* code. At UHF the gate
  destroys wide-baseline association; only a geometry-aware gate recovers it.
- `coverage_maps.png`: cluster GDOP is uniformly red in one off-core wedge; the
  ring surrounds the core with radial spokes, 6-node core coverage, green GDOP.

## 4. Design

### 4.1 Enabling change — make the beam aimable (small, principled)

Today both `world.add_node` and analytics `register_node` **force** beam azimuth
to broadside (perp to RX→TX). To aim wedges at a metro's airspace:

- Honor an explicit `beam_azimuth_deg` when provided; fall back to broadside
  auto-aim only when it is `None`. (`world.py:261`, `association.py:520`.)
- Carry `beam_azimuth_deg` on the node CONFIG wire (orchestrator handshake) as a
  **float, never None** (the backend `solver.py:_in_node_beam` does
  `float(node_cfg["beam_azimuth_deg"])` when the key is present — sending None
  would crash it; send a number or omit the key).

This aligns with the project rule that geometry must be configurable, not
hard-coded.

### 4.2 Coverage cells — ring, not cluster

Replace `_generate_cluster_nodes` (degenerate) with a **coverage ring** per metro:

- `k ≈ 6` RX on a ring of radius `ρ ≈ 15–20 km` around the metro core, **each
  aimed at the core**, beam ~50°, range ~60 km.
- **One shared low-band (FM/VHF) illuminator**, offset 15–40 km from the core
  (real tower) → bistatic angles non-degenerate, Doppler gate-friendly.
- Result: core sits in all k beams (precise, low-GDOP), spokes radiate outward.

### 4.3 Flight planning — hub-radial (the synergy)

US ATC is hub-and-spoke: arrivals converge radially on STARs, departures diverge
radially on SIDs. That is **exactly** the ring's radial spoke pattern. Redesign
`_spawn_aircraft` routing (keep all object-type/ADS-B/anomaly logic):

- Spawn metro traffic per cell, weighted by real ops/yr. Each is:
  - **arrival** — spawn at cell edge on a real arrival bearing, fly radially in,
    descending → rides a spoke into the core (long, well-covered track);
  - **departure** — reverse;
  - **overflight** — cross the cell on a chord at cruise (clips spokes).
- Keep **en-route** traffic on the existing inter-metro waypoint network — these
  are blue dots detected only while transiting a cell (Jehan's "blue dot without a
  plane" is fine).
- Solo/rural nodes keep the existing routing for single-node arc testing.

### 4.4 Phase 2 (optional, deeper) — geometry-aware association

Replace the raw `|f_a − f_b| ≤ 90 Hz` test with a physical one: at a hypothesized
overlap-grid point the geometry is known, so a detection pair associates iff the
two Dopplers imply a **plausible target velocity** (`|v| ≤ ~350 m/s`). This admits
wide-baseline pairs → unlocks UHF illuminators and large baselines → best-possible
GDOP, and removes velocity railing **at its geometric root** (no solver band-aids).
Lives in the `retina-analytics` (and a velocity-observability guard in
`retina-geolocator`) submodules — heavier, separate PR.

## 5. What this fixes / preserves

- O1 coverage: hub-radial traffic rides covered spokes → continuous detection.
- O2/O3: ring gives ≥2-node core overlap with green GDOP; VHF keeps association
  firing under existing code.
- Railing: cured by geometry (observable velocity), not by patching the consumer.
- Preserved: object types, ADS-B, anomaly events, clutter, training export, solo
  single-node arcs, eu/au regions, water rejection, frontend privacy fuzz.

## 5b. Implemented + end-to-end result (2026-06-04)

Phases A–D shipped (sim + one analytics `register_node` touch). Phase E (geolocator
velocity guard) deferred — sandbox σ_min ≈0.28 ≫ 0.05 floor ⇒ velocity observable,
railing not expected; gated on live evidence.

End-to-end, real `SimulationWorld`, shipped ring fleet (5 metros × 6 RX), same seed,
`validate_sim_coverage.py` — fraction of aircraft-frames seen by N nodes:

```
                                   >=1 node   >=2 nodes   >=3 nodes
hub-radial ON  (rings + radial)      51.1%      27.1%       11.4%
hub-radial OFF (rings, legacy)       31.7%      10.4%        2.5%
```

Hub-radial gives 2.6× the ≥2-node coverage and 4.5× the ≥3-node, and the ring's
≥2-node geometry is well-conditioned (GDOP ~3.5, velocity observable) — unlike the
old cluster whose "multinode" was railing garbage (GDOP 27, vel-obs 0%). Metro-core
coverage is far higher than these all-traffic averages (en-route + solo traffic is
intentionally only opportunistically covered = Jehan's "blue dot without a plane").

Validation to run on testmap before merge: detected-plane fraction near each metro,
`/api/radar/analytics` multinode-solve count, and a railing check (|v| within 5 m/s
of 300) — if railing >~2%, enable Phase E.

## 6. Open scope decisions

1. Metro set: marquee `ATL/ORD/DFW/DEN/LAX` (LAX coastal → half-ocean ring) vs
   clean-inland `ATL/ORD/DFW/DEN/CLT` vs keep current `ATL/CHI/DFW/DEN/KC`.
2. Ambition: Phase 1 only (VHF rings, sim + 1 backend guard) now, Phase 2
   (submodule association) as a follow-up — or both together.
3. Confirm hub-radial flight-planning redesign vs node-placement-only.
```

Files: `geometry_sandbox.py` (metrics), `coverage_maps.py` → `coverage_maps.png`.
