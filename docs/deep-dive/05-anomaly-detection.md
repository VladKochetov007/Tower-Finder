# 5. Anomaly detection (and your next tasks)

This file lists every anomaly check the system runs today, the math and
threshold behind each, and whether it needs ADS-B or works from radar alone.
Then it maps your planned next tasks onto this picture. **Nothing here is a task
list — it is context so you can decide how to build them.**

Code: `libs/retina-tracker/retina_tracker/track.py` (the `_check_*` methods),
thresholds in `config.py`.

## 5.1 The checks that exist today

Each runs on every track update (`Track.update`). Most read the aircraft's own
ADS-B report; only one is pure radio.

| Anomaly type | Trigger (threshold) | Inputs used | Works with ONE node, no server? |
| --- | --- | --- | --- |
| `supersonic` | implied speed > Mach 1 (343 m/s) | **Doppler** (or ADS-B gs) | **Yes** — Doppler-only path |
| `instant_acceleration` | accel > 15 m/s² | ADS-B gs over time | No (needs ADS-B) |
| `anomalous_acceleration` | accel > 98.1 m/s² (**10 g**) | ADS-B gs over time | No (needs ADS-B) |
| `instant_direction_change` | turn rate > 30°/s | ADS-B track over time | No |
| `sustained_orbit` | big cumulative heading change in a window | ADS-B track | No |
| `position_mismatch` (spoof) | reported position barely moves vs `gs·dt` | ADS-B lat/lon + gs | No |
| `altitude_jump` | altitude change > 8000 ft in one frame | ADS-B alt_baro | No |
| `identity_swap` | ADS-B hex changes (2 frames) | ADS-B hex | No |
| `long_hover` | position fixed for 15 min | ADS-B lat/lon | No |

So today the system is mostly an **ADS-B sanity checker**: it compares what an
aircraft *says* against physics and against the radar. The one true radio-only
check is `supersonic`.

### The radio-only supersonic check (the model for your work)

`Track._check_doppler_anomaly`:

```python
velocity_ms = doppler * SPEED_OF_LIGHT / (2 * fc)   # min speed from Doppler
if doppler >= get_mach1_doppler_threshold():        # = 2 * 343 * fc / c
    -> flag "supersonic"
```

Why it is valid with one node and no server (recap from doc 1):
- `v_min = |doppler| · c / (2 · fc)` is the **smallest** speed that could make
  that Doppler, because the bistatic factor `(û_tx + û_rx)·v̂` is at most 2.
- If `v_min` is already supersonic, the real aircraft is *definitely*
  supersonic. No position, no second node, no ADS-B needed.

```mermaid
flowchart LR
    D["one detection\nDoppler value"] --> V["v_min = |doppler|*c/(2*fc)"]
    V --> Q{"v_min > Mach 1?"}
    Q -- yes --> A["definitely supersonic\n(anomaly, single node)"]
    Q -- no --> M["maybe normal\n(angle unknown)"]
```

## 5.2 How your next tasks map onto this

### Task A — more single-node, RF-only anomalies ("UFO at the node")

> "On individual node level we can find anomalies like UFOs… single point can't
> [position]… estimate min speed with Doppler… supersonic = anomaly… biggest
> difference of Doppler and velocity is 2x as expected; if not, anomaly."

- **Min-speed-from-Doppler → supersonic**: already exists
  (`_check_doppler_anomaly`). It is the template. You could lower/raise the
  threshold, or report the implied `v_min` as a field, but the mechanism is done.
- **"Doppler vs velocity at most 2x" check**: this is the new idea. The bistatic
  factor obeys `0 ≤ (û_tx + û_rx)·v̂ ≤ 2`. So:

  ```
  observed_factor = |doppler| · c / (fc · v_known)
  ```

  If `observed_factor > 2` (plus a noise margin), the pair *(Doppler, speed)* is
  **physically impossible** → anomaly. Two ways to get `v_known`:
  - from ADS-B `gs` (then it is an ADS-B-vs-radar consistency check), or
  - from the track's own fitted speed.
  Where it would live: a new `_check_*` in `track.py`, run per detection. It does
  **not** need a position fix, so it is single-node friendly.

- **Reality check**: the exact factor needs the geometry (`û_tx`, `û_rx`), which
  needs a position. Single node has no exact position. So the **inequality**
  (`≤ 2`) is the strongest thing provable with one node — which is exactly the
  point you made.

