"""Render coverage-count + GDOP heatmaps: current cluster vs proposed ring.

Run:  uv run --with numpy --with matplotlib python docs/coverage-analysis/coverage_maps.py
"""

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from geometry_sandbox import (
    enu, bistatic_b, in_cone, make_cluster, make_ring, offset_latlon, C_KM_S,
)

CORE_LAT, CORE_LON = 33.749, -84.388
TX_LAT, TX_LON = offset_latlon(CORE_LAT, CORE_LON, 25.0, 110.0)
FC = 195e6
HALF, STEP, ALT = 70.0, 1.5, 10.0


def maps(nodes):
    tx = enu(TX_LAT, TX_LON, 1.6, CORE_LAT, CORE_LON)
    rx = [enu(n["rx_lat"], n["rx_lon"], 0.3, CORE_LAT, CORE_LON) for n in nodes]
    xs = np.arange(-HALF, HALF + 1e-9, STEP)
    cov = np.full((len(xs), len(xs)), np.nan)
    gdop = np.full((len(xs), len(xs)), np.nan)
    R = 6371.0
    for ix, x in enumerate(xs):
        for iy, y in enumerate(xs):
            if np.hypot(x, y) > HALF:
                continue
            tlat = CORE_LAT + np.degrees(y / R)
            tlon = CORE_LON + np.degrees(x / (R * np.cos(np.radians(CORE_LAT))))
            covering = [i for i, n in enumerate(nodes)
                        if in_cone(tlat, tlon, n["rx_lat"], n["rx_lon"],
                                   n["az"], n["bw"], n["rng"])]
            cov[iy, ix] = len(covering)
            if len(covering) >= 2:
                B = np.array([bistatic_b(np.array([x, y, ALT]), tx, rx[i])[:2]
                              for i in covering])
                try:
                    g = np.sqrt(np.trace(np.linalg.inv(B.T @ B)))
                    gdop[iy, ix] = min(g, 30)
                except np.linalg.LinAlgError:
                    gdop[iy, ix] = 30
    return xs, cov, gdop


def rx_xy(nodes):
    R = 6371.0
    xs = [np.radians(n["rx_lon"] - CORE_LON) * R * np.cos(np.radians(CORE_LAT)) for n in nodes]
    ys = [np.radians(n["rx_lat"] - CORE_LAT) * R for n in nodes]
    return xs, ys


cluster = make_cluster(*offset_latlon(CORE_LAT, CORE_LON, 20, 0.0),
                       TX_LAT, TX_LON, k=4, spread_km=2.0)
ring = make_ring(CORE_LAT, CORE_LON, TX_LAT, TX_LON, k=6, radius_km=18,
                 bw=50.0, rng=62.0)

fig, axes = plt.subplots(2, 2, figsize=(13, 12))
txx = np.radians(TX_LON - CORE_LON) * 6371 * np.cos(np.radians(CORE_LAT))
txy = np.radians(TX_LAT - CORE_LAT) * 6371

for col, (name, nodes) in enumerate([("CURRENT cluster (4 RX, 2 km)", cluster),
                                     ("PROPOSED ring (6 RX, r=18 km, aimed at core)", ring)]):
    xs, cov, gdop = maps(nodes)
    ext = [-HALF, HALF, -HALF, HALF]
    rxx, rxy = rx_xy(nodes)

    ax = axes[0, col]
    im = ax.imshow(cov, origin="lower", extent=ext, cmap="viridis", vmin=0, vmax=6)
    ax.set_title(f"{name}\nnodes covering each point")
    plt.colorbar(im, ax=ax, fraction=0.046, label="# nodes")

    ax2 = axes[1, col]
    im2 = ax2.imshow(gdop, origin="lower", extent=ext, cmap="RdYlGn_r", vmin=1, vmax=15)
    ax2.set_title("position GDOP where >=2 nodes (green=good)")
    plt.colorbar(im2, ax=ax2, fraction=0.046, label="GDOP")

    for ax_ in (ax, ax2):
        ax_.scatter(rxx, rxy, c="white", edgecolors="black", s=90, marker="^",
                    label="RX", zorder=5)
        ax_.scatter([txx], [txy], c="red", edgecolors="black", s=160, marker="*",
                    label="TX", zorder=5)
        ax_.scatter([0], [0], c="cyan", edgecolors="black", s=80, marker="o",
                    label="metro core", zorder=5)
        ax_.set_xlabel("east (km)"); ax_.set_ylabel("north (km)")
        ax_.legend(loc="upper right", fontsize=8)

plt.tight_layout()
out = "coverage_maps.png"
plt.savefig(out, dpi=90, bbox_inches="tight")
print("wrote", out)
