#!/usr/bin/env python3
"""Checks data/circuits.json and data/manifest.json before they are published.

    python3 tools/validate.py [circuits.json] [--manifest manifest.json]

Exits with 1 and lists the errors when the dataset must not be published. Warnings (data to correct on
lapviz.com) are printed but do not block. Python 3.8+, standard library only.

Errors (block the publication):
- not a JSON array of objects, or a required field missing or of the wrong type;
- two circuits with the same id or the same code (codes compared case-insensitively);
- a coordinate outside [-90, 90] / [-180, 180], or at (0, 0);
- an empty bounding box, a centre on a corner of the box, no timing line, segment numbers that are not 1..n;
- a timing line longer than 150 m or with an end outside the bounding box (2e-3 degrees of margin);
- a corner that is not [number, name, [lat, lon]], a number outside 1..99 or used twice, a corner outside the box (same margin);
- fewer circuits than the floor below (an API failure would otherwise publish a truncated dataset);
- the file not written in the canonical layout (one circuit per line), so that diffs and checksums stay stable;
- with --manifest: count, size or SHA-256 different from the file.

Warnings: duplicate names, names in lower case or with spaces around, missing location or country, and the
geometry errors of KNOWN_BAD_GEOMETRY (circuits already published with them, to correct on lapviz.com).
"""

import argparse
import hashlib
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CIRCUITS = ROOT / "data" / "circuits.json"
MANIFEST = ROOT / "data" / "manifest.json"

MIN_CIRCUITS = 250  # Raise it as the dataset grows; never lower it to let a sync through
MAX_LINE_METERS = 150
BOX_MARGIN = 0.002
CODE = re.compile(r"^[a-z0-9][a-z0-9-]*$", re.IGNORECASE)
COUNTRY = re.compile(r"^[A-Za-z]{2}$")
UPDATED = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$")
# Published with a wrong geometry before this check existed: reported as warnings until corrected on lapviz.com.
# 209 Brands Hatch (Indy) carries the start line of 208 (Blyton Park).
KNOWN_BAD_GEOMETRY = {"209"}
FIELDS = {"id", "name", "location", "code", "country", "type", "useDirection", "sectorTimeout", "zoom", "weather",
          "test", "updated", "center", "box", "segments", "corners"}
MAX_CORNER_NUMBER = 99


def distance(a, b):
    """Great-circle distance in metres between two [lat, lon] points."""
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    return 2 * 6371000 * math.asin(math.sqrt(math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2))


def canonical(circuits):
    """The published layout: one compact circuit per line, LF line endings, UTF-8 without BOM."""
    lines = [json.dumps(c, ensure_ascii=False, separators=(",", ":")) for c in circuits]
    return ("[\n" + ",\n".join(lines) + "\n]\n").encode("utf-8")


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def is_point(value):
    return (isinstance(value, list) and len(value) == 2 and all(is_number(v) for v in value)
            and -90 <= value[0] <= 90 and -180 <= value[1] <= 180 and value != [0, 0])


def corner_errors(corners, box):
    """What is wrong with the corners of a circuit, given its valid box."""
    if not isinstance(corners, list) or not corners:
        return ["corners is not a list with at least one corner (omit it when there is none)"]
    lats, lons = sorted([box[0][0], box[1][0]]), sorted([box[0][1], box[1][1]])
    errors, numbers = [], set()
    for i, corner in enumerate(corners):
        if not (isinstance(corner, list) and len(corner) == 3 and isinstance(corner[0], int) and not isinstance(corner[0], bool)
                and 1 <= corner[0] <= MAX_CORNER_NUMBER and isinstance(corner[1], str) and corner[1].strip() and is_point(corner[2])):
            errors.append(f"corner {i} is not [number 1..{MAX_CORNER_NUMBER}, name, [lat, lon]]")
            continue
        number, _, (lat, lon) = corner
        if number in numbers:
            errors.append(f"two corners have the number {number}")
        numbers.add(number)
        if not (lats[0] - BOX_MARGIN <= lat <= lats[1] + BOX_MARGIN and lons[0] - BOX_MARGIN <= lon <= lons[1] + BOX_MARGIN):
            errors.append(f"corner {number} is outside the box")
    return errors


