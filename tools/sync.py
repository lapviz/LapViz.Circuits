#!/usr/bin/env python3
"""Updates data/circuits.json and data/manifest.json from the public API of lapviz.com.

    python3 tools/sync.py [--report report.md] [--dry-run]

lapviz.com is the source of truth: this script only publishes what it holds. Python 3.8+, standard library only,
no credential (the API endpoints it reads are public).

Exit codes: 0 = done (changed or not, see the last line and GITHUB_OUTPUT "changed"), 1 = nothing written
because lapviz.com could not be read or the result did not pass tools/validate.py. The files are only replaced
after validation, through a temporary file and an atomic rename: a failed run leaves the last valid dataset.

Rules (unchanged from the sync that ran in LapViz.Telemetry until 2026-12):
- every circuit of lapviz.com with usable coordinates, with its id, name, location, country and timing lines;
- the timing lines of lapviz.com, unless they are inconsistent (a line longer than 150 m or outside the box):
  then the lines already published are kept, and the circuit is reported; a new circuit with such lines or an
  empty box is not added;
- the corners of lapviz.com, in the order driven; a circuit with a corner that does not pass the checks (outside the box,
  number used twice) keeps the corners already published, and is reported: corners never block a publication;
- "useDirection" stays true: lapviz.com stores false everywhere, and the published lines were always drawn
  toward the apex;
- circuits already published keep their order, new ones are added at the end (detection takes the first box
  that matches, so the order is part of the data);
- circuits deleted on lapviz.com (duplicates, mistakes) are removed, once lapviz.com answers for each of them that it
  does not know its code (404): one that is only missing from the lists, or that could not be checked, is kept and
  reported. More than MAX_REMOVALS at once looks like a fault of lapviz.com: nothing is published, until a maintainer
  has checked the list and runs the sync again with a higher --max-removals;
- provisional circuits are left out: lapviz.com found them in GPS files and nobody checked them yet.
"""

import argparse
import datetime
import hashlib
import json
import os
import string
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate import CIRCUITS, MANIFEST, canonical, corner_errors, distance, validate  # noqa: E402

API = "https://lapviz.com/api/circuit"
LOOKUP = "https://lapviz.com/api/analysis/circuits"  # One circuit by code, hidden and test ones included; 404 when unknown
REPO = "lapviz/LapViz.Circuits"
SCHEMA_VERSION = "1.1.0"  # Change only with schema/circuits.schema.json (see docs/INTEGRATION.md, Versions)
MAX_LINE_METERS = 150
MAX_REMOVALS = 5  # In one run
BOX_MARGIN = 0.002
PAGE_SIZE = 100  # The search endpoint returns at most 100 circuits per page
USER_AGENT = f"LapViz.Circuits-sync (+https://github.com/{REPO})"


def get(url, attempts=3):
    """GET a JSON document, retrying transient failures."""
    for attempt in range(1, attempts + 1):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.load(response)
        except Exception as e:  # noqa: BLE001 - network, HTTP and JSON errors alike
            if attempt == attempts or (isinstance(e, urllib.error.HTTPError) and e.code == 404):  # A 404 is an answer
                raise
            print(f"  retry {attempt} after {e}: {url}")
            time.sleep(5 * attempt)


def point(p):
    return [p["latitude"], p["longitude"]]


def search_all():
    """Every circuit listed by the search, page by page (the API caps a page at 100)."""
    circuits = {}
    for text in string.ascii_lowercase + string.digits:
        page = 1
        while True:
            result = get(f"{API}/search?text={text}&p={page}&s={PAGE_SIZE}")
            for circuit in result["circuits"]:
                circuits[circuit["id"]] = circuit
            if page * PAGE_SIZE >= result.get("totalRecords", 0) or not result["circuits"]:
                break
            page += 1
    return circuits


def fetch():
    """Configurations of all the circuits: listed by the search, read by region (the API limits the radius)."""
    circuits = search_all()
    print(f"{len(circuits)} circuits listed by the search")

    provisional = {c["id"] for c in circuits.values() if c.get("provisional")}
    configurations, covered, failed = {}, set(), []
    for circuit in circuits.values():
        if circuit["id"] in covered:
            continue
        center = (circuit["latitude"], circuit["longitude"])
        query = f"{API}/configurations?lastUpdateDateTime=2000-01-01T00:00:00Z&lat={center[0]}&lon={center[1]}"
        try:
            radius = 200
            found = get(f"{query}&radius={radius}")
        except Exception:  # noqa: BLE001 - a broken circuit in the region fails the whole request: this one alone
            try:
                radius = 1
                found = get(f"{query}&radius={radius}", attempts=1)
            except Exception:  # noqa: BLE001
                found = []
                failed.append(circuit["id"])
        for configuration in found:
            if configuration["id"] not in provisional:
                configurations[configuration["id"]] = configuration
        covered.add(circuit["id"])
        if radius == 200:
            covered.update(x["id"] for x in circuits.values() if distance(center, (x["latitude"], x["longitude"])) < 190_000)

    return list(configurations.values()), failed


