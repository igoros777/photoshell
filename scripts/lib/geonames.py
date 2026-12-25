#!/usr/bin/env python3
"""Offline places from GeoNames, for the geo steps without Geocod.io.

    geonames.py download DIR          fetch GeoNames' cities1000, admin1 and country
                                      names; build DIR/places.tsv + index.json + info.json
    geonames.py reverse DIR LAT LON   "City, State, Country" of the nearest place within 25 km
    geonames.py forward DIR QUERY     "LAT LON city<TAB>Label" of the most populous match
    geonames.py foreign QUERY [DIR]   exit 0 if QUERY names a country other than the US or Canada

Exit codes: 0 found, 1 nothing found, 2 error (bad input, no data, download failed).

The data (cities with 1,000+ people; CC BY 4.0, geonames.org) is downloaded
only when the user asks (Settings › Places), from
``$PHOTOSHELL_GEONAMES_URL`` (default https://download.geonames.org/export/dump).
places.tsv is sorted by 1-degree cell and index.json says where each cell's
rows are, so a reverse lookup reads only the cells near the point.

Labels: US "Lewes, DE, USA", Canada "Toronto, ON, Canada", elsewhere
"Zürich, Zürich, Switzerland" (place, first-level division, country).
"""

import io
import json
import math
import os
import shutil
import signal
import sys
import tempfile
import time
import unicodedata
import urllib.request
import zipfile

DEFAULT_URL = "https://download.geonames.org/export/dump"
RADIUS_KM = 25.0
EARTH_KM = 6371.0088
FILES = ("cities1000.zip", "admin1CodesASCII.txt", "countryInfo.txt")
# GeoNames numbers Canada's provinces; people write them as Canada Post does
CA_PROVINCES = {"01": "AB", "02": "BC", "03": "MB", "04": "NB", "05": "NL", "07": "NS", "08": "ON", "09": "PE",
                "10": "QC", "11": "SK", "12": "YT", "13": "NT", "14": "NU"}
US_STATES = set("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM "
                "NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY PR GU VI AS MP".split())
HOME = {"us", "usa", "u s", "u s a", "united states", "united states of america", "america",
        "ca", "can", "canada"}
ALIASES = {"uk": "GB", "u k": "GB", "great britain": "GB", "britain": "GB", "england": "GB", "scotland": "GB",
           "wales": "GB", "northern ireland": "GB", "holland": "NL", "the netherlands": "NL", "czechia": "CZ",
           "south korea": "KR", "korea": "KR", "russia": "RU", "vatican": "VA", "ivory coast": "CI"}


class Failure(Exception):
    pass


def norm(text):
    """Case, accents, hyphens and extra spaces don't matter: "Zürich" = "zurich"."""
    text = unicodedata.normalize("NFKD", str(text))
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    text = text.replace("-", " ").replace(".", " ").replace("'", "")
    return " ".join(text.split())


def progress(i, n, name):
    if os.environ.get("PHOTOSHELL_PROGRESS") == "1":
        print("@@progress " + json.dumps({"i": i, "n": n, "file": name}), flush=True)


# ---------------------------------------------------------------------------
# Download and build
# ---------------------------------------------------------------------------

def fetch(url, dest):
    try:
        with urllib.request.urlopen(url, timeout=60) as response, open(dest, "wb") as out:
            shutil.copyfileobj(response, out, 1 << 20)
    except (OSError, ValueError) as exc:
        raise Failure("couldn't download %s: %s" % (url, getattr(exc, "reason", None) or exc))


def _countries(path):
    out = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("#") or not line.strip():
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 5 and len(parts[0]) == 2:
                out[parts[0]] = {"iso3": parts[1], "name": parts[4]}
    return out


def _admin1(path):
    out = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 2:
                out[parts[0]] = parts[1]
    return out


def _cell(lat, lon):
    return "%d,%d" % (math.floor(lat), math.floor(lon))


