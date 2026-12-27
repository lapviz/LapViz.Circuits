#!/usr/bin/env python3
"""Builds data/outlines.json: the shape of the track of each circuit, as a closed line, from OpenStreetMap.

    python3 tools/outlines.py [--dry-run] [--report report.md] [--ways ways.json] [--save-ways ways.json]
                              [--max-removals N]
    python3 tools/outlines.py --check [outlines.json]

For every closed circuit of data/circuits.json, reads the ways tagged highway=raceway in its bounding box (Overpass
API, no key) and keeps the loop that passes on its timing lines, when OpenStreetMap gives one reasonable answer: the
only loop, the loop a mapper drew as a single way, or the longest of loops that differ by a chicane. A circuit gets no
outline rather than a doubtful one; the report says why. The rules are in docs/OUTLINES.md.

The outlines are a database derived from OpenStreetMap: data/outlines.json is published under the Open Database
License (ODbL) 1.0, not under the CC BY 4.0 licence of data/circuits.json. See docs/OUTLINES.md.

Nothing is written when the Overpass API cannot be read, when the result fails the checks, or when more outlines
than --max-removals disappear at once: the last valid file stays published. Python 3.8+, standard library only.
"""

import argparse
import datetime
import json
import math
import os
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate import CIRCUITS, distance, is_point  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUTLINES = ROOT / "data" / "outlines.json"
REPO = "lapviz/LapViz.Circuits"
SCHEMA_VERSION = "1.0.0"  # Change only with schema/outlines.schema.json
OVERPASS = "https://overpass-api.de/api/interpreter"
USER_AGENT = f"LapViz.Circuits-outlines (+https://github.com/{REPO})"
HEADER = {
    "schemaVersion": SCHEMA_VERSION,
    "license": "ODbL-1.0",
    "licenseUrl": "https://opendatacommons.org/licenses/odbl/1-0/",
    "attribution": "© OpenStreetMap contributors",
    "attributionUrl": "https://www.openstreetmap.org/copyright",
    "source": "https://www.openstreetmap.org",
}

BATCH = 80  # Circuits per Overpass request
PAUSE = 4  # Seconds between two requests: the public Overpass API asks for restraint
NEAR = 12.0  # Metres: a timing line drawn short of the centre line still designates the way this close to its middle
SAME = 3.0  # Metres: two ways this close to each other in distance to the middle of a line cannot be told apart
EDGE = 0.0003  # Degrees (about 30 m): how far out of the box of its circuit a loop may go
SAME_TRACK = 0.85  # Loops sharing this much of the longest one are the same track with a variant (a chicane and its bypass)
MAX_LOOPS = 64  # More loops than this through the start line: a venue too tangled to choose in
MAX_STEPS = 200000  # Search budget of the loops of one circuit
MIN_LENGTH = 200  # Metres: shorter is not a track
MAX_LENGTH = 30000
MIN_POINTS = 8
TOLERANCE = 0.5  # Metres: points closer than this to the line between their neighbours are dropped
BOX_MARGIN = 0.002  # Degrees, as tools/validate.py
MIN_SPAN = 0.35  # A loop spanning less than this share of the box of its circuit, one way or the other, is not its track
FILL = 60.0  # Metres: a loop reaching this much closer to a side of the box than the chosen one is another layout
SHARED = 25.0  # Metres: start/finish lines this close to each other are the same line
MIN_OUTLINES = 100  # Floor of the published file (an Overpass failure would otherwise publish a truncated one)
MAX_REMOVALS = 10  # Outlines that may disappear in one run
PIT_LANE = {"pitlane", "pit_lane", "pit"}
METRES = 111320.0  # Per degree of latitude


# ---------------------------------------------------------------- geometry

class Frame:
    """Local metres around a point: fine at the scale of a circuit."""

    def __init__(self, lat, lon):
        self.lat, self.lon, self.k = lat, lon, math.cos(math.radians(lat))

    def xy(self, point):
        return ((point[1] - self.lon) * METRES * self.k, (point[0] - self.lat) * METRES)

    def point(self, xy):
        return [round(self.lat + xy[1] / METRES, 6), round(self.lon + xy[0] / (METRES * self.k), 6)]


