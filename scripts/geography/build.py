"""Convert a saved GeoNames dump to the offline index shared by Python and JS."""

import argparse
import hashlib
import json
import unicodedata
from datetime import date
from pathlib import Path
from zipfile import ZipFile

OUTPUT = (
    Path(__file__).resolve().parents[2]
    / "src/constellation_insights/assets/places.json"
)
INPUTS = ("cities15000.zip", "countryInfo.txt", "admin1CodesASCII.txt")


def names(path: Path, column: int) -> dict[str, str]:
    result = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            fields = line.split("\t")
            result[fields[0]] = fields[column]
    return result


def build(directory: Path) -> str:
    countries = names(directory / "countryInfo.txt", 4)
    regions = names(directory / "admin1CodesASCII.txt", 1)
    used = set()
    seen = set()
    cities = []
    with ZipFile(directory / "cities15000.zip") as archive:
        info = archive.getinfo("cities15000.txt")
        stamp = date(*info.date_time[:3]).isoformat()
        with archive.open(info) as source:
            for raw in source:
                fields = raw.decode("utf-8").split("\t")
                identifier = int(fields[0])
                city, alias = fields[1:3]
                if "DUPLICATE OF " in city:
                    continue
                lat, lon = map(float, fields[4:6])
                country = fields[8]
                region = f"{country}.{fields[10]}"
                population = int(fields[14])
                if (
                    identifier in seen
                    or not city
                    or country not in countries
                    or not -90 <= lat <= 90
                    or not -180 <= lon <= 180
                    or population < 0
                ):
                    raise ValueError(f"Invalid GeoNames row {identifier}")
                seen.add(identifier)
                used.add(region)
                capital = int(fields[7] == "PPLC")
                record = [identifier, city, lat, lon, population, region, capital]
                # The search code already handles accents. Retain other spellings.
                plain = unicodedata.normalize("NFKD", city).encode("ascii", "ignore")
                if alias and alias != plain.decode("ascii"):
                    record.append(alias)
                cities.append(record)

    if not cities:
        raise ValueError("Empty cities file")
    cities.sort(key=lambda row: (-row[4], row[0]))
    metadata = {
        "credit": "GeoNames (CC BY 4.0)",
        "source": "https://www.geonames.org/",
        "license": "https://creativecommons.org/licenses/by/4.0/",
        "date": stamp,
        "sha256": {
            name: hashlib.sha256((directory / name).read_bytes()).hexdigest()
            for name in INPUTS
        },
        "countries": countries,
        "regions": {key: regions.get(key, "") for key in sorted(used)},
    }
    # Keep one city per line so updates can be reviewed in a diff.
    header = json.dumps(metadata, ensure_ascii=False, indent=1)
    rows = ",\n".join(
        json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in cities
    )
    return header.removesuffix("\n}") + ',\n "cities": [\n' + rows + "\n ]\n}\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "directory", type=Path, help="Directory of the three GeoNames files"
    )
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    args.output.write_text(build(args.directory), encoding="utf-8")
