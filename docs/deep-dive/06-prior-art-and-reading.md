# 6. Prior art and one-day reading list

This file is your shortcut. Instead of a week of hand-collecting links, here are
**8 open-source projects** and a grouped **theory list** that together cover every
stage of RETINA. Each entry says **what it is**, **the one key idea**, and
**which RETINA module it maps to**, so you can read the outside world and the
codebase at the same time.

Audience: a quantitative researcher new to radar. The goal is *understanding*,
not installing anything.

## 6.0 How RETINA maps to the open-source world

RETINA is one pipeline: **raw RF → (delay, Doppler) → track → position → anomaly**.
Almost every stage has a well-known open project that does *only that stage*.
Reading the focused project teaches the stage faster than reading our glue code.

```mermaid
flowchart LR
    RF["raw SDR samples"] -->|"cross-ambiguity\n(range-Doppler map)"| DD["(delay, Doppler)\nper node"]
    DD -->|"Kalman track"| TRK["track"]
    TRK -->|"ellipse intersection"| POS["position"]
    POS -->|"physics / motion checks"| AN["anomaly"]

    RF -.->|"blah2 / Max-Manning passiveRadar / KrakenSDR"| DD
    DD -.->|"adsb2dd makes the truth"| DD
    TRK -.->|"FilterPy + rlabbe book / Stone Soup"| TRK
    POS -.->|"3lips"| POS
    AN  -.->|"Stone Soup track stitching (Task C/D)"| AN
    POS -.->|"readsb / tar1090 = ADS-B truth"| POS
```

**RETINA starts where blah2 ends.** Our simulation produces the `(delay, Doppler,
SNR)` a real passive-radar front-end would output. So the front-end projects
(blah2, Max-Manning, KrakenSDR) show you the *upstream* we abstract away; the
tracking projects (FilterPy, Stone Soup) show you the *exact* algorithms our
backend runs; 3lips shows a *different solver* for the same geometry.

## 6.1 The projects (read in this order)

### 1. blah2 — real-time passive radar front-end ★ start here for "what is a node"

- **Link:** https://github.com/30hours/blah2 · docs http://doc.30hours.dev/blah2
- **What it is:** A complete real-time passive radar in C++. Takes 2 RF channels
  from an RTL-SDR / HackRF / KrakenSDR (one *reference* channel pointed at the
  tower, one *surveillance* channel pointed at the sky) and outputs a live
  **range-Doppler map** — exactly the `(delay, Doppler)` detections RETINA
  consumes.
- **Key idea:** the **cross-ambiguity function** — slide the reference signal in
  time and frequency against the surveillance signal; peaks are targets. Plus
  *direct-signal cancellation* (the tower is a million times louder than the echo,
  so you must subtract it first).
- **Maps to RETINA:** `libs/retina-simulation/.../world.py::generate_detections_for_node`
  *fakes* blah2's output. A real RETINA node would **be** a blah2 box. Read this
  to understand what a physical node actually does before our pipeline starts.
- **Time:** 30 min skim of the README + docs site.

### 2. adsb2dd — ADS-B turned into delay-Doppler truth ★ same author as blah2

- **Link:** https://github.com/30hours/adsb2dd
- **What it is:** A small service that reads aircraft positions from a tar1090
  `aircraft.json` (ADS-B) and computes the **bistatic delay and Doppler** each
  aircraft *should* produce at a given TX/RX pair. Used to validate a passive
  radar against known truth.
- **Key idea:** it is **our `bistatic_models.py` as a standalone web API.** Delay =
  `(R_rx + R_tx − L)`; Doppler = smoothed rate-of-change of bistatic range
  (median over last k=10 samples to fight differentiation noise).
- **Maps to RETINA:** the orchestrator's **ground-truth + ADS-B feed** (doc 2) and
  the formulas in **doc 1**. If you want to check our Doppler math against a
  second independent implementation, this is it.
- **Time:** 20 min. Confirms you understood doc 1.

### 3. Max-Manning/passiveRadar — the best free FM passive-radar tutorial

