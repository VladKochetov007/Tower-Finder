"""Reproduce Bug A (bow-tie polygon at north-straddling beam) and Bug B
(unbounded polygon from a far detection) in empirical_coverage.to_polygon."""

import sys, math
sys.path.insert(0, "libs/retina-analytics/src")
from shapely.geometry import Polygon
from retina_analytics.empirical_coverage import EmpiricalCoverageState, _bearing_and_range

RX_LAT, RX_LON = 37.3, -121.9  # ~San Jose


def fill_beam(ec, az, width, rng=30.0, n_per_bin=3):
    """Add points spread across the in-beam sector at ~rng km."""
    half = width / 2.0
    for off in range(int(-half), int(half) + 1, 2):
        bearing = (az + off) % 360.0
        for _ in range(n_per_bin):
            br = math.radians(bearing)
            lat = RX_LAT + (rng * math.cos(br)) / 111.32
            lon = RX_LON + (rng * math.sin(br)) / (111.32 * math.cos(math.radians(RX_LAT)))
            ec.add_point(lat, lon)


def ring_is_simple(poly):
    # drop the apex (first/last RX vertex appears twice); test the lat/lon ring
    pts = [(p[1], p[0]) for p in poly]  # (x=lon, y=lat)
    return Polygon(pts).is_valid


print("=== BUG A: polygon validity vs beam azimuth ===")
for az in (90.0, 180.0, 12.9, 0.0, 350.0):
    ec = EmpiricalCoverageState(RX_LAT, RX_LON)
    fill_beam(ec, az, 43.9)
    poly = ec.to_polygon(beam_azimuth_deg=az, beam_width_deg=43.9)
    ok = ring_is_simple(poly) if poly else None
    print(f"  az={az:6.1f}  vertices={len(poly) if poly else 0:3d}  simple={ok}")

print("\n=== BUG B: far detection in a SPARSE bin inflates polygon ===")

def add_at(ec, bearing, rng):
    br = math.radians(bearing)
    ec.add_point(RX_LAT + (rng * math.cos(br)) / 111.32,
                 RX_LON + (rng * math.sin(br)) / (111.32 * math.cos(math.radians(RX_LAT))))

# dense, sane bin at 80° + one sparse in-beam bin at 95° holding a mis-attributed
# 3000 km detection (P85 of a 1-sample bin == that sample)
ec = EmpiricalCoverageState(RX_LAT, RX_LON)
for _ in range(25):
    add_at(ec, 80.0, 30.0)
add_at(ec, 95.0, 3000.0)
poly = ec.to_polygon(beam_azimuth_deg=90.0, beam_width_deg=43.9)
maxr = max(_bearing_and_range(RX_LAT, RX_LON, p[0], p[1])[1] for p in poly)
print(f"  max vertex range with 1 far detection in a sparse bin: {maxr:8.1f} km")
print(f"  node max_range_km is ~36-60 -> vertex is {maxr/50:.0f}x beyond physical range")
