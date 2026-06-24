"""Composed end-to-end multinode KPI — the honest number.

Pushes simulation frames through the REAL retina-analytics associator (90 Hz
gate + overlap grid) and the REAL retina-geolocator multinode solver, then
matches each solve against ground truth. Reports:

  - multinode fix-rate : of aircraft that were ever in >=2 node beams, the
                         fraction that got >=1 real multinode fix (<=match_km)
  - ghost-rate         : solves whose position matches NO real aircraft
  - rail-rate          : solves where velocity was unobservable (guard fired)
  - candidate-rate     : solver candidates per sim-second (queue/drop risk, N6)

Run: PYTHONPATH=libs/retina-simulation:libs/retina-analytics/src:libs/retina-geolocator \
     python docs/coverage-analysis/kpi_composed.py
"""

import sys
sys.path[:0] = ["libs/retina-simulation", "libs/retina-analytics/src", "libs/retina-geolocator"]

import math
from retina_simulation.generator import generate_fleet, coverage_cells
from retina_simulation.world import SimulationWorld, NodeConfig
from retina_simulation.orchestrator import _cells_to_metrocells
from retina_analytics.association import InterNodeAssociator
from retina_geolocator.multinode_solver import solve_multinode

MATCH_KM = 8.0
DT = 1.0
STEPS = 300
WARMUP = 40


def haversine_km(a, b, c, d):
    R = 6371.0
    dlat, dlon = math.radians(c - a), math.radians(d - b)
    h = math.sin(dlat / 2) ** 2 + math.cos(math.radians(a)) * math.cos(math.radians(c)) * math.sin(dlon / 2) ** 2
    return R * 2 * math.asin(math.sqrt(h))


def main():
    nodes = generate_fleet(120, ["us"], seed=11, use_tower_api=False, n_cluster=30, n_clusters=5)
    cells = coverage_cells(30, 5)

    world = SimulationWorld()
    world.min_aircraft, world.max_aircraft = 70, 90
    node_configs = {}
    for c in nodes:
        world.add_node(NodeConfig(
            node_id=c["node_id"], rx_lat=c["rx_lat"], rx_lon=c["rx_lon"], rx_alt_ft=c["rx_alt_ft"],
            tx_lat=c["tx_lat"], tx_lon=c["tx_lon"], tx_alt_ft=c["tx_alt_ft"], fc_hz=c["fc_hz"],
            beam_width_deg=c.get("beam_width_deg", 40), max_range_km=c.get("max_range_km", 50),
            beam_azimuth_deg=c.get("beam_azimuth_deg")))
        node_configs[c["node_id"]] = c
    world.metro_cells = _cells_to_metrocells(cells)
    world.frac_metro_traffic = 0.6

    assoc = InterNodeAssociator()
    assoc._ASSOC_MIN_INTERVAL_S = 0.0  # offline: associate every frame, no wall-clock gate
    for c in nodes:
        assoc.register_node(c["node_id"], c)

    multinode_eligible = set()   # aircraft ever in >=2 node beams
    fixed_aircraft = set()
    total_solves = ghosts = rails = 0
    n_steps_measured = 0

    for s in range(STEPS):
        world.step(DT, mode="adsb")
        ts = int(world._time * 1000)
        if s < WARMUP:
            continue
        n_steps_measured += 1

        # multinode-eligible bookkeeping (ground truth)
        for ac in world.aircraft:
            n = sum(1 for nd in world.nodes.values() if world._aircraft_in_detection_cone(ac, nd))
            if n >= 2:
                multinode_eligible.add(ac.object_id)

        for node_id in world.nodes:
            frame = world.generate_detections_for_node(node_id, ts)
            cands = assoc.submit_frame(node_id, frame, ts)
            if not cands:
                continue
            for s_in in assoc.format_candidates_for_solver(cands):
                if s_in.get("n_nodes", 0) < 2:
                    continue
                r = solve_multinode(s_in, node_configs)
                if not r:
                    continue
                total_solves += 1
                if not r.get("velocity_observable", True):
                    rails += 1
                # match to nearest real aircraft
                best = min((haversine_km(r["lat"], r["lon"], ac.lat, ac.lon), ac.object_id)
                           for ac in world.aircraft) if world.aircraft else (1e9, None)
                if best[0] <= MATCH_KM:
                    fixed_aircraft.add(best[1])
                else:
                    ghosts += 1

    elig = len(multinode_eligible)
    fix_rate = 100 * len(fixed_aircraft & multinode_eligible) / max(elig, 1)
    ghost_rate = 100 * ghosts / max(total_solves, 1)
    rail_rate = 100 * rails / max(total_solves, 1)
    cand_per_s = total_solves / max(n_steps_measured * DT, 1)

    print(f"fleet 120 nodes (30 ring / 5 metros), {n_steps_measured} measured steps\n")
    print(f"  multinode-eligible aircraft (>=2 beams ever) : {elig}")
    print(f"  got a real multinode FIX (<= {MATCH_KM:.0f} km)      : {len(fixed_aircraft & multinode_eligible)}  "
          f"=> fix-rate {fix_rate:.1f}%")
    print(f"  total multinode solves                       : {total_solves}")
    print(f"  ghost solves (match nothing)                 : {ghosts}  => ghost-rate {ghost_rate:.1f}%")
    print(f"  railed velocity (guard fired)                : {rails}  => rail-rate {rail_rate:.1f}%")
    print(f"  solver candidates / sim-second               : {cand_per_s:.1f}  (queue maxsize 200, 2 workers)")


if __name__ == "__main__":
    main()