- **Link:** https://github.com/Max-Manning/passiveRadar ·
  blog https://dopplerfish.com/passive-radar-signal-processing-part-2/
- **What it is:** A full FM-radio passive bistatic radar **in Python** (~240★),
  with recorded aircraft example data. Includes `fast_xambg` (fast cross-ambiguity),
  CFAR detection, and a `simple_kalman_tracker.py`.
- **Key idea:** readable Python for every DSP step RETINA hides, *plus* a minimal
  Kalman tracker you can compare line-by-line with ours. The two-part blog is the
  single clearest beginner explanation of range-Doppler processing.
- **Maps to RETINA:** the whole upstream + a tiny version of `kalman.py`. If blah2
  (C++) is too dense, read this instead.
- **Time:** 1 h (blog parts 1–2 + `simple_kalman_tracker.py`).

### 4. FilterPy + "Kalman and Bayesian Filters in Python" — learn the Kalman filter

- **Links:** book https://github.com/rlabbe/Kalman-and-Bayesian-Filters-in-Python ·
  library https://github.com/rlabbe/filterpy ·
  read online https://rlabbe.github.io/Kalman-and-Bayesian-Filters-in-Python/
- **What it is:** Roger Labbe's free Jupyter book — builds Kalman intuition from
  zero (g-h filter → Kalman → EKF → UKF → particle), with runnable code. FilterPy
  is the companion library.
- **Key idea:** the `predict / update` cycle, `Q` (process noise) vs `R`
  (measurement noise), and *why* a constant-velocity model drifts during
  maneuvers — which is the **root cause of your Task C** track split.
- **Maps to RETINA:** `libs/retina-tracker/.../kalman.py` is a hand-rolled version
  of FilterPy's `KalmanFilter`. Same `F`, `H`, `Q`, `R`. Read chapters 4–8.
- **Time:** half a day if you want depth; 2 h for chapters 4–6 only. **Highest
  value for you.**

### 5. Stone Soup (dstl) — tracking framework + the answer to Tasks C & D

- **Links:** https://github.com/dstl/Stone-Soup ·
  track stitching example
  https://github.com/dstl/Stone-Soup/blob/main/docs/examples/trackfusion/Track_Stitcher_Example.py ·
  ADS-B multi-target paper https://arxiv.org/pdf/2506.07889
- **What it is:** The UK defence lab's open framework for **multi-target tracking
  and state estimation** — data association (nearest-neighbour, GNN, JPDA, MHT),
  multiple filters, simulation, metrics. MIT-licensed, well documented.
- **Key idea for you:** the **`Stitcher`** class. Given disjoint tracks, it
  predicts each track **forward and backward** in time and associates pieces that
  line up. This is *exactly* the **retrospective track stitch (Task C)** you want —
  re-join one aircraft that the live tracker split into two during a maneuver.
  Their **offline** batch design is also the model for **Task D** (anomalies judged
  on the full finished track, not online).
- **Maps to RETINA:** `tracker.py` / `track.py` (association + lifecycle), and the
  *future* offline stitch/anomaly pass. Do not adopt the framework — borrow the
  algorithm. Read the Track_Stitcher example and the data-association tutorial.
- **Time:** 1–2 h on the two examples; skim the ADS-B MTT paper.

### 6. 3lips (30hours) — multistatic localization, a different solver

- **Link:** https://github.com/30hours/3lips · demo https://3lips.30hours.dev/
- **What it is:** Takes delay measurements from **3+ passive radar stations** and
  finds the target by **intersecting ellipses (2D) / ellipsoids (3D)**: sample
  points along each ellipse, keep points where all stations agree within a
  threshold. Renders on a Cesium globe.
- **Key idea:** a **geometric** localizer — *sample-and-intersect* — versus
  RETINA's **algebraic** localizer (Levenberg–Marquardt least-squares in
  `multinode_solver.py`). Same physics (doc 1, "two nodes give a point"), opposite
  numerical method. Great for cross-checking our solver and for the "mirror ghost"
  rejection problem (doc 4).