def build(work):
    """places.tsv (sorted by cell), index.json and info.json in ``work`` from the downloads there."""
    countries = _countries(os.path.join(work, "countryInfo.txt"))
    admin1 = _admin1(os.path.join(work, "admin1CodesASCII.txt"))
    rows = []
    try:
        with zipfile.ZipFile(os.path.join(work, "cities1000.zip")) as z:
            names = [n for n in z.namelist() if n.endswith(".txt")]
            if not names:
                raise Failure("cities1000.zip holds no table")
            with z.open(names[0]) as raw:
                for line in io.TextIOWrapper(raw, encoding="utf-8"):
                    parts = line.rstrip("\n").split("\t")
                    if len(parts) < 15:
                        continue
                    try:
                        lat, lon = float(parts[4]), float(parts[5])
                        population = int(parts[14] or 0)
                    except ValueError:
                        continue
                    cc, code = parts[8], parts[10]
                    shown = CA_PROVINCES.get(code, code) if cc == "CA" else code
                    rows.append((_cell(lat, lon), [parts[1], parts[2], parts[4], parts[5], shown,
                                                   admin1.get("%s.%s" % (cc, code), ""), cc,
                                                   countries.get(cc, {}).get("name", cc), str(population)]))
    except zipfile.BadZipFile as exc:
        raise Failure("cities1000.zip isn't a zip file: %s" % exc)
    if not rows:
        raise Failure("the download held no places")
    rows.sort(key=lambda r: (tuple(int(v) for v in r[0].split(",")), -int(r[1][8])))
    cells = {}
    offset = 0
    with open(os.path.join(work, "places.tsv"), "wb") as out:
        for cell, fields in rows:
            data = ("\t".join(f.replace("\t", " ") for f in fields) + "\n").encode("utf-8")
            start, length = cells.get(cell, (offset, 0))
            cells[cell] = (start, length + len(data))
            out.write(data)
            offset += len(data)
    with open(os.path.join(work, "index.json"), "w", encoding="utf-8") as out:
        json.dump({"cells": cells, "countries": countries}, out, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(work, "info.json"), "w", encoding="utf-8") as out:
        json.dump({"count": len(rows), "date": time.strftime("%Y-%m-%d"),
                   "source": os.environ.get("PHOTOSHELL_GEONAMES_URL") or DEFAULT_URL}, out)
    return len(rows)


class Stopped(Exception):
    pass


def _stop(signum, frame):
    raise Stopped()


def download(folder):
    folder = os.path.abspath(folder)
    parent = os.path.dirname(folder)
    os.makedirs(parent, exist_ok=True)
    base = (os.environ.get("PHOTOSHELL_GEONAMES_URL") or DEFAULT_URL).rstrip("/")
    # what a stopped or killed download left (one download runs at a time)
    stem = os.path.basename(folder)
    for name in os.listdir(parent):
        if name.startswith(".geonames-") or name.startswith(stem + ".old-"):
            shutil.rmtree(os.path.join(parent, name), ignore_errors=True)
    signal.signal(signal.SIGTERM, _stop)           # Cancel: the clean-up below still runs
    work = tempfile.mkdtemp(prefix=".geonames-", dir=parent)
    old = None
    try:
        for i, name in enumerate(FILES, 1):
            progress(i, len(FILES) + 1, name)
            fetch("%s/%s" % (base, name), os.path.join(work, name))
        progress(len(FILES) + 1, len(FILES) + 1, "places.tsv")
        count = build(work)
        for name in FILES:
            os.unlink(os.path.join(work, name))
        # the new folder replaces the old one whole; if that fails, the old one goes back
        if os.path.isdir(folder):
            old = folder + ".old-%d" % os.getpid()
            os.rename(folder, old)
        try:
            os.rename(work, folder)
        except OSError:
            if old:
                os.rename(old, folder)
                old = None
            raise
        work = None
        print("Offline places: %d places from %s" % (count, base))
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)
        if old:
            shutil.rmtree(old, ignore_errors=True)


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------

