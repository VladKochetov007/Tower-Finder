# 1. Passive radar physics and core math

This file explains the two numbers RETINA measures — **delay** and **Doppler** —
and the formulas used everywhere in the code. Keep this open while reading the
solver docs.

Source of truth in code:
- `libs/retina-geolocator/retina_geolocator/bistatic_models.py`
- `libs/retina-simulation/retina_simulation/world.py` (`_bistatic_delay`, `_bistatic_doppler`)

## 1.1 The geometry

Three points matter: the transmitter **TX**, the receiver **RX**, and the
**target** (aircraft). All positions are in a local **ENU** frame (East, North,
Up) in kilometres, with the RX usually at the origin.

```mermaid
flowchart LR
    TX(("TX")) -- "direct path (baseline) L" --> RX(("RX"))
    TX -- "R_tx" --> T(("target"))
    T -- "R_rx" --> RX
```

- `R_tx` = distance TX → target
- `R_rx` = distance target → RX
- `L` = distance TX → RX (the **baseline**, fixed and known)

## 1.2 Bistatic delay (where, roughly)

The echo travels `R_tx + R_rx`. The direct signal travels `L`. The receiver can
measure the **difference** in arrival time, because it hears both. So:

```
differential_range = (R_tx + R_rx) - L          [km]
delay              = differential_range / c       [µs]
```

with the speed of light `c = 0.299792458 km/µs`.

Key facts:
- `delay >= 0` always (echo path is never shorter than the baseline).
- A fixed delay value does **not** give a point. All targets with the same
  `R_tx + R_rx` lie on an **ellipse** with TX and RX as the two focus points.
  In 3D it is an **ellipsoid**; on the map you see an **arc**. This is why one
  node alone cannot pinpoint an aircraft.

```mermaid
flowchart TB
    subgraph "Constant-delay ellipse (one node)"
      TXp(("TX (focus)")) -.-> E["every point on this ellipse\ngives the SAME delay"]
      RXp(("RX (focus)")) -.-> E
    end
```

In code (`bistatic_delay`):

```python
bistatic_range     = dist_tx_to_target + dist_target_to_rx
differential_range = bistatic_range - dist_tx_to_rx
delay              = differential_range / 0.299792458   # µs
```

## 1.3 Bistatic Doppler (how fast, roughly)

When the aircraft moves, both path legs change length over time. That changes the
echo frequency. The shift has **two** contributions (TX leg and RX leg), which is
why it is called *bistatic* Doppler.

Let `v` be the aircraft velocity vector. Let `û_tx` be the unit vector from the
**target toward TX**, and `û_rx` the unit vector from the **target toward RX**.
The radial speed along each leg is the dot product of `v` with that unit vector:

```
v_radial_tx = v · û_tx
v_radial_rx = v · û_rx

f_doppler = (f_c / c) · (v_radial_tx + v_radial_rx)     [Hz]
```

where `f_c` is the tower frequency (Hz) and `c = 299792.458 km/s`.

Notes:
- The factor is `f_c / c = 1 / λ` (one over the wavelength).
- Doppler is **signed**: positive when the aircraft closes the paths, negative
  when it opens them.
- The sign of `û_tx` matters. A wrong sign here was the historical "frozen blue
  dots" bug: it biased the fitted speed toward zero.

In code (`bistatic_doppler`):

```python
unit_to_tx  = (tx - target) / |tx - target|
unit_to_rx  = (rx - target) / |rx - target|
v_radial_tx = dot(velocity, unit_to_tx)     # velocity in km/s
v_radial_rx = dot(velocity, unit_to_rx)
doppler     = (frequency / 299792.458) * (v_radial_tx + v_radial_rx)
```

## 1.4 From Doppler to speed (the single-node superpower)

This is the most important formula for your planned anomaly work.

If you ignore geometry and treat the bistatic case like the simpler monostatic
case, the Doppler shift relates to a radial speed `v` by:

```
f_doppler ≈ 2 · v · f_c / c        ⇒        v ≈ f_doppler · c / (2 · f_c)
```

The tracker uses exactly this to estimate a **lower bound on speed from one node,
with no server and no ADS-B** (`track.py::_check_doppler_anomaly`):

```python
velocity_ms = doppler * SPEED_OF_LIGHT / (2 * fc)     # c = 299792458 m/s
```

Why this is a **minimum** speed, not the true speed:
- The factor `2` is the best case (aircraft moving straight along a path leg).
- For a real bistatic geometry the true factor is `(û_tx + û_rx) · v̂`, whose
  magnitude is between `0` and `2`. So the same Doppler can come from a faster
  aircraft at a worse angle.
- Therefore `v_estimated ≤ v_true`. If even this **lower bound** is already
  supersonic, the aircraft is *definitely* supersonic — a solid anomaly with one
  node. (This is your "estimate min speed with Doppler" idea, and the
  "difference of Doppler and velocity is at most 2x" point.)

The Mach-1 trigger in code (`config.py::get_mach1_doppler_threshold`):

```
doppler_threshold = 2 · Mach1 · f_c / c          # Mach1 = 343 m/s
```

If `|doppler| > doppler_threshold`, the implied minimum speed is above Mach 1.

## 1.5 Units cheat-sheet (easy to get wrong)

| Quantity | Unit in code | Note |
| --- | --- | --- |
| Positions | km (ENU) | RX often at origin |
| Velocity (physics models) | km/s | `bistatic_doppler` divides m/s by 1000 |
| Velocity (solver state, ADS-B) | m/s | converted near the boundary |
| Delay | µs | `c = 0.299792458 km/µs` |
| Doppler | Hz | `c = 299792.458 km/s`, or `299792458 m/s` |
| Speed of light | both forms used | km/µs **and** m/s — check the constant |

## 1.6 Why two nodes give a point

Each node gives one ellipse. Two nodes that see the **same** aircraft give two
ellipses. They cross at (usually) two points — the true position and a "mirror"
ghost. The solver picks the right one using the beam direction and the initial
guess (see doc 4).

```mermaid
flowchart TB
    A["Node A ellipse"] --> X["crossing points"]
    B["Node B ellipse"] --> X
    X --> P["true position (kept)"]
    X --> G["mirror ghost (rejected)"]
```

Next: [`02-simulation.md`](02-simulation.md) — how the simulation makes aircraft
and turns them into the delay/Doppler numbers above.