- **Maps to RETINA:** `libs/retina-geolocator/.../multinode_solver.py` + the
  frontend map.
- **Time:** 30 min.

### 7. KrakenSDR (krakenrf) — what a real coherent node *is*

- **Links:** DoA https://github.com/krakenrf/krakensdr_doa ·
  DAQ https://github.com/krakenrf/heimdall_daq_fw ·
  passive radar https://github.com/krakenrf/krakensdr_pr ·
  product https://www.krakenrf.com/
- **What it is:** A 5-channel **coherent** RTL-SDR (all channels share one clock).
  Coherence is what lets you do **direction finding (DoA)** and passive radar at
  all. `heimdall_daq_fw` is the data-acquisition chain; `krakensdr_doa` is
  direction-of-arrival; `krakensdr_pr` is passive radar.
- **Key idea:** **why a node has a beam.** RETINA's `beam_azimuth_deg` /
  `beam_width_deg` (doc 2) abstracts a real phased/Yagi array's pointing. DoA is
  how a real node would *measure* bearing instead of assuming a fixed beam — useful
  context for improving coverage and for your single-node anomaly work.
- **Maps to RETINA:** the physical `NodeConfig` (doc 2.3) and the beam/coverage
  model. This is the hardware our simulation pretends to be.
- **Time:** 30 min skim.

### 8. readsb + tar1090 (wiedehopf) — the ADS-B truth source