def crossing(a, b, p, q):
    """Where the segments a-b and p-q cross: (share of p-q, point), or None."""
    rx, ry = b[0] - a[0], b[1] - a[1]
    sx, sy = q[0] - p[0], q[1] - p[1]
    denominator = rx * sy - ry * sx
    if abs(denominator) < 1e-12:
        return None
    t = ((p[0] - a[0]) * sy - (p[1] - a[1]) * sx) / denominator
    u = ((p[0] - a[0]) * ry - (p[1] - a[1]) * rx) / denominator
    if 0 <= t <= 1 and 0 <= u <= 1:
        return u, (p[0] + u * sx, p[1] + u * sy)
    return None


def nearest(m, p, q):
    """The point of the segment p-q closest to m: (distance, share of p-q, point)."""
    sx, sy = q[0] - p[0], q[1] - p[1]
    squared = sx * sx + sy * sy
    u = 0.0 if squared == 0 else max(0.0, min(1.0, ((m[0] - p[0]) * sx + (m[1] - p[1]) * sy) / squared))
    point = (p[0] + u * sx, p[1] + u * sy)
    return math.hypot(m[0] - point[0], m[1] - point[1]), u, point


def simplify(points, tolerance):
    """Douglas-Peucker on an open line of (x, y) points: both ends are kept."""
    if len(points) < 3:
        return list(points)
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        first, last = stack.pop()
        worst, index = 0.0, None
        for i in range(first + 1, last):
            d = nearest(points[i], points[first], points[last])[0]
            if d > worst:
                worst, index = d, i
        if index is not None and worst > tolerance:
            keep[index] = True
            stack += [(first, index), (index, last)]
    return [p for p, kept in zip(points, keep) if kept]


def closed_length(points):
    """Length in metres of the closed line through [lat, lon] points."""
    return sum(distance(points[i], points[(i + 1) % len(points)]) for i in range(len(points)))


# ---------------------------------------------------------------- OpenStreetMap

def box_of(circuit):
    (lat1, lon1), (lat2, lon2) = circuit["box"]
    return min(lat1, lat2), min(lon1, lon2), max(lat1, lat2), max(lon1, lon2)


def wanted(circuit):
    """Closed circuits only: a point-to-point stage has no loop, a test layout is not a venue."""
    return circuit.get("type", "Closed") == "Closed" and not circuit.get("test")


