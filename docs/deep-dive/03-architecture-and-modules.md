# 3. Architecture and modules

This file shows the whole system as boxes, and follows one detection from the
wire to the screen.

## 3.1 Repository map

```mermaid
flowchart TB
    subgraph repo["Tower-Finder (parent repo)"]
      BE["backend/  — FastAPI server\n(TCP intake, pipeline glue, API, WebSocket)"]
      FE["frontend/ — React + Leaflet live map"]
      DASH["dashboard/ — admin app"]
      subgraph libs["libs/ (git submodules)"]
        SIM["retina-simulation\nworld, fleet, orchestrator"]
        TRK["retina-tracker\nKalman tracker + anomaly checks"]
        GEO["retina-geolocator\nbistatic models + LM/multinode solvers"]
        ANA["retina-analytics\ninter-node association, coverage, trust"]
        CUS["retina-custody\nsigning / chain-of-custody"]
      end
    end
    SIM -. "TCP frames" .-> BE
    BE --> TRK
    BE --> GEO
    BE --> ANA
    BE --> CUS
    BE -->|WebSocket| FE
    BE -->|REST| DASH
```

What each library does:

| Library | Responsibility | Key files |
| --- | --- | --- |
| **retina-simulation** | Invent aircraft + nodes, emit fake detections | `world.py`, `generator.py`, `orchestrator.py` |
| **retina-tracker** | Follow each node's detections over time; Kalman filter; per-track anomaly checks | `tracker.py`, `track.py`, `kalman.py` |
| **retina-geolocator** | Physics models; single-node track fit; multi-node position solve | `bistatic_models.py`, `lm_solver_track.py`, `multinode_solver.py` |
| **retina-analytics** | Decide which detections from different nodes are the same target; coverage maps; node trust | `association.py`, `coverage.py`, `trust.py` |
| **retina-custody** | Sign detection packets, hash chains (data integrity) | `crypto_backend.py`, `hash_chain.py` |
| **backend** | Wire it all together; sockets, queues, threads, API, WebSocket | `services/frame_processor.py`, `services/tcp_handler.py`, `services/tasks/*` |

## 3.2 Backend internals (queues and workers)

The backend is one FastAPI process with an asyncio event loop plus thread pools.
Heavy CPU work (tracking, solving) runs off the event loop so the sockets stay
responsive.

```mermaid
flowchart TB
    TCP["tcp_handler\nTCP :3012"] -->|"DETECTION → put"| FQ[["frame_queue\n(asyncio, max 10000)"]]
    TCP -->|"CONFIG → register_node"| REG["associator + analytics\nregister node geometry"]

    FQ --> FW["frame workers\nprocess_one_frame\n(thread pool)"]
    FW --> PIPE["per-node PassiveRadarPipeline\n= retina-tracker (Kalman)"]
    FW --> ASSOC["associator.submit_frame\nmatch detections across nodes"]
    ASSOC -->|"n_nodes >= 2 candidate"| SQ[["solver_queue\n(thread queue, max 200)"]]
    SQ --> SW["solver workers (2)\nsolve_multinode\n(retina-geolocator)"]
    SW --> MNT["state.multinode_tracks"]
    PIPE --> GEOA["state.active_geo_aircraft\n(single-node tracks)"]

    GEOA --> AGG["aircraft_flush_task (~2 Hz)\nbuild_combined_aircraft_json"]
    MNT --> AGG
    AGG --> WS["WebSocket broadcast"]
    WS --> FE["frontend map"]
```

Key state (all in `backend/core/state.py`):

| State | Holds |
| --- | --- |
| `frame_queue` | incoming detection frames waiting to be processed |
| `node_pipelines` | one Kalman tracker per node |
| `node_associator` | overlap grids for every node pair |
| `solver_queue` | multi-node candidates waiting to be solved |
| `active_geo_aircraft` | latest single-node track per aircraft |
| `multinode_tracks` | latest multi-node solve per (ephemeral) key |
| `track_histories` | recent positions per aircraft (the trail) |
| `ground_truth_trails` | the blue reference dots from the sim |

## 3.3 One detection's journey (end to end)

```mermaid
sequenceDiagram
    participant N as node (sim or real)
    participant TCP as tcp_handler
    participant FW as frame worker
    participant TRK as tracker (Kalman)
    participant AS as associator
    participant SV as solver worker
    participant AG as aircraft_flush
    participant UI as map

    N->>TCP: DETECTION {delay[], doppler[], snr[], adsb[]}
    TCP->>FW: enqueue frame
    FW->>TRK: feed detections → update tracks
    TRK-->>FW: per-node tracks (delay/Doppler state)
    FW->>AS: submit_frame (gate against other nodes)
    AS-->>SV: if 2+ nodes agree → solve candidate
    SV-->>SV: solve_multinode → lat/lon + velocity
    Note over FW: single-node tracks → arc midpoint position
    AG->>AG: combine single-node + multinode + ADS-B enrich
    AG->>UI: WebSocket push (aircraft list)
```

Two position paths exist:

1. **Single node**: the tracker gives a delay/Doppler state; the geolocator
   turns it into an **arc**, and the displayed dot is the arc midpoint. Position
   is uncertain (somewhere on the arc). Marked `single_node_ellipse_arc`.
2. **Multiple nodes**: the associator confirms 2+ nodes see the same target; the
   multi-node solver crosses the ellipses into a real **point**. Marked
   `multinode_solve`. More accurate.

ADS-B (when present) is used to **enrich** (callsign, altitude, speed) and to
**check** accuracy — it never replaces the radar-derived position. That is the
whole point of a radar system.

## 3.4 The surfaces (who sees what)

| Subdomain | Shows | Notes |
| --- | --- | --- |
| `testmap` | simulation fleet aircraft | main dev/demo surface; ground-truth blue dots ON |
| `map` | only real radar nodes | production; ground-truth OFF |
| `dashboard` | node ownership, metrics, MLAT checks | auth required |
| Tower Finder | `/api/towers` illuminator search | the original feature |

Next: [`04-tracking-and-solving.md`](04-tracking-and-solving.md) — the math of
the tracker and the two solvers.