- **Links:** https://github.com/wiedehopf/readsb · https://github.com/wiedehopf/tar1090
- **What it is:** `readsb` decodes ADS-B (aircraft's own GPS broadcast) into
  `aircraft.json`; `tar1090` is the web map for it. Industry-standard, already
  vendored in this repo (`tar1090/` is gitignored).
- **Key idea:** this is the **truth/enrichment** layer, never the radar position.
  adsb2dd (#2) reads exactly this `aircraft.json`. RETINA uses ADS-B the same way:
  to label and to *check* accuracy (doc 3.3), never to place the dot.
- **Maps to RETINA:** the ADS-B enrichment in `aircraft_flush` and the simulation's
  ADS-B stream (doc 2.6).
- **Time:** 15 min.

## 6.2 Theory: Wikipedia, grouped by RETINA stage

One page each, ordered to match the deep-dive docs. Read top-to-bottom and you
have the vocabulary for the whole system in an afternoon.

### For doc 1 — physics and geometry
| Topic | Why it matters here |
| --- | --- |
| [Passive radar](https://en.wikipedia.org/wiki/Passive_radar) | The whole system category. |
| [Bistatic radar](https://en.wikipedia.org/wiki/Bistatic_radar) | TX and RX in different places → the ellipse. |
| [Multistatic radar](https://en.wikipedia.org/wiki/Multistatic_radar) | Why 2+ nodes give a point. |
| [Doppler effect](https://en.wikipedia.org/wiki/Doppler_effect) | The frequency-shift = speed link. |
| [Ambiguity function](https://en.wikipedia.org/wiki/Ambiguity_function) | The delay-Doppler map the front-end produces. |
| [Cross-correlation](https://en.wikipedia.org/wiki/Cross-correlation) | The math behind cross-ambiguity. |
| [Software-defined radio](https://en.wikipedia.org/wiki/Software-defined_radio) | What a node is made of. |
| [Yagi–Uda antenna](https://en.wikipedia.org/wiki/Yagi%E2%80%93Uda_antenna) | Why the beam is a side-looking wedge (doc 2.4). |
| [Local tangent plane coordinates](https://en.wikipedia.org/wiki/Local_tangent_plane_coordinates) | The ENU frame all the math uses. |
| [Mach number](https://en.wikipedia.org/wiki/Mach_number) | The supersonic anomaly threshold (doc 5). |

### For doc 2 — simulation and detection
| Topic | Why it matters here |
| --- | --- |
| [Signal-to-noise ratio](https://en.wikipedia.org/wiki/Signal-to-noise_ratio) | Drives miss probability and measurement noise. |
| [Constant false alarm rate](https://en.wikipedia.org/wiki/Constant_false_alarm_rate) | Real detector threshold; our sim fakes its clutter output. |
| [Clutter (radar)](https://en.wikipedia.org/wiki/Clutter_(radar)) | The false alarms the tracker must survive. |
| [Haversine formula](https://en.wikipedia.org/wiki/Haversine_formula) | Range/bearing on the globe (detection cone). |

### For docs 3–4 — tracking and solving
| Topic | Why it matters here |
| --- | --- |
| [Kalman filter](https://en.wikipedia.org/wiki/Kalman_filter) | The core tracker (`kalman.py`). |
| [Extended Kalman filter](https://en.wikipedia.org/wiki/Extended_Kalman_filter) | Next step if delay/Doppler are linearized in lat/lon. |
| [Radar tracker](https://en.wikipedia.org/wiki/Radar_tracker) | M-of-N lifecycle, gating, GNN/JPDA/MHT association. |
| [Track-before-detect](https://en.wikipedia.org/wiki/Track-before-detect) | Alternative for weak single-node returns. |
| [Multilateration](https://en.wikipedia.org/wiki/Multilateration) | TDOA/FDOA → position; the solver's job. |
| [Levenberg–Marquardt algorithm](https://en.wikipedia.org/wiki/Levenberg%E2%80%93Marquardt_algorithm) | The exact optimizer in both solvers. |
| [Non-linear least squares](https://en.wikipedia.org/wiki/Non-linear_least_squares) | What LM minimizes (delay/Doppler residuals). |
| [Huber loss](https://en.wikipedia.org/wiki/Huber_loss) | Robust loss in `multinode_solver.py`. |

### For doc 5 — anomalies and ADS-B
| Topic | Why it matters here |
| --- | --- |
| [ADS-B](https://en.wikipedia.org/wiki/Automatic_Dependent_Surveillance%E2%80%93Broadcast) | The truth/enrichment channel and spoof target. |
| [Multilateration](https://en.wikipedia.org/wiki/Multilateration) (FDOA section) | Doppler-difference geolocation = the inter-node gate. |

## 6.3 A few papers worth the time

- **Malanowski, *Signal Processing for Passive Bistatic Radar*** (Artech House) —
  the standard textbook. The reference for cross-ambiguity, cancellation, and the
  delay-Doppler-to-position chain. Read chapter intros even if you skip the math.
- **"Two Methods for Target Localization in Multistatic Passive Radar"** (Malanowski) —
  directly the `multinode_solver` problem: ellipse intersection vs. least-squares,
  the two methods 3lips and RETINA each chose.
  https://www.researchgate.net/publication/239766341
- **"Stone Soup: ADS-B-based Multi-Target Tracking"** (arXiv 2506.07889) — a worked
  example of tracking real aircraft with the framework from #5, close to our setup.
  https://arxiv.org/pdf/2506.07889
- **Hackaday, "Passive Radar Explained"** — 15-minute plain-English intro if you
  want a gentle on-ramp first.
  https://hackaday.com/2026/04/12/passive-radar-explained/

## 6.4 If you only have one day

| Time | Read | You will understand |
| --- | --- | --- |
| 0:00–0:30 | Hackaday intro + blah2 README (#1) | What a passive radar node is. |
| 0:30–1:30 | Max-Manning blog parts 1–2 (#3) | Cross-ambiguity → delay-Doppler. |
| 1:30–3:30 | rlabbe book ch. 4–6 (#4) | The Kalman filter in `kalman.py`. |
| 3:30–4:30 | 3lips (#6) + adsb2dd (#2) | Both solvers + the truth math (doc 1). |
| 4:30–6:00 | Stone Soup stitcher + data-association (#5) | The plan for Tasks C and D. |
| skim | KrakenSDR (#7), readsb/tar1090 (#8) | Real hardware + the ADS-B layer. |

**The three that matter most for your next tasks:** rlabbe's Kalman book (#4,
understand the filter), Stone Soup's stitcher (#5, retrospective track join),
and adsb2dd (#2, confirm the delay-Doppler math). Everything else is context.

Back to the [index](README.md).
