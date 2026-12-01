import csv
import os
import subprocess
import sys
import urllib.request

SUMO_HOME = os.environ.get("SUMO_HOME")
if not SUMO_HOME:
    sys.exit("Error: SUMO_HOME environment variable is not set.")

INPUT_CSV = sys.argv[1] if len(sys.argv) > 1 else "coordinates.csv"
if not os.path.exists(INPUT_CSV):
    sys.exit(f"Error: Input file '{INPUT_CSV}' not found.")

TOOLS = os.path.join(SUMO_HOME, "tools")
TYPEMAP_NET = os.path.join(SUMO_HOME, "data", "typemap", "osmNetconvert.typ.xml")
TYPEMAP_POLY = os.path.join(SUMO_HOME, "data", "typemap", "osmPolyconvert.typ.xml")

# 1. Read collected GPS coordinates (lat, lon) from coordinates.csv
coords = []
with open(INPUT_CSV, "r", encoding="utf-8") as f:
    reader = csv.DictReader(f)
    for row in reader:
        lat = float(row.get("lat") or row["latitude"])
        lon = float(row.get("lon") or row["longitude"])
        coords.append((lat, lon))

if len(coords) < 2:
    sys.exit("Error: coordinates.csv must contain at least 2 coordinate rows.")

lats = [c[0] for c in coords]
lons = [c[1] for c in coords]

# 2. Compute bounding box (west, south, east, north) with ~400m padding
pad = 0.004
west, south = min(lons) - pad, min(lats) - pad
east, north = max(lons) + pad, max(lats) + pad
bbox = f"{west:.6f},{south:.6f},{east:.6f},{north:.6f}"
print(f"Target bounding box: {bbox}")

# 3. Download OSM map data (uses already-cached um_t815_bbox.osm.xml if present)
osm_gz = "um_t815_bbox.osm.xml.gz"
osm_xml = "um_t815_bbox.osm.xml"

def download_osm_with_headers(bbox_str, out_path):
    s, w, n, e = south, west, north, east
    overpass_query = f"[out:xml][timeout:60];(node({s},{w},{n},{e});<;>;);out meta;"
    endpoints = [
        ("Overpass Kumi Mirror", "https://overpass.kumi.systems/api/interpreter", overpass_query.encode("utf-8")),
        ("Overpass Main", "https://overpass-api.de/api/interpreter", overpass_query.encode("utf-8")),
        ("OSM Export API", f"https://api.openstreetmap.org/api/0.6/map?bbox={bbox_str}", None),
    ]
    headers = {"User-Agent": "UM-V2X-FYP-Simulation/1.0 (Academic Research)"}

    for name, url, payload in endpoints:
        try:
            print(f"Trying {name}...")
            req = urllib.request.Request(url, data=payload, headers=headers)
            with urllib.request.urlopen(req, timeout=60) as resp, open(out_path, "wb") as out_f:
                out_f.write(resp.read())
            if os.path.getsize(out_path) > 1000:
                print(f"Downloaded {out_path} successfully from {name}.")
                return
        except Exception as err:
            print(f"  {name} failed: {err}")
    sys.exit("Error: All OSM mirrors failed.")

if not (os.path.exists(osm_gz) or os.path.exists(osm_xml)):
    download_osm_with_headers(bbox, osm_xml)
else:
    print("Using cached OSM file...")

osm_file = osm_gz if os.path.exists(osm_gz) else osm_xml

# 4. Build SUMO road network (allow buses on service/campus roads)
print("Building SUMO road network...")
subprocess.run([
    "netconvert",
    "--osm-files", osm_file,
    "--type-files", TYPEMAP_NET,
    "--lefthand",
    "--geometry.remove", "--junctions.join", "--tls.guess-signals", "--tls.join",
    "--remove-edges.by-vclass", "rail,rail_fast,bicycle,pedestrian",
    "--output.street-names",
    "-o", "um_t815.net.xml"
], check=True)

# 5. Extract building polygons (required by Veins for NLOS signal blockage)
print("Extracting building polygons...")
subprocess.run([
    "polyconvert",
    "--net-file", "um_t815.net.xml",
    "--osm-files", osm_file,
    "--type-file", TYPEMAP_POLY,
    "-o", "um_t815.poly.xml"
], check=True)

# 6. Write trace file for heading-aware map matching (lon,lat order)
trace_line = "t815_bus:" + " ".join(f"{lon},{lat}" for lat, lon in coords)
with open("t815_trace.txt", "w", encoding="utf-8") as f:
    f.write(trace_line + "\n")

# 7. Map-match GPS trace using travel direction & generous detour tolerance
print("Map-matching T815 GPS coordinates...")
subprocess.run([
    sys.executable, os.path.join(TOOLS, "route", "tracemapper.py"),
    "-n", "um_t815.net.xml",
    "-t", "t815_trace.txt",
    "-o", "t815_raw.rou.xml",
    "--geo",
    "--direction",
    "--air-dist-factor", "5.0",
    "--fill-gaps", "500"
], check=True)

# Repair route and attach red bus vType (guiShape="bus" renders as a bus without strict OSM bus-lane blocks)
subprocess.run([
    "duarouter",
    "-n", "um_t815.net.xml",
    "--route-files", "t815_raw.rou.xml",
    "-o", "t815_repaired.rou.xml",
    "--repair",
    "--ignore-errors"
], check=True)

with open("t815_repaired.rou.xml", "r", encoding="utf-8") as f:
    rou_xml = f.read()

vtype_def = '<vType id="rapidkl_bus" guiShape="bus" length="12.0" maxSpeed="16.67" color="1,0,0"/>\n    <vehicle id="t815_bus" type="rapidkl_bus"'
rou_xml = rou_xml.replace("<routes", "<routes").replace('<vehicle id="t815_bus"', vtype_def)

with open("t815_bus.rou.xml", "w", encoding="utf-8") as f:
    f.write(rou_xml)

# 8. Generate background cars for realistic wireless channel load
print("Generating background traffic...")
subprocess.run([
    sys.executable, os.path.join(TOOLS, "randomTrips.py"),
    "-n", "um_t815.net.xml",
    "-e", "600", "-p", "3.0",
    "-r", "background.rou.xml",
    "--validate"
], check=True)

# 9. Write master SUMO configuration file
with open("um_t815.sumocfg", "w", encoding="utf-8") as f:
    f.write("""<configuration>
    <input>
        <net-file value="um_t815.net.xml"/>
        <route-files value="t815_bus.rou.xml,background.rou.xml"/>
        <additional-files value="um_t815.poly.xml"/>
    </input>
    <time>
        <begin value="0"/>
        <end value="600"/>
        <step-length value="0.1"/>
    </time>
</configuration>
""")

print("Done! Run: sumo-gui -c um_t815.sumocfg")