def exists(code):
    """Whether lapviz.com knows this circuit: False only on its 404, any other failure is raised."""
    try:
        get(f"{LOOKUP}/{code}")
        return True
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise


def find_deleted(current, configurations):
    """Codes (lower case) of the published circuits that were deleted on lapviz.com."""
    listed = {c["code"].lower() for c in configurations}
    missing = [c["code"].lower() for c in current if c["code"].lower() not in listed]
    if not missing:
        return set()
    try:
        if not exists(configurations[0]["code"]):  # The lookup itself moved or broke: its 404 proves nothing
            print("The lookup by code does not find a listed circuit: no circuit removed")
            return set()
    except Exception as e:  # noqa: BLE001
        print(f"The lookup by code does not answer ({e}): no circuit removed")
        return set()
    deleted = set()
    for code in missing:
        try:
            if not exists(code):
                deleted.add(code)
        except Exception as e:  # noqa: BLE001 - not checked: kept
            print(f"  {code} could not be checked: {e}")
    return deleted


def problems(box, segments):
    lats, lons = [box[0][0], box[1][0]], [box[0][1], box[1][1]]
    found = []
    if max(lats) - min(lats) < 1e-5 or max(lons) - min(lons) < 1e-5:
        found.append("empty box")
    for number, start, end in segments:
        if distance(start, end) > MAX_LINE_METERS:
            found.append(f"line {number}: {distance(start, end):.0f} m")
        elif any(p[0] < min(lats) - BOX_MARGIN or p[0] > max(lats) + BOX_MARGIN or
                 p[1] < min(lons) - BOX_MARGIN or p[1] > max(lons) + BOX_MARGIN for p in (start, end)):
            found.append(f"line {number}: outside the box")
    return found


def corners_of(configuration, box, old):
    """The corners to publish, [number, name, [lat, lon]] in the order driven, and what is wrong with those of lapviz.com."""
    published = (old or {}).get("corners")
    if "corners" not in configuration:  # An API that does not know them: nothing says that they were removed
        return published, []
    corners = [[c["number"], (c.get("name") or f"T{c['number']}").strip(), point(c)] for c in configuration["corners"] or []]
    issues = corner_errors(corners, box) if corners else []
    return (published if issues else corners), issues


def merge(current, configurations, deleted=frozenset()):
    """The new list of circuits without the deleted codes, what was added, and the notes for the report."""
    by_code = {c["code"].lower(): c for c in current}
    updated, notes, added = {}, [], []
    for c in sorted(configurations, key=lambda x: x["id"]):
        code = c["code"].lower()
        box = [point(c["boundingBox"]["start"]), point(c["boundingBox"]["end"])]
        segments = [[s["number"], point(s["boundary"]["start"]), point(s["boundary"]["end"])]
                    for s in sorted(c["segments"], key=lambda s: s["number"])]
        old = by_code.get(code)
        issues = problems(box, segments)
        if issues and old:
            notes.append(f"`{code}`: lapviz.com {', '.join(issues)}, published lines kept")
            box, segments = old["box"], old["segments"]
        elif issues:  # A lap timer could not use it
            notes.append(f"`{code}`: lapviz.com {', '.join(issues)}, not added")
            continue
        elif old and old["segments"] != segments:
            notes.append(f"`{code}`: timing lines updated")
        elif not old:
            added.append(f"{c['name']} (`{code}`, {c.get('location') or '?'}, {c.get('countryCode') or '?'})")

        corners, corner_issues = corners_of(c, box, old)
        if corner_issues:
            notes.append(f"`{code}`: lapviz.com {', '.join(corner_issues)}, "
                         + ("published corners kept" if corners else "corners not published"))
        elif old and (old.get("corners") or []) != (corners or []):
            notes.append(f"`{code}`: corners updated")

        entry = {"id": c["id"], "name": c["name"], "location": c.get("location"), "code": c["code"],
                 "country": c.get("countryCode"), "useDirection": True, "zoom": c["zoom"],
                 "weather": c.get("weatherForecastCode"), "test": c.get("test") or None, "updated": c.get("updated"),
                 "center": point(c["center"]), "box": box, "segments": segments, "corners": corners or None}
        if c.get("type", 1) != 1:
            entry["type"] = "Open"
        updated[code] = {k: v for k, v in entry.items() if v not in (None, "")}

    for code in by_code:
        if code not in updated and code not in deleted:  # Not listed but not deleted, or not read: kept as is
            updated[code] = by_code[code]
            notes.append(f"`{code}`: not listed by lapviz.com, kept")

    order = [code for code in by_code if code in updated] + sorted(code for code in updated if code not in by_code)
    return [updated[code] for code in order], added, notes