def _load_index(folder):
    try:
        with open(os.path.join(folder, "index.json"), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        raise Failure("no offline places in %s: download them in Settings > Places" % folder)


def _row(line):
    parts = line.rstrip("\n").split("\t")
    return {"name": parts[0], "ascii": parts[1], "lat": parts[2], "lon": parts[3], "a1": parts[4],
            "a1name": parts[5], "cc": parts[6], "country": parts[7], "pop": int(parts[8] or 0)}


def label(row):
    if row["cc"] == "US":
        parts = [row["name"], row["a1"], "USA"]
    elif row["cc"] == "CA":
        parts = [row["name"], row["a1"], "Canada"]
    else:
        parts = [row["name"], row["a1name"], row["country"]]
    return ", ".join(p for p in parts if p)


def _distance(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_KM * math.asin(min(1.0, math.sqrt(a)))


def _number(text, low, high, what):
    try:
        value = float(text)
    except ValueError:
        raise Failure("%s must be a number, not %r" % (what, text))
    if not (low <= value <= high) or math.isnan(value):
        raise Failure("%s must be between %g and %g" % (what, low, high))
    return value


def reverse(folder, lat_text, lon_text):
    lat = _number(lat_text, -90, 90, "latitude")
    lon = _number(lon_text, -180, 180, "longitude")
    index = _load_index(folder)["cells"]
    dlat = RADIUS_KM / 111.0 + 0.01
    lat_cells = range(max(-90, math.floor(lat - dlat)), min(89, math.floor(lat + dlat)) + 1)
    edge = min(90.0, abs(lat) + dlat)
    if edge >= 89.0:
        lon_cells = range(-180, 180)              # near a pole every meridian is close
    else:
        dlon = RADIUS_KM / (111.32 * math.cos(math.radians(edge))) + 0.01
        span = range(math.floor(lon - dlon), math.floor(lon + dlon) + 1)
        lon_cells = sorted({((c + 180) % 360) - 180 for c in span})
    best, best_km = None, RADIUS_KM
    with open(os.path.join(folder, "places.tsv"), "rb") as fh:
        for la in lat_cells:
            for lo in lon_cells:
                where = index.get("%d,%d" % (la, lo))
                if not where:
                    continue
                fh.seek(where[0])
                for line in fh.read(where[1]).decode("utf-8").splitlines():
                    row = _row(line)
                    km = _distance(lat, lon, float(row["lat"]), float(row["lon"]))
                    if km <= best_km:
                        best, best_km = row, km
    if best is None:
        return 1
    print(label(best))
    return 0


def _matches_part(row, part, countries):
    """Whether a query's later part (a state, province or country) fits the place."""
    if part == norm(row["a1"]) or part == norm(row["a1name"]):
        return True
    info = countries.get(row["cc"], {})
    if part in (norm(row["cc"]), norm(info.get("iso3", "")), norm(row["country"])):
        return True
    if row["cc"] == "US" and part in ("us", "usa", "u s", "u s a", "united states", "united states of america",
                                      "america"):
        return True
    return ALIASES.get(part) == row["cc"]


def forward(folder, query):
    parts = [norm(p) for p in query.split(",")]
    parts = [p for p in parts if p]
    if not parts:
        raise Failure("say which place to find")
    countries = _load_index(folder)["countries"]
    name, narrow = parts[0], parts[1:]
    found = []
    with open(os.path.join(folder, "places.tsv"), encoding="utf-8") as fh:
        for line in fh:
            row = _row(line)
            if norm(row["ascii"]) != name and norm(row["name"]) != name:
                continue
            if all(_matches_part(row, p, countries) for p in narrow):
                found.append(row)
    if not found:
        return 1
    found.sort(key=lambda r: -r["pop"])
    best = found[0]
    print("%s %s city\t%s" % (best["lat"], best["lon"], label(best)))
    if len(found) > 1:
        print("%s, of %d places named %s" % (label(best), len(found), query.split(",")[0].strip()), file=sys.stderr)
    return 0


def _where_named(folder, name, code):
    """Whether a place called ``name`` is in the country ``code``, and whether one is in the
    US state or Canadian province of that code: (abroad, at home)."""
    abroad = home = False
    with open(os.path.join(folder, "places.tsv"), encoding="utf-8") as fh:
        for line in fh:
            row = _row(line)
            if norm(row["ascii"]) != name and norm(row["name"]) != name:
                continue
            if row["cc"] == code:
                abroad = True
            elif (row["cc"] == "US" and row["a1"] == code) or (row["cc"] == "CA" and
                                                               CA_PROVINCES.get(row["a1"]) == code):
                home = True
    return abroad, home


def foreign(query, folder=None):
    """0 when QUERY's last part names a country other than the US or Canada, else 1.

    A two-letter code that is also a US state or Canadian province (NL, PE, DE, IN…) names
    the country only when the offline places have the place there and not in the state
    or province ("Amsterdam, NL"; "St. John's, NL" stays at home)."""
    parts = [p.strip() for p in query.split(",") if p.strip()]
    if len(parts) < 2:
        return 1
    last = parts[-1]
    folder = folder or os.path.join(os.environ.get("PHOTOSHELL_DATA_DIR")
                                    or os.path.join(os.path.expanduser("~"), ".local", "share", "photoshell"),
                                    "geonames")
    if len(last) == 2 and (last.upper() in US_STATES or last.upper() in CA_PROVINCES.values()):
        code = last.upper()
        try:
            countries = _load_index(folder)["countries"]
            if code not in countries:
                return 1
            abroad, home = _where_named(folder, norm(parts[0]), code)
        except (Failure, OSError):
            return 1
        return 0 if abroad and not home else 1
    key = norm(last)
    if key in HOME:
        return 1
    if key in ALIASES:
        return 0
    try:
        countries = _load_index(folder)["countries"]
    except Failure:
        return 1
    for code, info in countries.items():
        if code in ("US", "CA"):
            continue
        if key in (norm(code), norm(info.get("iso3", "")), norm(info.get("name", ""))):
            return 0
    return 1


def main(argv):
    try:
        if len(argv) == 2 and argv[0] == "download":
            download(argv[1])
            return 0
        if len(argv) == 4 and argv[0] == "reverse":
            return reverse(argv[1], argv[2], argv[3])
        if len(argv) == 3 and argv[0] == "forward":
            return forward(argv[1], argv[2])
        if len(argv) in (2, 3) and argv[0] == "foreign":
            return foreign(argv[1], argv[2] if len(argv) == 3 else None)
        print(__doc__.strip().split("\n\n")[0], file=sys.stderr)
        return 2
    except Failure as exc:
        print("Error: %s" % exc, file=sys.stderr)
        return 2
    except Stopped:
        print("Stopped: the offline places weren't changed", file=sys.stderr)
        return 143


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
