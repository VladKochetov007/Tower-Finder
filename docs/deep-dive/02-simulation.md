# 2. The simulation

The simulation invents a world of aircraft and radar nodes, then turns the true
positions into **noisy radar detections**, exactly like real hardware would send.
This is what feeds `testmap`. The backend does **not** know the truth — it only
gets detections, plus a separate "ground truth" feed used only to draw the blue
reference dots and to score accuracy.

Source of truth in code (`libs/retina-simulation/retina_simulation/`):
- `world.py` — the physics world: aircraft, nodes, detection generation.
- `generator.py` — builds the fleet of nodes (where receivers and towers are).
- `orchestrator.py` — runs the world in real time and streams frames over TCP.
- `tower_resolver.py` — looks up real broadcast towers from an API.

## 2.1 Three layers

```mermaid
flowchart TB
    GEN["generator.py\nbuild fleet of nodes\n(RX + TX + beam + range)"] --> CFG["fleet_config.json"]
    CFG --> ORC["orchestrator.py\nopen TCP, run world clock"]
    ORC --> WORLD["world.py: SimulationWorld\naircraft + nodes"]
    WORLD -->|"per node, per tick:\ndelay/Doppler/SNR frame"| ORC
    ORC -->|"TCP :3012 DETECTION"| BE["backend"]
    ORC -->|"HTTP: ground truth + ADS-B"| BE
```

## 2.2 The world: aircraft (`SimulationWorld`, `SimulatedAircraft`)

Each aircraft has a position (lat/lon/alt), a velocity (ENU km/s), a heading, a
type, and a list of **waypoints** (real US airports) it flies between.

When the world needs a new aircraft (`_spawn_aircraft`), it rolls a type:

| Type | Default share | Speed | Altitude | ADS-B? |
| --- | --- | --- | --- | --- |
| commercial aircraft | ~70% | 120–270 m/s | 5–12 km | usually yes |
| dark aircraft | 15% | 120–270 m/s | 5–12 km | no transponder |
| drone | 10% | 10–60 m/s | 50–500 m | no |
| anomalous | 5% | 10–500 m/s | 0.3–15 km | yes |

(Shares are runtime-adjustable: `frac_anomalous`, `frac_drone`, `frac_dark`.)

Important spawn trick: a new aircraft is placed **inside a real node's beam** so
it is actually detectable. The code anchors it near a random node and offsets it
**broadside** to that node's RX→TX baseline (because the antenna points
broadside — see 2.4).

### Movement (`_update_aircraft`, one call per tick)

```mermaid
flowchart TB
    S["aircraft at time t"] --> EV{"scheduled anomaly\nevent due?"}
    EV -- yes --> FIRE["fire event\n(hijack / spoof / orbit / ...)"]
    EV -- no --> NAV
    FIRE --> NAV["steer toward next waypoint\n(max turn ~3 deg/s)"]
    NAV --> MOVE["move position by velocity*dt\nclamp altitude 0.1-15 km"]
    MOVE --> PERT{"anomalous?"}
    PERT -- no --> J["small random jitter"]
    PERT -- yes --> ER["erratic: rare instant stop,\nspeed jump, sharp turn"]
```

Normal aircraft fly smoothly between waypoints at a standard ~3°/s turn rate.
Anomalous ones occasionally do physically extreme things (instant stop, sudden
180° turn, speed jump).

### Injected anomaly events (the "UFO" behaviours)

About 8% of normal commercial aircraft get a **scheduled** event that fires
30–120 s after spawn (`_maybe_schedule_anomaly`, `_fire_anomaly_event`):

| Event | What it does | What it should trip later |
| --- | --- | --- |
| `hijack` | jump to 360–550 m/s (supersonic) + reverse heading | supersonic, instant_acceleration |
| `spoof` | freeze the **reported** ADS-B position; the aircraft keeps flying for real | position_mismatch (radar ≠ ADS-B) |
| `orbit` | stop following waypoints, circle at ~6°/s | sustained_orbit |
| `altitude_jump` | teleport altitude by ±3–8 km | altitude_jump |
| `id_swap` | change the ADS-B hex mid-flight | identity_swap |

These exist so the anomaly detectors (doc 5) have something to catch.

## 2.3 The world: nodes (`NodeConfig`)

A node is one receiver paired with one transmitter, plus a beam shape:

| Field | Meaning |
| --- | --- |
| `rx_lat/rx_lon/rx_alt_ft` | the receiver location |
| `tx_lat/tx_lon/tx_alt_ft` | the broadcast tower it listens to |
| `fc_hz` | tower frequency |
| `beam_azimuth_deg` | direction the antenna points |
| `beam_width_deg` | how wide the beam is (~40°) |
| `max_range_km` | how far it can detect (~50 km) |

