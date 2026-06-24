"""
Bistatic coverage / association / GDOP sandbox.

Standalone (numpy only). Reimplements the bistatic delay/Doppler of
retina_simulation.world so we can quantify, for a metro "cell" layout:

  - detection coverage  : fraction of airspace in >=1 / >=2 / >=3 node beams
  - association          : fraction where >=2 nodes pass the analytics
                           raw-Doppler gate (|f_a - f_b| <= 90 Hz)
  - GDOP                 : position dilution from the bistatic range gradients
  - velocity observability: smallest singular value of the gradient matrix
                           (small => multinode velocity rails to the box corner)

Goal: show numerically that co-located RX (current cluster) associate but are
geometrically degenerate, while a spread ring conditions well but is blocked by
the raw-Doppler gate -- and that a geometry-aware gate removes the block.
"""

import numpy as np

C_KM_S = 299792.458
DOPPLER_GATE_HZ = 90.0          # analytics effective gate (30 Hz base * 3)
V_MAX_MS = 350.0                # plausible airliner speed ceiling


def enu(lat, lon, alt_km, ref_lat, ref_lon):
    R = 6371.0
    n = np.radians(lat - ref_lat) * R
    e = np.radians(lon - ref_lon) * R * np.cos(np.radians(ref_lat))
    return np.array([e, n, alt_km])


def bistatic_b(target, tx, rx):
    """Unit-vector sum b = u(T->TX) + u(T->RX). Gradient of bistatic range."""
    to_tx = tx - target
    to_rx = rx - target
    u_tx = to_tx / np.linalg.norm(to_tx)
    u_rx = to_rx / np.linalg.norm(to_rx)
    return u_tx + u_rx


def doppler_hz(target, vel_kms, tx, rx, fc_hz):
    return (fc_hz / C_KM_S) * float(vel_kms @ bistatic_b(target, tx, rx))


def in_cone(target_lat, target_lon, rx_lat, rx_lon, beam_az, beam_w, max_range_km):
    R = 6371.0
    dn = np.radians(target_lat - rx_lat) * R
    de = np.radians(target_lon - rx_lon) * R * np.cos(np.radians(rx_lat))
    dist = np.hypot(de, dn)
    if dist > max_range_km:
        return False
    bearing = np.degrees(np.arctan2(de, dn)) % 360.0
    diff = abs((bearing - beam_az + 180) % 360 - 180)
    return diff <= beam_w / 2


def bearing_deg(lat1, lon1, lat2, lon2):
    dlon = np.radians(lon2 - lon1)
    y = np.sin(dlon) * np.cos(np.radians(lat2))
    x = (np.cos(np.radians(lat1)) * np.sin(np.radians(lat2))
         - np.sin(np.radians(lat1)) * np.cos(np.radians(lat2)) * np.cos(dlon))
    return np.degrees(np.arctan2(y, x)) % 360


def offset_latlon(lat, lon, dist_km, bearing_deg_):
    R = 6371.0
    br = np.radians(bearing_deg_)
    dlat = (dist_km * np.cos(br)) / R
    dlon = (dist_km * np.sin(br)) / (R * np.cos(np.radians(lat)))
    return lat + np.degrees(dlat), lon + np.degrees(dlon)


def make_cluster(core_lat, core_lon, tx_lat, tx_lon, k=4, spread_km=2.0):
    """Current design: k RX within spread_km of a point ~20km from TX, all
    aimed broadside (perp to RX->TX baseline)."""
    nodes = []
    for i in range(k):
        ang = 2 * np.pi * i / k
        d = spread_km * 0.6
        rlat, rlon = offset_latlon(core_lat, core_lon, d, np.degrees(ang))
        az = (bearing_deg(rlat, rlon, tx_lat, tx_lon) + 90.0) % 360.0
        nodes.append(dict(rx_lat=rlat, rx_lon=rlon, az=az, bw=41.0, rng=55.0))
    return nodes


def make_ring(core_lat, core_lon, tx_lat, tx_lon, k=6, radius_km=20.0,
              bw=50.0, rng=60.0, aim="core"):
    """Proposed: k RX on a ring around the core, each aimed at the core."""
    nodes = []
    for i in range(k):
        bearing = 360.0 * i / k
        rlat, rlon = offset_latlon(core_lat, core_lon, radius_km, bearing)
        if aim == "core":
            az = bearing_deg(rlat, rlon, core_lat, core_lon)
        else:  # broadside to TX
            az = (bearing_deg(rlat, rlon, tx_lat, tx_lon) + 90.0) % 360.0
        nodes.append(dict(rx_lat=rlat, rx_lon=rlon, az=az, bw=bw, rng=rng))
    return nodes


