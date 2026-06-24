# Where I left off (handoff note)

Short status of the coverage / blue-dot work: what I'm doing, what I tried, what
landed, what still bugs me, and what to read next.

---

## What this is about

The project is a **passive radar** (RETINA). It has no transmitter of its own; it
catches reflections of FM/TV broadcast towers off aircraft. From the delay +
Doppler it computes where the aircraft is.

Two layers on the map:
- **blue dot** = ground truth, drawn for **every** aircraft;
- **plane icon** = the aircraft the radar actually detected (a subset).

Jehan put it as: *"every plane should have a blue dot, but not every blue dot
should have a plane."* So:
- every detected plane must sit on a real aircraft (no ghosts),
- NOT every real aircraft is detected (out of coverage) — that's fine.

My task from this is **two things**:
1. fix the **frozen / jumping blue dots**;
2. add **dense coverage in a few metros** to show "what good coverage looks
   like" (useful input for real deployment).

---

## What I tried and what landed

- **Rings instead of a cluster.** Before, the receivers sat in a tight 2 km
  cluster — degenerate geometry, velocity railed to 825 kt. I made a **ring** of
  receivers around the metro core (airport), all aimed at the center, sharing one
  VHF illuminator. 5 metros: Dallas, Chicago, Atlanta, Denver, Kansas City. 6
  receivers each. Different look angles → good geometry → real multinode.
  **This is my chosen coverage style: rings + hub-radial traffic.**
- **Hub-radial traffic.** Aircraft fly radially through the metro cores (like
  real STAR/SID arrivals/departures) — exactly where the ring detects. Plus
  background nationwide traffic so the map is not empty.
- **Jumping blue dots — found the cause.** There were two:
  - a sign in the solver (TX term in Doppler) — **committed earlier**, it helped;
  - the frontend drew the position over too large a window (60 s coast → drifted
    ~15 km → snapped back). Set **MAX_COAST_S = 5 s** and render ground truth raw.
- **Coverage-zone bugs** (the green clouds): self-intersecting "bow-tie" polygons
  and giant ones covering half the US — **fixed** (angular vertex sort + range
  clamps + calibration against ADS-B truth).
- **825 kt railing** — added a guard in the geolocator (on sigma_min — if velocity
  is unobservable, zero it).
- **Deploy default** was 1 ring (8 receivers) = one blob in Dallas. Fixed to
  **30/5**.
- **Tests**: 289 green (sim 81, analytics 134, geolocator 74) — but only in an
  environment where `shapely` is present.

---

## What still bugs me / not done

- **Oscillating dots are still on testmap.retina.fm.** Important: that is the
  **old version, BEFORE my changes**. Most likely this is the railing (solver) +
  old 60 s coast (frontend) — **I already fixed both but have NOT deployed.** Also
  remaining:
  - single-node arc — the dot slides along the ellipse (that's **1-receiver
    physics**, not fully removable),
  - simulation anomalies (orbit / hijack) — **not a bug, intended**.
  - To tell which is which — **click the dot** on the map, look at
    `position_source` / `gs` / `is_anomalous`.
- **Raw ground truth introduced a new wart: freeze.** Removing extrapolation from
  the blue dots means they now **sit still between server updates (~2 s) and
  twitch**. Swung from "drifts away" to "freezes". Needs `GT_COAST_S ~ 2.5 s`
  (not 0, not 60), or interpolate along the known track. **One line, not done.**
  File: `frontend/src/components/LiveAircraftMap.tsx:1047`.
- **`shapely` breaks the analytics tests.** The new test
  `test_empirical_coverage_fixes.py` imports shapely without `importorskip` → it
  fails the **whole** analytics run where shapely is absent. Add
  `pytest.importorskip("shapely")`. Minor, but without it "289 green" is only true
  in the backend venv.
- **Methodology (honest note for Jehan):** the coverage number is **beam-
  intersection geometry**, not the real % of aircraft detected. The real
  association-gate fix (geometry-aware, UHF) is **Phase 2, deferred**. Right now
  this is a VHF demo of "what better coverage looks like", not a deployment study.
  Present it that way.

---

## What to read

The deep-dive lives in `docs/deep-dive/`. In order:
1. **`docs/deep-dive/03-architecture-and-modules.md`** — architecture overview.
   Start here.
2. `docs/deep-dive/README.md` — the model in 60 seconds.
3. `docs/deep-dive/01-passive-radar-physics.md` — physics (delay, Doppler).
4. `docs/deep-dive/02-simulation.md` — how the sim makes aircraft / nodes.
5. `docs/deep-dive/04-tracking-and-solving.md` — tracker, arc, solver.
   **The single-node arc here explains the oscillation.**

Two more files worth reading:
- **`claude-gen/REVIEW-coverage-rings-and-fixes.md`** — my strict review of my own
  changes (what's good, what's bad, what's left). The full picture.
- `docs/coverage-analysis/DESIGN.md` — why rings, what the root cause was
  (association gate 90 Hz vs geometry).

---

## Next steps (by priority)

1. **Finish `GT_COAST_S ~ 2.5`** in `LiveAircraftMap.tsx:1047` — kill the blue-dot
   freeze.
2. **`pytest.importorskip("shapely")`** in the analytics test — green everywhere.
3. `cd frontend && npm run build` — confirm the frontend builds.
4. Run all 3 submodule test suites + confirm 289 green.
5. **Deploy to testmap** → see what REALLY still oscillates after the fixes →
   click the dot → classify (railing / arc / anomaly).
6. Commit (submodules on branches, then bump parent) and send Jehan an update.

> Main rule: silence is worse than an unfinished task. After each step, drop Jehan
> a line. There's progress; nothing to panic about.