def check_circuit(c, where, errors):
    if not isinstance(c, dict):
        errors.append(f"{where}: not an object")
        return
    for field in ("id", "name", "code"):
        if not isinstance(c.get(field), str) or not c[field].strip():
            errors.append(f"{where}: '{field}' missing or empty")
    if isinstance(c.get("code"), str) and not CODE.match(c["code"]):
        errors.append(f"{where}: code '{c['code']}' has characters other than letters, digits and '-'")
    for field in ("location", "weather"):
        if field in c and not isinstance(c[field], str):
            errors.append(f"{where}: '{field}' is not a string")
    if "country" in c and not (isinstance(c["country"], str) and COUNTRY.match(c["country"])):
        errors.append(f"{where}: country '{c['country']}' is not an ISO 3166-1 alpha-2 code")
    if "type" in c and c["type"] not in ("Closed", "Open"):
        errors.append(f"{where}: type '{c['type']}' is not Closed or Open")
    for field in ("useDirection", "test"):
        if field in c and not isinstance(c[field], bool):
            errors.append(f"{where}: '{field}' is not a boolean")
    for field in ("zoom", "sectorTimeout"):
        if field in c and not (isinstance(c[field], int) and not isinstance(c[field], bool) and c[field] >= 0):
            errors.append(f"{where}: '{field}' is not a non-negative integer")
    if "updated" in c and not (isinstance(c["updated"], str) and UPDATED.match(c["updated"])):
        errors.append(f"{where}: updated '{c['updated']}' is not an ISO 8601 date and time with offset")
    if "center" in c and not is_point(c["center"]):
        errors.append(f"{where}: center is not a valid [lat, lon]")

    box = c.get("box")
    if not (isinstance(box, list) and len(box) == 2 and all(is_point(p) for p in box)):
        errors.append(f"{where}: box is not two valid [lat, lon] corners")
        return
    lats, lons = sorted([box[0][0], box[1][0]]), sorted([box[0][1], box[1][1]])
    if lats[1] - lats[0] < 1e-5 or lons[1] - lons[0] < 1e-5:
        errors.append(f"{where}: empty box")
    elif c.get("center") in box:  # A centre copied from a corner: maps and distance searches would be off
        errors.append(f"{where}: center is a corner of the box")

    if "corners" in c:
        errors += [f"{where}: {error}" for error in corner_errors(c["corners"], box)]

    segments = c.get("segments")
    if not isinstance(segments, list) or not segments:
        errors.append(f"{where}: no timing line")
        return
    for i, s in enumerate(segments):
        if not (isinstance(s, list) and len(s) == 3 and isinstance(s[0], int) and not isinstance(s[0], bool)
                and is_point(s[1]) and is_point(s[2])):
            errors.append(f"{where}: segment {i} is not [number, [lat, lon], [lat, lon]]")
            return
    if [s[0] for s in segments] != list(range(1, len(segments) + 1)):
        errors.append(f"{where}: segment numbers are not 1..{len(segments)} in order")
    for number, start, end in segments:
        length = distance(start, end)
        if length > MAX_LINE_METERS:
            errors.append(f"{where}: line {number} is {length:.0f} m long (at most {MAX_LINE_METERS} m)")
        if any(p[0] < lats[0] - BOX_MARGIN or p[0] > lats[1] + BOX_MARGIN or
               p[1] < lons[0] - BOX_MARGIN or p[1] > lons[1] + BOX_MARGIN for p in (start, end)):
            errors.append(f"{where}: line {number} is outside the box")


def validate(raw, manifest=None):
    """Returns (errors, warnings, circuits) for the bytes of a circuits.json file."""
    errors, warnings = [], []
    try:
        circuits = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        return [f"not valid UTF-8 JSON: {e}"], warnings, None
    if not isinstance(circuits, list):
        return ["the root is not an array"], warnings, None

    ids, codes, names = {}, {}, {}
    for i, c in enumerate(circuits):
        where = f"#{i} {c.get('code') if isinstance(c, dict) else '?'}"
        if isinstance(c, dict) and c.get("code") in KNOWN_BAD_GEOMETRY:
            known = []
            check_circuit(c, where, known)
            warnings += [f"{line} (known, to correct on lapviz.com)" for line in known]
        else:
            check_circuit(c, where, errors)
        if not isinstance(c, dict):
            continue
        name = c.get("name")
        if isinstance(name, str) and name and (name != name.strip() or not (name[0].isupper() or name[0].isdigit())):
            warnings.append(f"{where}: name \"{name}\" should be the real name of the circuit (capital, no spaces around)")
        for key, seen in ((c.get("id"), ids), (str(c.get("code")).lower(), codes)):
            if key in seen:
                errors.append(f"{where}: same id or code as #{seen[key]}")
            seen[key] = i
        names.setdefault(c.get("name"), []).append(c.get("code"))
        unknown = set(c) - FIELDS
        if unknown:
            warnings.append(f"{where}: fields not in the schema: {', '.join(sorted(unknown))}")
        empty = [field for field in ("location", "country") if not c.get(field)]
        if empty:
            warnings.append(f"{where}: no {' or '.join(empty)}, fill it on lapviz.com")
    for name, same in names.items():
        if len(same) > 1:
            warnings.append(f"{', '.join(map(str, same))}: same name \"{name}\", rename or merge them on lapviz.com")

    if len(circuits) < MIN_CIRCUITS:
        errors.append(f"{len(circuits)} circuits, fewer than the floor of {MIN_CIRCUITS}")
    if not errors and raw != canonical(circuits):
        errors.append("not in the canonical layout (one circuit per line, LF, UTF-8 without BOM): rewrite it with tools/sync.py")

    if manifest is not None:
        expected = {"circuitCount": len(circuits), "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
        for key, value in expected.items():
            if manifest.get(key) != value:
                errors.append(f"manifest {key} is {manifest.get(key)!r}, the file gives {value!r}")
        for key in ("datasetVersion", "schemaVersion", "published", "url"):
            if not manifest.get(key):
                errors.append(f"manifest {key} missing")

    return errors, warnings, circuits


def main():
    parser = argparse.ArgumentParser(description="Checks the circuit dataset before publication.")
    parser.add_argument("file", nargs="?", type=Path, default=CIRCUITS)
    parser.add_argument("--manifest", nargs="?", type=Path, const=MANIFEST, help="also check the manifest (default data/manifest.json)")
    args = parser.parse_args()

    manifest = json.loads(args.manifest.read_text(encoding="utf-8")) if args.manifest else None
    errors, warnings, circuits = validate(args.file.read_bytes(), manifest)
    for line in warnings:
        print(f"warning: {line}")
    for line in errors:
        print(f"error: {line}")
    if errors:
        print(f"{args.file}: {len(errors)} error(s), not publishable")
        sys.exit(1)
    print(f"{args.file}: {len(circuits)} circuits, valid ({len(warnings)} warning(s))")


if __name__ == "__main__":
    main()
