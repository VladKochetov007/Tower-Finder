`# RETINA deep dive

This folder explains **how the RETINA passive-radar system works**, from the
physics up to the live map. It is written for someone who wants to understand
the system deeply, not just run it. Language is kept simple on purpose.

> If you only want to run the project, read the top-level `ONBOARDING.md`.
> This folder is about **how and why** it works.

## What RETINA is, in one paragraph

RETINA finds aircraft **without its own transmitter**. It listens to signals
that already exist in the air — FM/TV broadcast towers. When an aircraft flies
through, it reflects those signals. A ground **receiver** hears two copies of the
same broadcast: one straight from the tower, and one bounced off the aircraft.
The bounced copy arrives a little later (extra path length) and with a small
frequency change (Doppler, because the aircraft moves). From those two numbers —
**delay** and **Doppler** — the system reconstructs where the aircraft is and how
fast it moves. This is called **bistatic passive radar** ("bistatic" = the
transmitter and receiver are in different places).

## Read in this order

1. [`01-passive-radar-physics.md`](01-passive-radar-physics.md) — the physics and
   the core math: bistatic delay, bistatic Doppler, and how Doppler gives speed.
2. [`02-simulation.md`](02-simulation.md) — how the simulation invents aircraft,
   places radar nodes, and turns truth into noisy detections. Includes the
   anomaly events it injects (UFO-like behaviour).
3. [`03-architecture-and-modules.md`](03-architecture-and-modules.md) — the module
   map, what each library does, and how a detection flows to the screen.
4. [`04-tracking-and-solving.md`](04-tracking-and-solving.md) — the Kalman
   tracker, single-node arc, inter-node association, and the multi-node solver
   that gives a real position.
5. [`05-anomaly-detection.md`](05-anomaly-detection.md) — every anomaly check the
   system runs today, the math behind each, and how your planned next tasks
   (single-node Doppler anomalies, 10g, the cross-track "jump" fix) map onto it.
6. [`06-prior-art-and-reading.md`](06-prior-art-and-reading.md) — 8 open-source
   projects and a grouped theory list, each mapped to the RETINA module it
   explains. A one-day study plan instead of a week of hand-collecting links.
7. [`07-research-directions.md`](07-research-directions.md) — verdicts on the
   constants/numba refactors, one architecture the boss will like (retrospective
   track-quality layer), and arXiv papers mapped to the 4 next tasks.

## The 60-second mental model

```mermaid
flowchart LR
    TX["Broadcast tower (TX)\nFM / TV signal"] -->|direct signal| RX["Receiver node (RX)"]
    TX -->|signal| AC["Aircraft"]
    AC -->|echo| RX
    RX -->|"delay + Doppler\nper detection"| BE["Backend pipeline"]
    BE -->|"track + position"| MAP["Live web map"]
```

- **One receiver** can only place the aircraft on a **curve** (an ellipse arc),
  not a point — see doc 4.
- **Two or more receivers** seeing the same aircraft can cross their curves and
  get a **point** — this is the multi-node solve.
- A **single receiver** can still detect some **anomalies** (too fast, impossible
  acceleration) from physics alone — see doc 5. This is the key idea behind your
  next tasks.

## Glossary (quick reference)

| Term | Meaning |
| --- | --- |
| **TX / illuminator** | Broadcast tower whose signal is reused. Not ours. |
| **RX / node** | Our ground receiver. |
| **Bistatic delay** | Extra time for the echo path vs the direct path. Units: microseconds (µs). |
| **Bistatic Doppler** | Frequency shift of the echo, caused by aircraft motion. Units: Hz. |
| **Baseline** | The straight line between one TX and one RX. |
| **Detection** | One `(delay, Doppler, SNR)` measurement from one node at one time. |
| **Track** | A detection followed over time, smoothed by a Kalman filter. |
| **Solve / fix** | A position (lat/lon) computed from one or more tracks. |
| **ADS-B** | The signal real aircraft broadcast with their own GPS position. Used as *truth* for checking, never to place the dot. |
| **Ground truth** | In simulation, the real invented position of an aircraft (the "blue dot"). |
| **Arc / ellipse arc** | The set of possible positions from a single node. |
| **Anomaly** | A track that breaks physics or normal flight (supersonic, 10g, etc.). |

See the next files for the details.
