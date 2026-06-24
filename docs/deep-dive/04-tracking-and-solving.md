# 4. Tracking and solving

This file covers the four math stages that turn raw detections into positions:

1. **Kalman tracker** — smooth one node's detections over time.
2. **Single-node arc** — turn one track into a curve on the map.
3. **Inter-node association** — decide which nodes see the *same* target.
4. **Multi-node solve** — cross the curves into a point.

## 4.1 Kalman tracker (per node)

Code: `libs/retina-tracker/retina_tracker/kalman.py`, `tracker.py`, `track.py`.

The tracker works in **measurement space** (delay, Doppler), not in lat/lon. Each
track keeps a 4-number state with a constant-velocity model:

```
state = [delay, delay_rate, doppler, doppler_rate]
```

**Predict** (move state forward by `dt`):

```
F = [[1, dt, 0,  0],
     [0, 1,  0,  0],
     [0, 0,  1, dt],
     [0, 0,  0,  1]]
state_pred = F · state
cov_pred   = F · cov · Fᵀ + Q     (Q = process noise, grows with dt)
```

**Update** (correct with a new measurement `z = [delay, doppler]`):

```
H = [[1,0,0,0],
     [0,0,1,0]]
innovation = z - H·state
S = H·cov·Hᵀ + R                  (R = measurement noise, scaled by SNR)
K = cov·Hᵀ·S⁻¹                    (Kalman gain)
state = state + K·innovation
cov   = (I - K·H)·cov
```

SNR matters: a strong detection (`high SNR`) shrinks `R`, so the filter trusts it
more. The frame interval `dt` is rebuilt each step because sim nodes can be slow
(40 s) while real nodes are fast (0.5 s).

### Track life cycle (M-of-N)

A new track is **TENTATIVE**. It becomes **ACTIVE** only after it is seen in at
least `M` of the last `N` frames (M-of-N confirmation). Missed frames put it into
**COASTING** (predict only); too many misses delete it. This rejects one-frame
clutter.

```mermaid
stateDiagram-v2
    [*] --> TENTATIVE: first detection
    TENTATIVE --> ACTIVE: M of N frames hit
    TENTATIVE --> [*]: not confirmed in N frames
    ACTIVE --> COASTING: missed frame(s)
    COASTING --> ACTIVE: detected again
    COASTING --> [*]: too many misses (delete)
```

New tracks can be **seeded from ADS-B** when available (better initial velocity),
otherwise from delay/Doppler only.

## 4.2 Single-node arc (one node → a curve)

Code: `libs/retina-geolocator/retina_geolocator/lm_solver_track.py`,
`frontend/src/components/map/bistaticArc.ts`.

One delay value = one ellipse (doc 1). The geolocator can fit a short **track**
(several detections over time) to a constant-velocity model and produce the arc
of likely positions. The displayed dot is the **arc midpoint**, but the real
aircraft is somewhere along the arc — so single-node positions are uncertain by
nature.

The fit minimises, over `[x0, y0, z0, vx, vy, vz]`, the difference between
**measured** and **predicted** delay/Doppler across the track, using
Levenberg–Marquardt least squares. Extra residual terms gently push the solution
to stay inside the antenna beam and above ground. The residual per detection
(simplified):

```
r_delay   = measured_delay   - predicted_delay(position_at_t)
r_doppler = measured_doppler - predicted_doppler(position_at_t, velocity)
```

with the predictions coming straight from the doc-1 formulas, evaluated at
`position = p0 + v · dt` (constant velocity).

> The "frozen blue dots" bug lived here: a flipped sign in the TX unit vector
> (`dx_tx = px - tx` instead of `tx - px`) biased the fitted velocity toward
> zero, so dots looked stuck. Fixed to `tx - px`.

## 4.3 Inter-node association (same target?)

Code: `libs/retina-analytics/src/retina_analytics/association.py`.

Before two nodes can be combined, the system must be sure they see the **same**
aircraft. It does this with **pre-computed overlap grids** plus runtime gates.