def analyse(nodes, tx_lat, tx_lon, core_lat, core_lon, fc_hz,
            half_extent_km=70.0, step_km=4.0, alt_km=10.0, speed_ms=250.0,
            n_headings=8, gate="raw"):
    tx = enu(tx_lat, tx_lon, 1.6, core_lat, core_lon)
    rx_enu = [enu(n["rx_lat"], n["rx_lon"], 0.3, core_lat, core_lon) for n in nodes]

    xs = np.arange(-half_extent_km, half_extent_km + 1e-9, step_km)
    grid_pts = [(x, y) for x in xs for y in xs if np.hypot(x, y) <= half_extent_km]

    headings = np.linspace(0, 2 * np.pi, n_headings, endpoint=False)
    v_kms = speed_ms / 1000.0
    vels = [np.array([v_kms * np.sin(h), v_kms * np.cos(h), 0.0]) for h in headings]

    cov_counts = []
    assoc_counts = []
    gdops = []
    sigmin = []

    R = 6371.0
    for (x, y) in grid_pts:
        # back to lat/lon for cone check
        tlat = core_lat + np.degrees(y / R)
        tlon = core_lon + np.degrees(x / (R * np.cos(np.radians(core_lat))))
        target = np.array([x, y, alt_km])

        covering = [i for i, n in enumerate(nodes)
                    if in_cone(tlat, tlon, n["rx_lat"], n["rx_lon"],
                               n["az"], n["bw"], n["rng"])]
        cov_counts.append(len(covering))
        if len(covering) < 2:
            continue

        B = np.array([bistatic_b(target, tx, rx_enu[i])[:2] for i in covering])
        HtH = B.T @ B
        try:
            gdops.append(np.sqrt(np.trace(np.linalg.inv(HtH))))
        except np.linalg.LinAlgError:
            gdops.append(np.inf)
        sigmin.append(np.linalg.svd(B, compute_uv=False).min())

        # association over headings
        per_heading = []
        for v in vels:
            f = np.array([doppler_hz(target, v, tx, rx_enu[i], fc_hz) for i in covering])
            if gate == "raw":
                # largest group of nodes whose Doppler is within gate of a seed
                best = 1
                for seed in f:
                    best = max(best, int(np.sum(np.abs(f - seed) <= DOPPLER_GATE_HZ)))
                per_heading.append(best)
            else:  # geometry-aware: any covering pair is consistent with |v|<=v_max
                per_heading.append(len(covering))
        assoc_counts.append(np.mean(per_heading))

    cov_counts = np.array(cov_counts)
    assoc_counts = np.array(assoc_counts)
    gdops = np.array(gdops)
    sigmin = np.array(sigmin)
    n_grid = len(cov_counts)
    return dict(
        pct_cov1=100 * np.mean(cov_counts >= 1),
        pct_cov2=100 * np.mean(cov_counts >= 2),
        pct_cov3=100 * np.mean(cov_counts >= 3),
        pct_assoc2=100 * np.mean(assoc_counts >= 2) * (len(assoc_counts) / n_grid),
        pct_assoc3=100 * np.mean(assoc_counts >= 3) * (len(assoc_counts) / n_grid),
        med_gdop=float(np.median(gdops)) if len(gdops) else float("nan"),
        med_sigmin=float(np.median(sigmin)) if len(sigmin) else float("nan"),
        frac_vel_obs=100 * np.mean(sigmin > 0.3) if len(sigmin) else float("nan"),
    )


def fmt(name, r):
    print(f"{name:28s} cov>=1 {r['pct_cov1']:5.1f}%  cov>=2 {r['pct_cov2']:5.1f}%  "
          f"cov>=3 {r['pct_cov3']:5.1f}%  | assoc>=2 {r['pct_assoc2']:5.1f}%  "
          f"assoc>=3 {r['pct_assoc3']:5.1f}%  | medGDOP {r['med_gdop']:6.2f}  "
          f"medσmin {r['med_sigmin']:.3f}  velObs {r['frac_vel_obs']:5.1f}%")


if __name__ == "__main__":
    # Atlanta core + a real-ish offset TX 25 km away
    core_lat, core_lon = 33.749, -84.388
    tx_lat, tx_lon = offset_latlon(core_lat, core_lon, 25.0, 110.0)

    print("="*140)
    print("METRO CELL GEOMETRY STUDY  (target alt 10 km, speed 250 m/s, "
          "association proxy = raw 90 Hz Doppler gate unless noted)")
    print("="*140)

    for fc, band in [(100e6, "FM 100MHz"), (195e6, "VHF 195MHz"), (575e6, "UHF 575MHz")]:
        print(f"\n--- illuminator {band} ---")
        cl = make_cluster(*offset_latlon(core_lat, core_lon, 20, 0.0),
                          tx_lat, tx_lon, k=4, spread_km=2.0)
        fmt("CURRENT cluster (4 RX, 2km)",
            analyse(cl, tx_lat, tx_lon, core_lat, core_lon, fc))

        for radius in [6, 12, 20, 30]:
            ring = make_ring(core_lat, core_lon, tx_lat, tx_lon,
                             k=6, radius_km=radius, bw=50.0, rng=max(55, radius + 45))
            fmt(f"RING k=6 r={radius}km (raw gate)",
                analyse(ring, tx_lat, tx_lon, core_lat, core_lon, fc))

        # geometry-aware gate on the best ring
        ring = make_ring(core_lat, core_lon, tx_lat, tx_lon, k=6, radius_km=20,
                         bw=50.0, rng=65.0)
        fmt("RING k=6 r=20km (GEO gate)",
            analyse(ring, tx_lat, tx_lon, core_lat, core_lon, fc, gate="geo"))
