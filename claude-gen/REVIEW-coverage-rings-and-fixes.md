# Review — coverage rings + blue-dot / coverage-polygon fixes

**Date:** 2026-06-06
**Branch:** `fix/sim-frozen-dots-and-water` (+ submodule working trees)
**Scope:** every uncommitted change in the tree (parent repo + 3 submodules). Nothing here is committed yet.
**Reviewer stance:** strict, honest. Credit where due, no soft-pedaling the gaps.

---

## TL;DR verdict

**Ship-able to testmap (low risk) AFTER two cheap fixes.** The substance is good: every defect raised in the prior review is addressed with a principled fix, not a band-aid, and the architecture smells were cleaned up. The blockers are not in the product code — they are in the **test/CI plumbing** (a `shapely` import that takes down the analytics suite) and a couple of loose ends.

| Area | State |
|---|---|
| Blue-dot sawtooth (jumping ground truth) | **Fixed** (raw render + bounded coast) |
| Coverage polygon self-intersect (bow-tie) | **Fixed** (angular-order vertices) |
| Coverage polygon "covers half of America" | **Fixed** (range clamp + far-point reject + truth calibration) |
| 825 kt railing multinode | **Guarded** (σ_min velocity-observability) |
| Deploy default shipped wrong fleet (C1) | **Fixed** (30 RX / 5 rings) |
| Architecture (cells DRY, open/closed) | **Fixed** (first-class cells, injectable spec) |
| Map looks dead outside metros | **Mitigated** (nationwide traffic + pop floor) |
| Test suite runs cleanly everywhere | **NO** — analytics suite breaks without `shapely` |

Tests pass **289 green** in an env with `shapely`; the lib test envs here don't have it, so the ring/cells/empirical tests **skip or error**. Fix that before claiming green.

---

## Which coverage style you chose

**Sensor layout = COVERAGE RINGS (`ring_aim="core"`).** Per metro: N receivers evenly spaced on an **18 km radius ring** around the metro core, each Yagi **aimed at the core** (50° beam, 60 km range), all sharing **one low-band VHF illuminator** (195–203 MHz). `generator.py::_generate_coverage_ring`, table `_RING_TXS`.

**5 metros:** DFW, ORD (Chicago), ATL, DEN, MCI (Kansas City). Default budget **30 receivers / 5 rings = 6 per ring**.

**Traffic model = HUB-RADIAL through metro CELLS** (first-class `cells` block in `fleet_config.json`). 60% of spawns routed through a metro core as arrivals (45%) / departures (35%) / overflights (20%) — the STAR/SID radial geometry the ring spokes sit on. The other 40% is **nationwide en-route background** on the waypoint net, spawned anywhere along a leg, independent of node placement. `world.py::_choose_spawn_pose / _radial_pose / _nationwide_pose`.