def post(query, attempts=3):
    """POST a query to the Overpass API, retrying transient failures."""
    data = urllib.parse.urlencode({"data": query}).encode("utf-8")
    for attempt in range(1, attempts + 1):
        try:
            request = urllib.request.Request(OVERPASS, data=data, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            with urllib.request.urlopen(request, timeout=240) as response:
                return json.load(response)
        except Exception as e:  # noqa: BLE001 - network, HTTP and JSON errors alike
            if attempt == attempts:
                raise
            print(f"  retry {attempt} after {e}")
            time.sleep(20 * attempt)


def fetch(circuits, ask=post, pause=PAUSE):
    """The raceways of OpenStreetMap in the boxes of the circuits: {way id: {"nodes", "points", "tags"}}."""
    ways = {}
    for start in range(0, len(circuits), BATCH):
        boxes = "".join('way["highway"="raceway"](%.6f,%.6f,%.6f,%.6f);' % box_of(c) for c in circuits[start:start + BATCH])
        answer = ask(f"[out:json][timeout:200];({boxes});out body geom;")
        if not isinstance(answer, dict) or "elements" not in answer or answer.get("remark"):
            # A remark is how Overpass reports a timeout or a memory limit: the answer is partial
            raise RuntimeError(f"Overpass did not answer in full: {str(answer.get('remark') if isinstance(answer, dict) else answer)[:200]}")
        for element in answer["elements"]:
            way = way_of(element)
            if way:
                ways[str(element["id"])] = way
        print(f"  {min(start + BATCH, len(circuits))}/{len(circuits)} circuits asked, {len(ways)} ways")
        if start + BATCH < len(circuits):
            time.sleep(pause)
    return ways


def way_of(element):
    """A way of an Overpass answer in the shape kept here, or None when it is not a usable way."""
    if not isinstance(element, dict) or element.get("type") != "way":
        return None
    nodes, geometry = element.get("nodes"), element.get("geometry")
    if not (isinstance(nodes, list) and isinstance(geometry, list) and len(nodes) == len(geometry) >= 2):
        return None
    points = [[g.get("lat"), g.get("lon")] if isinstance(g, dict) else None for g in geometry]
    if not all(is_point(p) for p in points) or not all(isinstance(n, int) and not isinstance(n, bool) for n in nodes):
        return None
    tags = element.get("tags") if isinstance(element.get("tags"), dict) else {}
    return {"nodes": nodes, "points": points, "tags": {k: v for k, v in tags.items() if isinstance(k, str) and isinstance(v, str)}}


def is_track(way):
    """Not a pit lane, and a line rather than a surface."""
    tags = way["tags"]
    return tags.get("area") != "yes" and tags.get("raceway") not in PIT_LANE and "service" not in tags


# ---------------------------------------------------------------- one circuit

def graph_of(ways, frame):
    """The ways as a graph: {node: {neighbour: (way id, +1 along the way or -1 against it)}}, and the nodes in metres."""
    links, at = {}, {}
    for way_id, way in ways.items():
        for i, node in enumerate(way["nodes"]):
            at[node] = frame.xy(way["points"][i])
        for a, b in zip(way["nodes"], way["nodes"][1:]):
            if a != b:
                links.setdefault(a, {}).setdefault(b, (way_id, 1))
                links.setdefault(b, {}).setdefault(a, (way_id, -1))
    return links, at


def without_dead_ends(links):
    """The graph without the branches that lead nowhere: what is left is made of loops."""
    links = {node: dict(neighbours) for node, neighbours in links.items()}
    ends = [node for node, neighbours in links.items() if len(neighbours) < 2]
    while ends:
        node = ends.pop()
        for neighbour in links.pop(node, {}):
            if neighbour in links:
                del links[neighbour][node]
                if len(links[neighbour]) < 2:
                    ends.append(neighbour)
    return links


def on_line(line, links, at):
    """Where a timing line meets the ways: [(distance to the middle of the line, a, b, share of a-b, point)], closest first."""
    a, b = line
    middle = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    crossed, close = [], []
    for p in links:
        for q in links[p]:
            if p < q:
                hit = crossing(a, b, at[p], at[q])
                if hit:
                    crossed.append((math.hypot(hit[1][0] - middle[0], hit[1][1] - middle[1]), p, q, hit[0], hit[1]))
                else:
                    d, share, point = nearest(middle, at[p], at[q])
                    if d <= NEAR:
                        close.append((d, p, q, share, point))
    return sorted(crossed) or sorted(close)[:1]


def sense_of(way, sense):
    """+1 when going this way along a one-way way follows it, -1 when it goes against it, 0 when the way is not one-way."""
    value = way["tags"].get("oneway")
    if value in ("yes", "true", "1"):
        return sense
    if value in ("-1", "reverse"):
        return -sense
    return 0


def loops_through(links, ways, a, b):
    """
    The loops through the edge a-b that a vehicle can drive: every one-way way of a loop is followed in the same sense
    (all along, or all against for a track run the other way round). Each loop is its nodes from a (a, b, ..., back to
    a) with the sense it was found in (+1: a to b follows the one-ways, -1: goes against them, 0: no one-way in it).
    None when there are too many.
    """
    found, steps = {}, 0
    for first, second, flow in ((a, b, 1), (a, b, -1), (b, a, 1), (b, a, -1)):
        way_id, sense = links[first][second]
        if sense_of(ways[way_id], sense) == -flow:
            continue
        path, seen = [second], {first, second}
        stack = [iter(sorted(links[second]))]
        while stack:
            for node in stack[-1]:
                steps += 1
                if steps > MAX_STEPS:
                    return None
                way_id, sense = links[path[-1]][node]
                if sense_of(ways[way_id], sense) == -flow:
                    continue  # Against a one-way
                if node == first:
                    if len(path) > 1:  # Not the edge itself
                        loop = [first] + path if first == a else [a, first] + path[:0:-1]
                        going = flow if first == a else -flow
                        key = tuple(loop)
                        edges = [links[n][loop[(i + 1) % len(loop)]] for i, n in enumerate(loop)]
                        one_way = any(sense_of(ways[way_id], sense) for way_id, sense in edges)
                        found.setdefault(key, going if one_way else 0)
                        if len(found) > MAX_LOOPS:
                            return None
                    continue
                if node in seen:
                    continue
                seen.add(node)
                path.append(node)
                stack.append(iter(sorted(links[node])))
                break
            else:
                stack.pop()
                seen.discard(path.pop())
    return [(list(loop), going) for loop, going in found.items()]


def positions(loop, at, line, start):
    """Distances along the loop, from the start point, where a timing line meets it (empty when it does not)."""
    a, b = line
    middle = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    crossed, close, travelled = [], [], -start
    for i, node in enumerate(loop):
        p, q = at[node], at[loop[(i + 1) % len(loop)]]
        length = math.hypot(q[0] - p[0], q[1] - p[1])
        hit = crossing(a, b, p, q)
        if hit:
            crossed.append(travelled + hit[0] * length)
        else:
            d, share, _ = nearest(middle, p, q)
            if d <= NEAR:
                close.append((d, travelled + share * length))
        travelled += length
    total = travelled + start
    return [s % total for s in crossed] or [s % total for _, s in sorted(close)[:1]]


def in_order(marks, total, forward):
    """Whether the lines 2..n are met in their order after the start line, going forward or backward along the loop."""
    last = 0.0
    for places in marks:
        after = sorted(s if forward else total - s for s in places)
        after = [s for s in after if s > last]
        if not after:
            return False
        last = after[0]
    return True


def edges_of(loop, at):
    """{edge: length in metres} of a loop of nodes."""
    edges = {}
    for i, node in enumerate(loop):
        other = loop[(i + 1) % len(loop)]
        edges[(min(node, other), max(node, other))] = math.hypot(at[other][0] - at[node][0], at[other][1] - at[node][1])
    return edges


def choose(circuit, ways):
    """
    The loop of a circuit among the ways of OpenStreetMap: {"loop", "how", ...} or {"why": the reason there is none}.
    "how" says what decided: "only" (one loop passes on the timing lines), "way" (several do, one of them is a single
    way: the mapper drew the track as one loop), "longest" (several do, all nearly the same: a chicane and its bypass).
    """
    south, west, north, east = box_of(circuit)
    frame = Frame((south + north) / 2, (west + east) / 2)
    inside = {way_id: way for way_id, way in ways.items()
              if is_track(way) and any(south <= p[0] <= north and west <= p[1] <= east for p in way["points"])}
    if not inside:
        return {"why": "no raceway in OpenStreetMap"}
    links, at = graph_of(inside, frame)
    lines = [(frame.xy(a), frame.xy(b)) for _, a, b in circuit["segments"]]
    found = {"frame": frame, "at": at, "links": links, "ways": inside, "lines": lines}

    starts = on_line(lines[0], links, at)
    if not starts:
        return dict(found, why="no raceway on the start/finish line")
    loops_only = without_dead_ends(links)
    starts = [s for s in starts if s[1] in loops_only and s[2] in loops_only.get(s[1], {})]
    if not starts:
        return dict(found, why="the raceway on the start/finish line is not a closed loop")
    # The line is drawn across its track: the way closest to its middle. Two ways as close as each other (a line
    # drawn across two tracks side by side) leave no answer.
    if len(starts) > 1 and starts[1][0] - starts[0][0] < SAME and math.hypot(starts[1][4][0] - starts[0][4][0], starts[1][4][1] - starts[0][4][1]) > SAME:
        return dict(found, why="the start/finish line crosses two raceways at the same distance from its middle")
    _, a, b, share, start_point = starts[0]
    start = share * math.hypot(at[b][0] - at[a][0], at[b][1] - at[a][1])

    loops = loops_through(loops_only, inside, a, b)
    if loops is None:
        return dict(found, why="too many loops through the start/finish line")
    fitting = []
    for loop, going in loops:
        if any(not (south - EDGE <= frame.point(at[n])[0] <= north + EDGE and west - EDGE <= frame.point(at[n])[1] <= east + EDGE) for n in loop):
            continue  # Another layout of the venue, or a road: the track of a circuit is in its box
        edges = edges_of(loop, at)
        total = sum(edges.values())
        marks = [positions(loop, at, line, start) for line in lines[1:]]
        if not all(marks):
            continue
        forward, backward = in_order(marks, total, True), in_order(marks, total, False)
        if len(lines) < 3 or forward or backward:
            fitting.append({"loop": loop, "total": total, "edges": edges, "forward": forward, "backward": backward, "going": going})
    found["fitting"] = fitting
    if not fitting:
        return dict(found, why="no loop passes on every timing line in order")
    fitting.sort(key=lambda f: -f["total"])
    how, chosen = "only", fitting[0]
    if len(fitting) > 1:
        single = [f for f in fitting if len({links[n][f["loop"][(i + 1) % len(f["loop"])]][0] for i, n in enumerate(f["loop"])}) == 1]
        if len(single) == 1:
            how, chosen = "way", single[0]
        elif all(sum(d for e, d in f["edges"].items() if e in chosen["edges"]) >= SAME_TRACK * chosen["total"] for f in fitting[1:]):
            how = "longest"
        else:
            lengths = ", ".join(f"{f['total']:.0f}" for f in fitting[:6])
            return dict(found, why=f"{len(fitting)} loops fit the timing lines ({lengths} m)")
        # The box of a circuit is drawn around its track: a loop that reaches further into it is a layout the
        # chosen one leaves out
        (x0, y0), (x1, y1) = frame.xy([south, west]), frame.xy([north, east])

        def gaps(f):
            xs, ys = [at[n][0] for n in f["loop"]], [at[n][1] for n in f["loop"]]
            return min(xs) - x0, x1 - max(xs), min(ys) - y0, y1 - max(ys)

        mine = gaps(chosen)
        found["fuller"] = max(m - o for f in fitting if f is not chosen for m, o in zip(mine, gaps(f)))
        if found["fuller"] > FILL:
            return dict(found, why="another loop fills the box of the circuit better")
    return dict(found, how=how, a=a, b=b, start_point=start_point, **chosen)


def outline_of(circuit, ways, twins=()):
    """
    The outline of a circuit from the ways of OpenStreetMap: (outline, how it was chosen), or (None, why there is none).
    twins: the other circuits that share its start/finish line (see twins_of).
    """
    found = choose(circuit, ways)
    if "why" in found:
        return None, found["why"]
    if twins and found["how"] == "way":
        # Layouts of one venue with the same line: nothing says which loop is whose
        return None, f"several loops fit and other circuits share the start/finish line ({', '.join(twins)})"
    south, west, north, east = box_of(circuit)
    frame, at, links, loop, a, b = found["frame"], found["at"], found["links"], found["loop"], found["a"], found["b"]

    # Direction of travel: the rule of the start line (docs/DATA.md), else the order of three lines or more, else the
    # one-way of the ways. A start line that contradicts the order of the lines leaves the direction unknown. It may
    # contradict the one-way of OpenStreetMap: a track run the other way round is a circuit of its own.
    ahead, known = None, True
    ordered = found["forward"] if len(found["lines"]) >= 3 and found["forward"] != found["backward"] else None
    if circuit.get("useDirection"):
        (ax, ay), (bx, by) = found["lines"][0]
        ahead = (bx - ax) * (at[b][1] - at[a][1]) - (by - ay) * (at[b][0] - at[a][0]) > 0
        known = ordered is None or ordered == ahead
    elif ordered is not None:
        ahead = ordered
    elif found["going"]:
        ahead = found["going"] > 0
    else:
        known = False
    nodes = loop[1:] + loop[:1] if ahead is not False else [loop[0]] + loop[:0:-1]
    # From the start line, round the loop, back to it
    line = simplify([found["start_point"]] + [at[n] for n in nodes] + [found["start_point"]], TOLERANCE)[:-1]
    points = [frame.point(p) for p in line]
    points = [p for i, p in enumerate(points) if p != points[i - 1]]

    length = closed_length(points)
    if len(points) < MIN_POINTS or not MIN_LENGTH <= length <= MAX_LENGTH:
        return None, f"a loop of {length:.0f} m and {len(points)} points is not a track"
    lats, lons = [p[0] for p in points], [p[1] for p in points]
    if (max(lats) - min(lats)) < MIN_SPAN * (north - south) or (max(lons) - min(lons)) < MIN_SPAN * (east - west):
        return None, "the loop is much smaller than the box of the circuit"

    outline = {"code": circuit["code"], "length": round(length)}
    if known:
        outline["oriented"] = True
    outline["ways"] = sorted({int(links[n][loop[(i + 1) % len(loop)]][0]) for i, n in enumerate(loop)})
    outline["points"] = points
    return outline, found["how"]


def twins_of(circuits):
    """
    {code: the other circuits that share its start/finish line}. Two circuits on one line run in opposite directions
    are left out: the same track, both ways round.
    """
    def middle(c):
        _, a, b = c["segments"][0]
        return [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]

    def opposite(c, d):
        (_, a, b), (_, p, q) = c["segments"][0], d["segments"][0]
        return (b[0] - a[0]) * (q[0] - p[0]) + (b[1] - a[1]) * (q[1] - p[1]) < 0

    wanted_ones = [c for c in circuits if wanted(c)]
    twins = {}
    for i, c in enumerate(wanted_ones):
        for d in wanted_ones[i + 1:]:
            if abs(c["center"][0] - d["center"][0]) < 0.5 and distance(middle(c), middle(d)) <= SHARED:
                twins.setdefault(c["code"], []).append(d)
                twins.setdefault(d["code"], []).append(c)
    by_code = {c["code"]: c for c in wanted_ones}
    return {code: sorted(d["code"] for d in others) for code, others in twins.items()
            if not (len(others) == 1 and opposite(by_code[code], others[0]))}


def build(circuits, ways):
    """(outlines in the order of the circuits, {code: why it has none}, {code: how its loop was chosen})."""
    outlines, missing, chosen = [], {}, {}
    twins = twins_of(circuits)
    for circuit in circuits:
        if not wanted(circuit):
            continue
        outline, note = outline_of(circuit, ways, twins.get(circuit["code"], ()))
        if outline:
            outlines.append(outline)
            chosen[circuit["code"]] = note
        else:
            missing[circuit["code"]] = note
    return outlines, missing, chosen


# ---------------------------------------------------------------- the file

def canonical(generated, outlines):
    """The published layout: the header, then one compact outline per line, LF line endings, UTF-8 without BOM."""
    head = dict(HEADER, generated=generated)
    order = ["schemaVersion", "generated", "license", "licenseUrl", "attribution", "attributionUrl", "source"]
    lines = [f"{json.dumps(key)}:{json.dumps(head[key], ensure_ascii=False)}," for key in order]
    rows = [json.dumps(o, ensure_ascii=False, separators=(",", ":")) for o in outlines]
    return ("{\n" + "\n".join(lines) + '\n"outlines":[\n' + ",\n".join(rows) + "\n]\n}\n").encode("utf-8")


def check(raw, circuits=None, strict=False):
    """
    (errors, warnings, document) for the bytes of an outlines.json file; circuits: the dataset it goes with.
    The circuits change every day and the outlines do not: an outline that no longer fits its circuit (removed, box
    or start/finish line moved) is a warning, so that it never blocks the publication of the circuits. With strict,
    as when the outlines are built, it is an error.
    """
    errors, warnings = [], []
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        return [f"not valid UTF-8 JSON: {e}"], warnings, None
    if not isinstance(document, dict) or not isinstance(document.get("outlines"), list):
        return ["the root is not an object with an 'outlines' array"], warnings, None
    for key, value in HEADER.items():
        if document.get(key) != value:
            errors.append(f"'{key}' is {document.get(key)!r}, expected {value!r}")
    generated = document.get("generated")
    if not isinstance(generated, str):
        errors.append("'generated' missing")
    else:
        try:
            datetime.datetime.strptime(generated, "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            errors.append(f"'generated' is {generated!r}, not a UTC date and time (YYYY-MM-DDTHH:MM:SSZ)")

    known = {str(c["code"]).lower(): c for c in circuits} if circuits is not None else None
    stale = errors if strict else warnings
    seen = set()
    for i, outline in enumerate(document["outlines"]):
        where = f"#{i} {outline.get('code') if isinstance(outline, dict) else '?'}"
        if not isinstance(outline, dict) or not isinstance(outline.get("code"), str) or not outline["code"]:
            errors.append(f"{where}: not an object with a code")
            continue
        code = outline["code"].lower()
        if code in seen:
            errors.append(f"{where}: two outlines for the same circuit")
        seen.add(code)
        unknown = set(outline) - {"code", "length", "oriented", "ways", "points"}
        if unknown:
            errors.append(f"{where}: fields not in the schema: {', '.join(sorted(unknown))}")
        if "oriented" in outline and outline["oriented"] is not True:
            errors.append(f"{where}: 'oriented' is true or omitted")
        ways = outline.get("ways")
        if not (isinstance(ways, list) and ways and all(isinstance(w, int) and not isinstance(w, bool) and w > 0 for w in ways)):
            errors.append(f"{where}: 'ways' is not a list of OpenStreetMap way ids")
        points = outline.get("points")
        if not (isinstance(points, list) and len(points) >= MIN_POINTS and all(is_point(p) for p in points)):
            errors.append(f"{where}: 'points' is not a list of at least {MIN_POINTS} valid [lat, lon]")
            continue
        if any(points[j] == points[j - 1] for j in range(len(points))):
            errors.append(f"{where}: two points in a row are the same (the line is closed without repeating its first point)")
        length = closed_length(points)
        if not MIN_LENGTH <= length <= MAX_LENGTH:
            errors.append(f"{where}: {length:.0f} m long, not a track")
        if not (isinstance(outline.get("length"), int) and not isinstance(outline["length"], bool) and abs(outline["length"] - length) <= 1):
            errors.append(f"{where}: 'length' is {outline.get('length')!r}, the points give {length:.0f} m")
        if known is not None:
            if code not in known:
                stale.append(f"{where}: no such circuit in the dataset, the outline goes at the next build")
            else:
                south, west, north, east = box_of(known[code])
                if any(not (south - BOX_MARGIN <= p[0] <= north + BOX_MARGIN and west - BOX_MARGIN <= p[1] <= east + BOX_MARGIN) for p in points):
                    stale.append(f"{where}: leaves the box of its circuit, build the outlines again")
                _, a, b = known[code]["segments"][0]
                if distance(points[0], [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]) > distance(a, b) / 2 + NEAR + 1:
                    stale.append(f"{where}: does not start on the start/finish line of its circuit, build the outlines again")

    if len(document["outlines"]) < MIN_OUTLINES:
        errors.append(f"{len(document['outlines'])} outlines, fewer than the floor of {MIN_OUTLINES}")
    if not errors and raw != canonical(generated, document["outlines"]):
        errors.append("not in the canonical layout (header, then one outline per line, LF, UTF-8 without BOM): rewrite it with tools/outlines.py")
    return errors, warnings, document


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


def published(target=OUTLINES):
    """The outlines of the published file, or none when there is no file yet."""
    return json.loads(target.read_text(encoding="utf-8"))["outlines"] if target.exists() else []


def publish(circuits, outlines, target=OUTLINES, max_removals=MAX_REMOVALS, dry_run=False, generated=None):
    """
    Writes the outlines when they changed and pass the checks: ("unchanged", "refused", "dry run" or "written", the
    lines that say why). The published file is only ever replaced by a valid one.
    """
    previous = published(target)
    if outlines == previous:
        return "unchanged", ["Nothing changed."]
    generated = generated or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    raw = canonical(generated, outlines)
    errors, _, _ = check(raw, circuits, strict=True)
    removed = sorted({o["code"] for o in previous} - {o["code"] for o in outlines})
    if len(removed) > max_removals:
        errors.append(f"{len(removed)} outlines would disappear ({', '.join(removed[:20])}), more than --max-removals {max_removals}")
    if errors:
        return "refused", [f"error: {line}" for line in errors] + ["Not written: the published file stays."]
    if dry_run:
        return "dry run", [f"Dry run: {len(raw)} bytes not written."]
    write_atomic(target, raw)
    return "written", [f"{target}: {len(outlines)} outlines, {len(raw)} bytes"]


def report_of(circuits, outlines, missing, chosen, previous, generated):
    """The report of a run, in Markdown."""
    names = {c["code"]: c["name"] for c in circuits}
    codes = {o["code"] for o in outlines}
    before = {o["code"]: o for o in previous}
    added = sorted(codes - set(before))
    removed = sorted(set(before) - codes)
    changed = sorted(o["code"] for o in outlines if o["code"] in before and o != before[o["code"]])
    lines = [f"# Outlines {generated}", "",
             f"{len(outlines)} outlines for {sum(1 for c in circuits if wanted(c))} closed circuits "
             f"({sum(1 for o in outlines if o.get('oriented'))} in the direction of travel). "
             f"Added: {len(added)}, changed: {len(changed)}, removed: {len(removed)}.", ""]
    for title, items in (("Added", added), ("Changed", changed), ("Removed", removed)):
        if items and previous:
            lines += [f"## {title}", ""] + [f"- {code}: {names.get(code, '?')}" for code in items] + [""]
    hows = {"only": "one loop passes on the timing lines", "way": "several loops, one drawn as a single way",
            "longest": "several loops that are nearly the same track: the longest"}
    lines += ["## How the loops were chosen", "", "| How | Circuits |", "|---|---|"]
    lines += [f"| {text} | {sum(1 for h in chosen.values() if h == how)} |" for how, text in hows.items()] + [""]
    unsure = sorted(o["code"] for o in outlines if not o.get("oriented"))
    if unsure:
        lines += ["## Direction to check", "", "The start/finish line of these circuits contradicts the order of their "
                  "timing lines, so their outline has no direction: " + ", ".join(unsure) + ".", ""]
    reasons = {}
    for code, why in missing.items():
        key = ("several loops fit the timing lines" if "loops fit the timing lines" in why
               else "several loops fit and other circuits share the start/finish line" if "share the start/finish line" in why
               else "a loop too short or too long" if why.startswith("a loop of") else why)
        reasons.setdefault(key, []).append(code)
    lines += ["## Circuits without outline", "", "| Why | Circuits |", "|---|---|"]
    lines += [f"| {why} | {len(found)}: {', '.join(sorted(found))} |" for why, found in sorted(reasons.items(), key=lambda r: -len(r[1]))]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description="Builds the outlines of the circuits from OpenStreetMap, or checks the published file.")
    parser.add_argument("--check", nargs="?", type=Path, const=OUTLINES, help="check an outlines file (default data/outlines.json) and exit")
    parser.add_argument("--strict", action="store_true", help="with --check: an outline that no longer fits its circuit is an error")
    parser.add_argument("--dry-run", action="store_true", help="build and report, write nothing")
    parser.add_argument("--report", type=Path, help="write the report (Markdown) there")
    parser.add_argument("--ways", type=Path, help="read the ways from this file instead of the Overpass API")
    parser.add_argument("--save-ways", type=Path, help="keep the ways read from the Overpass API in this file")
    parser.add_argument("--max-removals", type=int, default=MAX_REMOVALS, help="most outlines that may disappear in one run")
    args = parser.parse_args()
    circuits = json.loads(CIRCUITS.read_text(encoding="utf-8"))

    if args.check:
        errors, warnings, document = check(args.check.read_bytes(), circuits, args.strict)
        for line in warnings:
            print(f"warning: {line}")
        for line in errors:
            print(f"error: {line}")
        if errors:
            print(f"{args.check}: {len(errors)} error(s), not publishable")
            sys.exit(1)
        print(f"{args.check}: {len(document['outlines'])} outlines, valid ({len(warnings)} warning(s))")
        return

    if args.ways:
        ways = json.loads(args.ways.read_text(encoding="utf-8"))
    else:
        ways = fetch([c for c in circuits if wanted(c)])
        if args.save_ways:
            args.save_ways.write_text(json.dumps(ways), encoding="utf-8")
    outlines, missing, chosen = build(circuits, ways)

    generated = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    report = report_of(circuits, outlines, missing, chosen, published(), generated)
    if args.report:
        args.report.write_text(report, encoding="utf-8")
    print(report.split("\n\n")[1])
    status, lines = publish(circuits, outlines, OUTLINES, args.max_removals, args.dry_run, generated)
    print("\n".join(lines))
    if status == "refused":
        sys.exit(1)


if __name__ == "__main__":
    main()