**Pre-compute (once per node pair)** — `compute_overlap_zone`:
- Lay a grid of test points (step 3 km, several altitude layers) inside both
  beams.
- For each grid point, compute the expected delay at node A and at node B.
- Store these `(delay_a, delay_b)` pairs.

**At runtime** — `find_associations`:
- For a detection in A and one in B, check if there is a grid point whose
  predicted delays match **both** measurements within the **delay gate** (5 µs).
- Also check the **Doppler gate**: `|doppler_a − doppler_b| ≤ ~90 Hz`.
- If ADS-B hex is present on both, they must be the **same hex** (a strong
  same-target check).

```mermaid
flowchart TB
    DA["detection at node A\n(delay_a, doppler_a)"] --> G{"exists grid point where\n|pred_a - delay_a| < 5us AND\n|pred_b - delay_b| < 5us ?"}
    DB["detection at node B\n(delay_b, doppler_b)"] --> G
    G -- no --> NOPE["not the same target"]
    G -- yes --> DOP{"|doppler_a - doppler_b|\n< ~90 Hz ?"}
    DOP -- no --> NOPE
    DOP -- yes --> CAND["association candidate\n→ solver_queue"]
```

> Important constraint for coverage design: the **Doppler gate** means two nodes
> that use very different transmitters can see the same aircraft yet measure very
> different Doppler, fail the gate, and never associate. Nodes meant to combine
> should share a transmitter (or have similar geometry).

## 4.4 Multi-node solve (curves → a point)

Code: `libs/retina-geolocator/retina_geolocator/multinode_solver.py`.

Given 2+ associated measurements, solve for the target state. Altitude is
**pinned** from the association grid (the layer that matched best), so the
horizontal solve is well-posed even with two nodes.

State: `[x, y, vx, vy, vz]` (position km, velocity m/s). Minimise, with
Levenberg–Marquardt:

```
for each node measurement m:
    pred_delay   = (|target-TX| + |target-RX| - baseline) / c
    pred_doppler = (fc/c) · ( v·û_tx + v·û_rx )
    r_delay   = (m.delay   - pred_delay)   · w
    r_doppler = (m.doppler - pred_doppler) · w · 0.1     # Doppler weighted down
weight w = min(SNR/10, 3)
```

It uses an **analytical Jacobian** (exact derivatives) for speed, Huber loss
(robust to one bad measurement), an exact speed of light, and a starting guess
from the association grid (refined to the ADS-B position when available).

### Rejecting wrong answers

| Check | Why |
| --- | --- |
| velocity bounded to ±300 m/s | physical airliner limit; also stops runaway fits |
| `rms_delay ≤ 3 µs` | a false association leaves big delay residuals (for n≥3) |
| `rms_doppler ≤ 200 Hz` | above the max possible bistatic Doppler = impossible |
| position within ~2 km of the guess | rejects the "mirror" ghost (the wrong ellipse crossing) |
| solved point inside each node's beam | the mirror often lands outside a beam |

```mermaid
flowchart LR
    C["association candidate\n(2+ measurements)"] --> ALT["pin altitude\n(grid layer)"]
    ALT --> LM["Levenberg-Marquardt\nfit [x,y,vx,vy,vz]"]
    LM --> RJ{"pass all reject checks?\n(rms, beam, displacement)"}
    RJ -- no --> DROP["discard solve"]
    RJ -- yes --> FIX["position + velocity\n→ multinode_tracks"]
```

### Why velocity is the weak part (known issue)

With **only two nodes**, position is well-determined but **velocity is often
under-determined**: many velocity vectors fit the two Doppler equations almost
equally. The bounded fit can then run the velocity to the ±300 m/s box corner
(≈ 825 kt at 45°), which looks like an impossibly fast aircraft. Treat any
two-node velocity as a hint, not truth. (This is why a separate, stable
per-track motion estimate is the right long-term design.)

Next: [`05-anomaly-detection.md`](05-anomaly-detection.md) — the anomaly checks,
and how your next tasks fit.
