# 7. Research directions: refactors, architecture, papers

This file answers three questions:

1. Your two engineering ideas — are they worth doing, and where? (grounded in the
   actual code, not opinion)
2. One architectural change the boss will likely like, tied to his stated goals.
3. Research papers that move the system toward those goals, mapped to your 4 tasks
   from [`05-anomaly-detection.md`](05-anomaly-detection.md).

Nothing here is a task to start now. It is a map of *where* to push.

## 7.1 Your two engineering ideas — verdict

### Idea 1: pull constants into one file — **yes, but per-library and injected**

What is true today:
- `retina-tracker` **already does this well**: `config.py` + `config.yaml` hold
  `m_threshold`, `n_window`, `min_snr`, gates, `process_noise`, etc. Good model.
- `retina-geolocator/multinode_solver.py` **does not**. Hardcoded magic numbers:
  `±60 km` position bounds, `±300 m/s` / `±100 m/s` velocity bounds, `f_scale`,
  `max_nfev=200`, the `0.1` Doppler weight, `min(SNR/10, 3)`, plus the rejection
  gates (`rms_delay 3 µs`, `rms_doppler 200 Hz`, `2 km` displacement).
- `retina-simulation` (`world.py`, `generator.py`, `association.py`) is full of
  them too: SNR model `25 − 10·log10(d)`, miss-probability curve, clutter rate,
  grid step `3.0 km`, altitude layers `(1.5 … 11.0)`, aircraft-type fractions.

So your instinct is right — but the fix must respect the **library-first rule**
(see `CLAUDE.md`): not one global `constants.py` that every library imports (that
couples them and breaks "closed for modification"). Instead, **one config object
per library**, defaults allowed, all values overridable from outside:

```python
@dataclass(frozen=True)
class SolverConfig:
    pos_bound_km: float = 60.0
    vel_bound_ms: float = 300.0
    vz_bound_ms: float = 100.0
    doppler_weight: float = 0.1
    rms_delay_max_us: float = 3.0
    rms_doppler_max_hz: float = 200.0
    max_displacement_km: float = 2.0
    max_nfev: int = 200

def solve_multinode(measurements, cfg: SolverConfig = SolverConfig()):
    ...
```

This matches `CLAUDE.md` exactly: *"everything that can be configured must be
configurable; defaults are allowed, hard-coded decisions are not."* It also makes
the rejection gates **tunable per deployment** (a dense metro wants tighter gates
than a rural solo node) without editing library source.

### Idea 2: numba — **right instinct, wrong target**

You suggested moving the **solver** math into numba and keeping methods as
wrappers. Good pattern, but the solver is the **wrong place**:

- `multinode_solver.py` uses `scipy.optimize.least_squares(loss="huber")` with an
  analytical Jacobian. The arrays are **tiny** — 2 to 5 measurements, a 5-element
  state. The cost per solve is **scipy's Python dispatch per iteration**, not the
  floating-point math. numba cannot speed up scipy's internals, and `@njit` on a
  5-element residual has setup overhead that can exceed the gain. **Low ROI.**
  (You would only win by dropping scipy for a hand-written Gauss-Newton loop fully
  inside numba — a bigger rewrite, only worth it if the solver queue saturates.)

Where the **real** hot loops are — pure-Python scalar math over **large** arrays,
exactly what numba is for:

| Hot spot | Why it is heavy | numba fit |
| --- | --- | --- |
| `association.py::compute_overlap_zone` | triple nested loop: `6 altitudes × n_steps² ≈ 7000` grid points **per node pair**, each doing `math.sqrt(sum(...))` and a bistatic delay at A and B. O(pairs) at startup. | **High** — vectorize or `@njit` the grid + bistatic-delay kernel. |
| `world.py::generate_detections_for_node` / `generate_training_batch` | scalar list-comprehension geometry (`_bistatic_delay`, `_bistatic_doppler`) for **every aircraft × every node × every tick**. | **High** — `@njit` the per-target kernel, keep the method as the wrapper (your exact idea, applied here). |

So: keep your wrapper pattern, but point it at **the simulation detection kernel
and the association grid**, where arrays are big and there is no scipy in the way.
Profile first (`cProfile` one minute of the orchestrator) to confirm the split —
but the structure above is what the profile will show.

> Even cheaper than numba for the association grid: replace the `i,j` loops with a
> single `np.meshgrid` + vectorized bistatic-delay over the whole grid. No new
> dependency, often within 2× of numba for this shape.

## 7.2 One architecture the boss will likely like

The boss's own words: *"anomaly detection shouldn't work online… we do it
retrospectively."* That single sentence defines a clean new component that solves
**three of your four tasks at once**:

**A retrospective track-quality layer** — one offline service that reads finished
tracks from the Parquet archive (`track_writer.py` / `track_archive.py` already
write them) and runs the heavy work the live loop cannot:

```mermaid
flowchart LR
    LIVE["live pipeline\n(tracker + solver)"] -->|"finished tracks"| PARQ[("track archive\n(Parquet)")]
    PARQ --> SMOOTH["1. RTS smoother / IMM\nfix maneuver drift\n(uses past+future)"]
    SMOOTH --> STITCH["2. stitch fragments\n(Task C: rejoin one aircraft\nsplit into two IDs)"]
    STITCH --> JUDGE["3. anomaly checks on the\nWHOLE track\n(Task A/B/D)"]
    JUDGE --> OUT["clean tracks + anomaly report\n(map overlay, deployment insight)"]
```

