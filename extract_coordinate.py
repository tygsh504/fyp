import csv

input_file = "gnettrack_log.txt"
output_file = "coordinates.csv"

with (
    open(input_file, "r", encoding="utf-8", errors="replace") as infile,
    open(output_file, "w", newline="", encoding="utf-8") as outfile,
):
    reader = csv.DictReader(infile, delimiter="\t")
    writer = csv.writer(outfile)
    writer.writerow(["lat", "lon"])

    count = 0
    for row in reader:
        lat = (row.get("Latitude") or "").strip()
        lon = (row.get("Longitude") or "").strip()
        # Skip empty values or G-NetTrack's "0.0" no-GPS-fix placeholders
        if lat and lon and lat != "0.0" and lon != "0.0":
            writer.writerow([lat, lon])
            count += 1

print(f"Extracted {count} coordinates to {output_file}")