def next_version(previous, now):
    """YYYY.MM.DD of the publication day (UTC), then YYYY.MM.DD.2, .3... for further publications that day."""
    day = now.strftime("%Y.%m.%d")
    if not previous or not previous.startswith(day):
        return day
    parts = previous.split(".")
    return f"{day}.{int(parts[3]) + 1 if len(parts) > 3 else 2}"


def write_atomic(path, data):
    """Writes next to the target, then renames: readers never see a half-written file."""
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise


def manifest_for(raw, count, version, now):
    return {
        "datasetVersion": version,
        "schemaVersion": SCHEMA_VERSION,
        "published": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "circuitCount": count,
        "size": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "url": f"https://raw.githubusercontent.com/{REPO}/{version}/data/circuits.json",
        "latestUrl": f"https://raw.githubusercontent.com/{REPO}/main/data/circuits.json",
        "schema": f"https://raw.githubusercontent.com/{REPO}/main/schema/circuits.schema.json",
        "source": "https://lapviz.com/circuits",
        "license": "CC-BY-4.0",
        "licenseUrl": "https://creativecommons.org/licenses/by/4.0/",
        "attribution": "Circuit data by LapViz.com — CC BY 4.0",
    }


def output(name, value):
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")


def main():
    parser = argparse.ArgumentParser(description="Updates the circuit dataset from the public API of lapviz.com.")
    parser.add_argument("--report", type=Path, help="writes what changed to this Markdown file")
    parser.add_argument("--dry-run", action="store_true", help="reads lapviz.com and reports, writes nothing")
    parser.add_argument("--max-removals", type=int, default=MAX_REMOVALS,
                        help=f"publishes nothing when more circuits were deleted on lapviz.com (default {MAX_REMOVALS})")
    args = parser.parse_args()

    current_raw = CIRCUITS.read_bytes()
    current = json.loads(current_raw.decode("utf-8"))
    try:
        configurations, failed = fetch()
    except Exception as e:  # noqa: BLE001
        sys.exit(f"lapviz.com could not be read ({e}): last valid dataset kept")
    if len(configurations) < len(current) // 2:  # The API is down or changed: do not judge the dataset on that
        sys.exit(f"Only {len(configurations)} circuits read from lapviz.com for {len(current)} published: last valid dataset kept")

    deleted = find_deleted(current, configurations)
    removed = [f"{c['name']} (`{c['code']}`, {c.get('location') or '?'}, {c.get('country') or '?'})"
               for c in current if c["code"].lower() in deleted]
    if len(removed) > args.max_removals:
        print("\n".join(removed))
        sys.exit(f"{len(removed)} circuits deleted on lapviz.com, more than {args.max_removals}: last valid dataset kept. "
                 "Check the list above, then run again with a higher --max-removals")

    circuits, added, notes = merge(current, configurations, deleted)
    raw = canonical(circuits)
    errors, warnings, _ = validate(raw)
    summary = f"{len(circuits)} circuits ({len(added)} new, {len(removed)} removed), API failures: {', '.join(failed) or 'none'}"
    print(summary)
    print("\n".join([f"removed: {name}" for name in removed] + notes + [f"warning: {w}" for w in warnings]))
    if errors:
        print("\n".join(f"error: {e}" for e in errors))
        sys.exit("The new dataset is not valid: last valid dataset kept")

    changed = raw != current_raw
    now = datetime.datetime.now(datetime.timezone.utc)
    previous = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {}
    version = next_version(previous.get("datasetVersion"), now) if changed else previous.get("datasetVersion")

    if args.report:
        text = [f"Circuits read from the public API of [lapviz.com](https://lapviz.com/circuits) by `tools/sync.py`.", "",
                f"Dataset version **{version}**: {summary}.", ""]
        if added:
            text += ["### New circuits", ""] + [f"- {name}" for name in added] + [""]
        if removed:
            text += ["### Removed circuits", "", "Deleted on lapviz.com:", ""] + [f"- {name}" for name in removed] + [""]
        if notes:
            text += ["### Notes", ""] + [f"- {line}" for line in notes] + [""]
        if warnings:
            text += ["### To correct on lapviz.com", ""] + [f"- {line}" for line in warnings] + [""]
        args.report.write_text("\n".join(text), encoding="utf-8")

    output("changed", str(changed).lower())
    output("version", version or "")
    if not changed:
        print("No change: nothing written")
        return
    if args.dry_run:
        print(f"Would publish {version} (dry run: nothing written)")
        return

    manifest = (json.dumps(manifest_for(raw, len(circuits), version, now), ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    write_atomic(CIRCUITS, raw)
    write_atomic(MANIFEST, manifest)
    print(f"Published {version}")


if __name__ == "__main__":
    main()