### Task B — extreme acceleration / 10 g

> "If a plane flying more with 10G… not sure we can with single node… difference
> in Doppler shift."

- A **10 g** check already exists (`_check_anomalous_acceleration`,
  `ANOMALOUS_ACCEL_MS2 = 98.1`) but it uses **ADS-B gs** over time.
- To make it **radio-only**, you would track the **Doppler rate** instead: the
  change of the Doppler-implied min speed between detections. Rough idea:

  ```
  a_min ≈ |Δv_min| / Δt,    where v_min = |doppler|·c/(2·fc)
  ```

  This is again a **lower bound** on acceleration (same 2× argument), so if even
  `a_min > 10 g`, it is real. The tracker already keeps Doppler in its state
  (`doppler_rate`), so the signal is available. Single-node feasibility: partial
  — you get a lower bound, which is enough to flag the extreme cases.

### Task C — cross-track "jump" that splits one plane into two

> "After Kalman filtering (which is fine) during speed/acceleration changes the
> object can move ~a couple km across the motion axis, and it thinks it is a
> different aircraft. Good to fix at least retrospectively."

What is happening:
- The tracker associates detections **frame to frame** by nearest neighbour in
  delay/Doppler. During a manoeuvre the predicted state lags the real one, the
  innovation grows, and a detection can fall outside the gate → a **new track**
  is born while the old one dies. One aircraft becomes two track IDs.
- This is a **track-continuity / re-identification** problem, not a physics bug.

Where it lives: `retina-tracker/tracker.py` (the association/gating step) and the
track lifecycle in `track.py`. A **retrospective** fix (your preference) would,
**offline**, stitch tracks back together: when track B starts near where track A
ended, with a compatible delay/Doppler trend and (if present) the same ADS-B hex,
merge them. Doing it offline avoids fighting the real-time filter and lets you use
the *future* of the track to decide.

```mermaid
flowchart LR
    A["track A\n(ends during manoeuvre)"] --> M{"offline stitch:\nsame hex OR\nclose end/start in\ntime + delay/Doppler?"}
    B["track B\n(starts just after)"] --> M
    M -- yes --> ONE["merge into one track"]
    M -- no --> KEEP["keep separate"]
```

### Task D — anomaly detection should be retrospective (offline)

> "Anomaly detection shouldn't work online. We do it retrospectively."

Today the `_check_*` methods run **online**, inside `Track.update`, one frame at
a time. A retrospective design would instead run over a **finished track's full
history** (`Track.history` already stores every state, measurement, and
timestamp; tracks are also archived to Parquet via `track_archive`). Benefits:
- See the whole manoeuvre before judging (fewer false positives).
- Can stitch split tracks first (Task C), then judge the merged track.
- Can use heavier math without slowing the live feed.

Where the data already is:
- `Track.history` — in-memory recent history per track.
- `backend/services/track_writer.py` + `services/tasks/track_archive.py` — write
  tracks to Parquet for offline analysis.

## 5.3 Summary picture

```mermaid
flowchart TB
    subgraph node["Single node (no server) — RF only"]
      S1["supersonic from Doppler  (exists)"]
      S2["Doppler-vs-speed > 2x impossible  (new, Task A)"]
      S3["Doppler-rate → min acceleration / 10g  (new, Task B)"]
    end
    subgraph server["Server / multi-node + ADS-B"]
      M1["accel, turn, orbit, spoof, alt-jump,\nid-swap, hover  (exist, ADS-B based)"]
      M2["track stitching to fix split IDs  (new, Task C)"]
    end
    subgraph offline["Retrospective (Task D)"]
      O1["run checks over full track history\nafter stitching"]
    end
    node --> offline
    server --> offline
```

## 5.4 Where to look in code

| You want to… | Look at |
| --- | --- |
| add/adjust a per-track anomaly check | `libs/retina-tracker/retina_tracker/track.py` (`_check_*`) |
| change thresholds | `libs/retina-tracker/retina_tracker/config.py` |
| use Doppler-implied speed | `_check_doppler_anomaly`, formula `doppler·c/(2·fc)` |
| fix track splitting | `libs/retina-tracker/retina_tracker/tracker.py` (association/gating) |
| run things offline | `Track.history`, `backend/services/track_writer.py`, `services/tasks/track_archive.py` |
| see anomalies on the map | backend marks `anomaly_hexes`; frontend draws a red ring |

Back to the [index](README.md).