## 2.4 How a node "sees" an aircraft (`generate_detections_for_node`)

This is the heart of the simulation: turning true positions into the noisy
`(delay, Doppler, SNR)` the backend receives.

```mermaid
flowchart TB
    A["for each aircraft"] --> CONE{"in detection cone?\n(range <= max_range AND\nbearing within beam_width/2)"}
    CONE -- no --> SKIP["skip"]
    CONE -- yes --> GEO["compute true bistatic\ndelay + Doppler (doc 1)"]
    GEO --> SNR["SNR = 25 - 10*log10(dist)\n+ noise, floor 4 dB"]
    SNR --> MISS{"random miss?\nP(miss) rises as SNR drops\n(~5% strong ... ~40% weak)"}
    MISS -- miss --> SKIP
    MISS -- keep --> NOISE["add measurement noise:\ndelay ~0.1 us, Doppler ~2 Hz\n(scaled by 1/SNR)"]
    NOISE --> OUT["append delay/Doppler/SNR\n(+ ADS-B entry if aircraft has it)"]
    OUT --> CLUT["add a few clutter\nfalse alarms (Poisson)"]
```

The detection cone test (`_aircraft_in_detection_cone`):

```
distance  = haversine(RX, aircraft)        ; reject if > max_range_km
bearing   = bearing(RX -> aircraft)
off_axis  = |bearing - beam_azimuth|       ; reject if > beam_width / 2
```

The beam azimuth is set automatically when a node is added
(`SimulationWorld.add_node`): it points **broadside** (perpendicular) to the
RX→TX baseline, because a Yagi antenna sees aircraft best to its side:

```
beam_azimuth = bearing(RX -> TX) + 90°
```

This is why coverage is a narrow wedge, not a full circle — a real limit, and
the reason "not every plane is detected" (which the boss confirmed is fine).

### Why detections are noisy on purpose
- **SNR drops with distance** (`25 - 10·log10(dist)`), so far aircraft are weak.
- **Weak signals are sometimes missed** (probability up to ~40%).
- **Delay/Doppler get Gaussian noise** that grows as SNR falls.
- **Clutter**: a few random false detections per frame (Poisson-distributed).

So the backend must track through gaps, noise, and false alarms — that is what
the tracker and solver in doc 4 are for.

## 2.5 The fleet generator (`generator.py`)

Decides **where** nodes are. Real broadcast towers come from a hardcoded list
plus an optional live API (`tower_resolver`). Receivers are placed near a tower
but **on land** (water rejection uses Natural Earth coastline polygons; without
the `shapely` library it falls back to coarse bounding boxes).

Node kinds it can produce:

| Kind | Purpose |
| --- | --- |
| metro nodes | clustered near big-city towers (most nodes) |
| solo nodes | isolated rural towers, far from others (single-node only) |
| cluster nodes | a group sharing one TX, to guarantee multi-node overlap |

> Note: this session's "coverage cell" experiment was reverted. The current code
> is the committed baseline: metro + solo + simple cluster.

## 2.6 The orchestrator (`orchestrator.py`)

Runs everything in real time:

1. Build the `SimulationWorld`, add every node from the fleet config.
2. Open one TCP connection per node to the backend and do the handshake
   (`HELLO → CONFIG → CONFIG_ACK`). **The backend learns about nodes from this
   handshake** — there is no node config file on the backend side.
3. Every tick: `world.step(dt)` moves all aircraft, then
   `generate_all_frames()` makes one detection frame per node, sent as
   `DETECTION` messages over TCP.
4. Separately POST to the backend: the **ground truth** positions (for the blue
   dots and accuracy scoring) and the **ADS-B** feed (used as truth/enrichment).

```mermaid
sequenceDiagram
    participant ORC as orchestrator (per node)
    participant BE as backend (TCP :3012)
    ORC->>BE: HELLO (node_id, is_synthetic)
    ORC->>BE: CONFIG (rx/tx/beam/range)
    BE-->>ORC: CONFIG_ACK (config_hash)
    loop every tick (~0.5 s)
        ORC->>BE: DETECTION (delay[], doppler[], snr[], adsb[])
    end
    ORC->>BE: HTTP POST ground-truth + ADS-B (~1-2 s)
```

Next: [`03-architecture-and-modules.md`](03-architecture-and-modules.md) — how
the backend turns those frames into tracks on the map.
