"""End-to-end coverage validation against the real simulation world.

Builds the shipped ring fleet, runs the world, and measures the fraction of
aircraft-frames seen by >=1 / >=2 / >=3 nodes — the "every plane is a detected
dot" metric. Compares hub-radial ON vs OFF (cells empty = legacy spawn).

Run: PYTHONPATH=libs/retina-simulation python docs/coverage-analysis/validate_sim_coverage.py
"""

import sys
sys.path.insert(0, "libs/retina-simulation")

from retina_simulation.generator import generate_fleet
from retina_simulation.world import SimulationWorld, NodeConfig
from retina_simulation.orchestrator import _build_metro_cells


def build_world(nodes, hub_radial):
    lats = [c["rx_lat"] for c in nodes]
    lons = [c["rx_lon"] for c in nodes]
    w = SimulationWorld(sum(lats) / len(lats), sum(lons) / len(lons))
    w.min_aircraft = 60
    w.max_aircraft = 90
    for cfg in nodes:
        w.add_node(NodeConfig(
            node_id=cfg["node_id"], rx_lat=cfg["rx_lat"], rx_lon=cfg["rx_lon"],
            rx_alt_ft=cfg["rx_alt_ft"], tx_lat=cfg["tx_lat"], tx_lon=cfg["tx_lon"],
            tx_alt_ft=cfg["tx_alt_ft"], fc_hz=cfg["fc_hz"],
            beam_width_deg=cfg.get("beam_width_deg", 40),
            max_range_km=cfg.get("max_range_km", 50),
            beam_azimuth_deg=cfg.get("beam_azimuth_deg"),
        ))
    if hub_radial:
        w.metro_cells = _build_metro_cells(nodes)
        w.frac_metro_traffic = 0.6
    return w


def measure(w, steps=400, dt=1.0, warmup=60):
    cov = {1: 0, 2: 0, 3: 0}
    frames = 0
    for s in range(steps):
        w.step(dt, mode="adsb")
        if s < warmup:
            continue
        for ac in w.aircraft:
            n = sum(1 for node in w.nodes.values()
                    if w._aircraft_in_detection_cone(ac, node))
            frames += 1
            for thr in (1, 2, 3):
                if n >= thr:
                    cov[thr] += 1
    return {thr: 100 * cov[thr] / max(frames, 1) for thr in cov}, frames


if __name__ == "__main__":
    nodes = generate_fleet(n_nodes=120, regions=["us"], seed=7,
                           use_tower_api=False, n_cluster=30, n_clusters=5)
    ring = sum(1 for n in nodes if n["node_id"].startswith("synth-RING"))
    print(f"fleet: {len(nodes)} nodes ({ring} ring), measuring aircraft-frame coverage\n")

    for label, hub in [("hub-radial ON  (rings + radial traffic)", True),
                       ("hub-radial OFF (rings, legacy spawn)", False)]:
        # fresh seed per world so traffic is comparable
        import random
        random.seed(123)
        w = build_world(nodes, hub)
        c, fr = measure(w)
        print(f"{label}")
        print(f"    >=1 node {c[1]:5.1f}%   >=2 nodes {c[2]:5.1f}%   "
              f">=3 nodes {c[3]:5.1f}%   ({fr} aircraft-frames)\n")