Why the boss likes it:
- **Visibly fewer broken tracks** on the map (fixes the cross-track "jump" split).
- *"We re-process and catch anomalies the live system missed"* — a feature, not a
  bug-fix.
- It **guides real-world deployment** (his stated goal): the offline layer can
  report where coverage/velocity accuracy was weak and where to add nodes.
- It is **SOLID and library-first**: motion models and anomaly checks are plugged
  in, not hardcoded — open for extension.

Two upgrades that feed this layer:

- **IMM on the live tracker** (Interacting Multiple Model): run constant-velocity +
  constant-turn + constant-acceleration models in parallel and blend by likelihood.
  This attacks the **root cause** of Task C — your single constant-velocity Kalman
  *drifts during a maneuver*, the residual blows past the gate, and the track
  splits. IMM keeps the lock through the turn. It is a drop-in replacement behind
  the existing tracker interface.
- **Micro-Doppler classification** on a single node: the Doppler *spectrum* (not
  just the peak) carries rotor/propeller modulation. From **one receiver, no
  server**, you can tell drone vs. airliner vs. "unknown" — turning your Task A
  "UFO flag" into "what kind of UFO." This is the most boss-facing single-node
  win, and it fits his single-node-anomaly philosophy perfectly.

## 7.3 Papers, mapped to your 4 tasks

Found via arXiv search; each tied to a specific goal. Read the abstract first;
only dive into the one that matches the task you pick up.

### Task A — single-node Doppler anomalies / "UFO" classification
| Paper | arXiv | Why it matters |
| --- | --- | --- |
| Bistatic Micro-Doppler Analysis of a VTOL Drone | [2502.08454](https://arxiv.org/abs/2502.08454) | Rotor micro-Doppler from a **bistatic** geometry → classify target *type* from one node's Doppler. |
| Bistatic Reflectivity and Micro-Doppler Signatures of Drones | [2401.14448](https://arxiv.org/abs/2401.14448) | Confirms passive/bistatic Doppler carries enough structure to separate drones from aircraft. |
| Bistatic Passive Sensing via CSI Power (single antenna) | [2511.22144](https://arxiv.org/abs/2511.22144) | Single-antenna delay+Doppler filtering, low-complexity single-receiver — your exact constraint. |

### Task B — extreme acceleration / velocity from Doppler, and the solver's weak velocity
| Paper | arXiv | Why it matters |
| --- | --- | --- |
| Multi-target Position and Velocity Estimation Using OFDM Signals | [1902.05654](https://arxiv.org/abs/1902.05654) | Estimates **velocity** directly from delay-Doppler — the quantity our 2-node solve gets wrong (doc 4). |
| Statistical Properties of Target Localization Using Passive Radar | [2601.20817](https://arxiv.org/abs/2601.20817) | CRLB for passive-radar localization → *quantifies* where position/velocity info is weak and **where to add nodes** (Jehan's coverage goal). |

### Task C — maneuver-induced track splits (continuity)
| Paper | arXiv | Why it matters |
| --- | --- | --- |
| IMM-MOT: 3D Multi-object Tracking with Interacting Multiple Model | [2502.09672](https://arxiv.org/abs/2502.09672) | IMM + a track-lifecycle "damping window" → keeps low-confidence tracks alive through maneuvers. Direct Task C fix. |
| Online Multi-Target Tracking for Maneuvering Vehicles | [1912.00603](https://arxiv.org/abs/1912.00603) | Maneuver-aware association so a turning target stays one track. |

### Task C + D — retrospective stitching and offline judgment
| Paper | arXiv | Why it matters |
| --- | --- | --- |
| Integrated Gaussian Processes for Robust Adaptive Multi-Object Tracking | [2507.04116](https://arxiv.org/abs/2507.04116) | Uses **past + future** observations to smooth nonlinear motion and bridge missing detections — the retrospective design (Task D) for the stitcher. |
| Track-to-Track Association via Stochastic Optimization | [2510.21278](https://arxiv.org/abs/2510.21278) | Associating disjoint track pieces — the math under "rejoin fragments" (Task C, offline). |

### Reference textbook (not arXiv)
- **Malanowski, *Signal Processing for Passive Bistatic Radar*** — the standard
  reference behind docs 1 and 4; CRLB, cancellation, delay-Doppler-to-position.

## 7.4 Quick verdict

| Idea | Do it? | Where |
| --- | --- | --- |
| Constants → config | Yes | per-library `@dataclass` config, injected (geolocator + simulation; tracker already done) |
| numba wrappers | Yes, redirected | `association.compute_overlap_zone` + `world.generate_*`, **not** the LM solver |
| Architecture for the boss | The retrospective track-quality layer | reads Parquet archive → smooth → stitch (Task C) → judge whole track (A/B/D) |
| Live-side upgrade | IMM tracker | drop-in behind the tracker interface; kills the Task C root cause |
| Single-node "wow" | Micro-Doppler classification | one receiver, no server — fits the boss's single-node ethos |

Back to the [index](README.md).