**What you did NOT choose (and why it's right):**
- Not the tight 2 km **cluster** (removed): near-parallel baselines → GDOP ~27 → velocity rails to the ±300 box corner = the 825 kt artifact.
- Not **UHF wide-baseline**: killed by the analytics 90 Hz Doppler association gate. VHF keeps association firing under the existing gate.
- Not the **geometry-aware association gate** (the deeper fix that would unlock UHF + diverse real towers): correctly deferred to a Phase 2 PR.

So: **rings + hub-radial cells, shared VHF illuminator, beams aimed at the core.** Sensor geometry (`ring`) and traffic routing (`cell`) are deliberately separate concepts.

---

## How it helps the "every plane a blue dot" / jumping-blue-dot issue

Two different things were conflated under "blue dots." Both are handled.

### 1. Blue dots jumping forward then snapping back (the sawtooth) — FIXED
Root cause was **not** the simulation (sim ground-truth motion is smooth: waypoint following, 3°/s turns, no teleport). It was the **frontend** dead-reckoning the ground-truth dot forward at velocity, then snapping when a fresh truth arrived. The old coast horizon was **60 s** → up to ~15 km fling → snap-back.

Fix (`frontend/src/components/LiveAircraftMap.tsx`, `map/constants.ts`):
- **Ground truth is rendered raw** — `elapsed = fix._isTruth ? 0 : …` (`LiveAircraftMap.tsx:1047`); truth flag set at `:1193`. Ground truth is *known exactly*, so it is smoothed but never extrapolated → **no sawtooth on blue dots**.
- **Radar tracks coast at most `MAX_COAST_S = 5 s`** (`constants.ts`), was 60 s.
- On an **implausible jump OR a gap > coast horizon**, the track **snaps (no glide) and breaks the trail** (`:977`) instead of drawing a false straight line across the stale interval.

This is the correct, principled fix and the wiring checks out (truth loop sets `_isTruth`, the radar loop skips truth hexes at `:1019`).

### 2. "Every plane should be a blue dot, not every blue dot a plane" — supported
The nationwide-traffic + population-floor change (`orchestrator.py` auto_min 150 / auto_max 300, `world.py::_nationwide_pose`) keeps the **whole US map populated** with ground-truth dots, while the rings make a **subset** near the 5 metros become detected (icon / multinode). That is exactly the requested semantics: every plane is a blue dot; only some blue dots are detected planes.

### 3. Multinode railing (825 kt teleporting dots) — guarded at the source
`geolocator/multinode_solver.py`: after the solve, compute the bistatic Doppler Jacobian `B` (`b_i = û(T→TX)+û(T→RX)`), take its smallest singular value. If σ_min < floor **and** speed is at the velocity bound → velocity is unobservable → **zero the velocity, keep the (valid) position**, flag `velocity_observable=False`. Kills the fling at its geometric root instead of patching the consumer. `v_max_ms` is now a parameter (configurable).

---

## What is GOOD (the fixes that landed)

- **Empirical coverage bow-tie (Bug A) — fixed correctly.** `empirical_coverage.py::to_polygon` now emits in-beam bins **in angular order around the beam centre** (`in_beam_bins.sort(key=…signed offset…)`), not bin-index order. Index order self-intersected only when the beam straddled north (in-beam bins wrap 71→0); angular order is monotonic → simple polygon for any azimuth.
- **Empirical coverage "covers America" (Bug B) — fixed, belt-and-suspenders.** (1) `add_point` rejects detections beyond `max_range_km × range_clamp_mult` (2.0) — mis-attributed far points never accumulate. (2) `to_polygon` clamps per-bin P85 to the same bound. (3) Backend now calibrates from **ADS-B truth position**, not the single-node arc midpoint (`frame_processor.py:807`), so a locus point that fell outside the beam can no longer collapse/spike the polygon.
- **Stale-polygon-on-node-reuse — fixed.** `manager.py` recreates the empirical state when a reused node-id appears at a new RX position (`abs(Δlat/Δlon) > 1e-6`). Real robustness catch.
- **Architecture (prior C5 + DRY) — fixed.** Cells are now **first-class config** (`generator.coverage_cells` → `fleet_config.json "cells"`), `_active_rings` is the single source of truth shared by node-gen and cells, and the orchestrator reads cells via `_cells_to_metrocells` — **the regex-centroid reconstruction is gone**, so water-displaced receivers can no longer drift the hub-radial aim point. `ring_spec` is an **injectable parameter** (default `_RING_TXS`) → add a metro / change an illuminator without editing library source (open/closed satisfied at the library API).
- **C1 deploy default — fixed and verified end-to-end.** `fleet-entrypoint.sh` now defaults `N_CLUSTER=30 N_CLUSTERS=5`; it generates the config (with `cells`), then runs the orchestrator with `--config /app/data/fleet_config.json`, `hub_radial` on by default. Confirmed the cells survive to the world. No more single-DFW-blob.
- **Clean removal.** Old `_generate_cluster_nodes` / `_CLUSTER_TXS` / `synth-CLU` are fully gone — no dangling references (anti-slop clean).
- **Wire contract intact.** `_node_dict` still omits `beam_azimuth_deg` for broadside nodes; only ring nodes carry a float. Backend tolerates omit (verified previously).

---

## What is WRONG / RISKS (strict)

### HIGH — test plumbing breaks without `shapely`
`libs/retina-analytics/tests/test_empirical_coverage_fixes.py:16` does `from shapely.geometry import Polygon` **without `pytest.importorskip`**. In any env where `shapely` is absent this is a **collection ERROR that interrupts the entire analytics suite → 0 analytics tests run**. `shapely` is declared as a dep for `retina-simulation` but **not** for `retina-analytics`, and it is only installed in `backend/.venv` here, not in the lib test envs.

- Consequence: run the suites the obvious way (`cd libs/retina-analytics && pytest`) and you get RED, not green. The sim ring/cells/wire tests just **skip** silently (5 skipped).
- Fix (pick one): guard with `pytest.importorskip("shapely")` like the sim tests already do, **and/or** add `shapely` to the analytics test/dev dependencies. Until then "all green" is true **only** in an env that happens to have shapely.

### LOW — `velocity_observable` is emitted but not consumed
The solver adds `velocity_observable` to its result, but no backend code reads it (`grep` in `backend/services` is empty). It's harmless because the velocity is **already zeroed** when unobservable (dot stays put), but the flag is dead data on the wire. Decide: either consume it (prefer a history-derived velocity for the dot when `False`) or drop it.

### LOW — naming / vocabulary debt
Three overlapping concepts: `--n-cluster/--n-clusters` CLI (primary, with `--n-ring/--n-rings` aliases), internal `n_cluster`, `synth-RING` ids, `coverage_cells()` function, and `MetroCell`. It works and each is distinct (ring = sensors, cell = traffic), but the mixed "cluster/ring/cell" vocabulary is confusing. Consider making `--n-ring(s)` the primary name and demoting `--n-cluster` to the alias.

### LOW — `ops_weight = ring size`, not real ops/yr
Busier metros are modeled by "more receivers there," which is backwards for real-deployment guidance. It's overridable via `ring_spec` and documented, so acceptable for the demo — but to actually *guide* deployment, inject real ops figures.

### MEDIUM — methodology caveats (unchanged from the prior review, by design)
These are not regressions; they are the known boundaries of Phase 1. State them honestly when presenting:
- The coverage % that motivated this is **geometric beam-overlap**, not an end-to-end **multinode-solve rate**. The honest KPI (true-fix-rate + ghost-rate + solver-drop-rate at production load) is still not measured offline.
- Phase 1 is **VHF-band-locked** (the real stack is 195 MHz VHF, so this is aligned with reality, not a hack — but UHF illuminators stay unavailable until the geometry-aware associator lands).
- The coverage **visualization** is still an **RX-centered pie slice** (a monostatic model). True passive bistatic coverage is iso-range ellipses (foci TX+RX) ∩ beam. Pre-existing; not in scope here, but it's the least passive-faithful part of the UI.

### Housekeeping
- Frontend build/typecheck was **not run** in this review (the `MAX_COAST_S` export chain `constants → index → import` is consistent by inspection). Run `cd frontend && npm run build` before deploy.
- Untracked, decide what to commit: `.agents/`, `docs/coverage-analysis/`, `docs/deep-dive/`, `docs/deep-dive-ru/`.
- Submodules are on feature branches (`retina-simulation` `fix/nodes-in-water`, `retina-geolocator` `fix/solver-doppler-sign`, `retina-analytics` detached on `main`). Before a PR: commit each submodule on a proper branch, then bump the parent submodule pointers. **Nothing is committed yet.**

---

## Test results (honest, both environments)

| Suite | Lib env (no shapely) | Backend venv (shapely 2.1.2) |
|---|---|---|
| `retina-simulation` | 28 passed, **5 skipped** (ring/cells/metrocells/wire/water) | **81 passed** |
| `retina-analytics` | **COLLECTION ERROR** (suite aborts) | **134 passed** |
| `retina-geolocator` | 74 passed | **74 passed** |
| **Total** | partial / red | **289 passed** |

New analytics fix-test alone (`test_empirical_coverage_fixes.py`) = 20 passed under shapely. The Bug A/B fix is well-covered — it just can't run without the dep.

---

## Recommended actions before you present / deploy

**P0 (do today, ~30 min):**
1. Add `pytest.importorskip("shapely")` to `test_empirical_coverage_fixes.py` (or add `shapely` to analytics dev deps) so the analytics suite doesn't abort. Re-run all three suites in an env with shapely and confirm **289 green**.
2. `cd frontend && npm run build` — confirm the `MAX_COAST_S` change compiles.
3. Smoke-test the deploy path locally: generate with `--n-cluster 30 --n-clusters 5`, confirm `fleet_config.json` has a `"cells"` array of 5, run the orchestrator with `--config`, confirm the log says `5 metro cells` and the map shows 5 rings (not a DFW blob) with smooth blue dots.

**P1 (this PR or next):**
4. Decide on `velocity_observable`: consume it or drop it.
5. Commit submodules on proper branches and bump the parent pointers; write the PR description stating Phase 1 scope honestly (geometric coverage, VHF, demo — not yet a fix-rate KPI or real-deployment placement study).

**Deferred (Phase 2, separate PR):** geometry-aware association gate (unlock UHF + diverse real towers + remove railing at the root), the composed true-fix-rate / ghost-rate KPI, and the bistatic-ellipse coverage visualization.

---

## One-line answer to "did this help?"

Yes. The jumping blue dots, the self-intersecting and giant coverage polygons, the 825 kt teleports, and the wrong deploy default are all fixed with principled changes, and the architecture is cleaner than before. The remaining work is honest-labeling (Phase 1 = a VHF coverage demo, not a solve-rate or deployment study) and one `shapely` test-import that must be guarded before you can call the suite green outside the backend venv.
