# Track outlines

`data/outlines.json` gives, for the circuits where it is known, the **shape of the track** as a closed line: what an
application needs to draw a track map, to place a vehicle on it, or to know how far along the lap a timing line is.

It is built from [OpenStreetMap](https://www.openstreetmap.org) and published as a **separate file under its own
licence**, the Open Database License (ODbL) 1.0, with the credit "© OpenStreetMap contributors". The circuits and their
timing lines (`data/circuits.json`) stay under CC BY 4.0 and contain nothing from OpenStreetMap. See [Licence](#licence).

Lap timing does not need this file: laps and sectors are timed on the lines of `data/circuits.json`.

## Format

One JSON object, UTF-8, described by [`schema/outlines.schema.json`](../schema/outlines.schema.json): a header, then
one outline per line.

```json
{
"schemaVersion":"1.0.0",
"generated":"2026-12-27T19:08:42Z",
"license":"ODbL-1.0",
"licenseUrl":"https://opendatacommons.org/licenses/odbl/1-0/",
"attribution":"© OpenStreetMap contributors",
"attributionUrl":"https://www.openstreetmap.org/copyright",
"source":"https://www.openstreetmap.org",
"outlines":[
{"code":"genk","length":1304,"oriented":true,"ways":[67660672],"points":[[50.988416,5.564389],[50.987966,5.565233],…]},
…
]
}
```

| Field | Description |
|---|---|
| `schemaVersion` | Version of this format. A reader of `1.x` ignores the fields it does not know. |
| `generated` | When the outlines were last built with a change, UTC. The file is not rewritten when nothing changed. |
| `license`, `licenseUrl` | Always `ODbL-1.0`. |
| `attribution`, `attributionUrl` | The credit to show wherever an outline is shown. |
| `outlines[].code` | The `code` of the circuit in `data/circuits.json`. At most one outline per circuit. |
| `outlines[].length` | Length of the closed line, in metres. |
| `outlines[].oriented` | `true` when the points are in the direction of travel. Omitted when the direction is unknown. |
| `outlines[].ways` | The OpenStreetMap ways the outline is made of: `https://www.openstreetmap.org/way/<id>`. |
| `outlines[].points` | The line, `[latitude, longitude]` in WGS 84, 6 decimals. |

Conventions:

- The line is **closed**: the last point joins the first, which is not repeated.
- The **first point is on the start/finish line**: where the track met line 1 of the circuit when the outline was built.
  Timing lines can move on lapviz.com afterwards, so place them yourself on the outline (example below) instead of
  assuming a position.
- The **direction** is the one the start/finish line of `data/circuits.json` counts laps in (the direction rule of
  [DATA.md](DATA.md)). A track run both ways is two circuits with the same shape and opposite directions.
- The line is the **centre of the track as mapped**, not the racing line, and it is simplified: points less than 0.5 m
  from the line between their neighbours are dropped. `length` is the length of that line, close to the official lap
  length but not equal to it.
- A circuit without outline is normal. Never treat it as an error, and never guess a shape from the box.

## Which circuits have one

About six closed circuits in ten: 185 of 316 at the first publication (2026-12-27). Point-to-point circuits
(`"type": "Open"`) and test circuits have none.

`tools/outlines.py` reads the ways tagged `highway=raceway` in the box of each circuit and keeps the loops that:

- are made of track ways (pit lanes and ways drawn as surfaces are left out), end to end,
- stay in the box of the circuit,
- can be driven: every one-way way of the loop in the same sense,
- go through the way that the start/finish line crosses, and pass on every other timing line, in their order when the
  circuit has three lines or more.

An outline is published when that leaves one reasonable answer:

| Case | Outline |
|---|---|
| One loop | That loop. |
| Several loops, one of them drawn as a single closed way | That way: the mapper drew the track as one loop, the other loops are shortcuts. |
| Several loops that share at least 85 % of the longest | The longest: one track, with a chicane and its bypass. |

and none in these cases, because **a circuit gets no outline rather than a doubtful one**:

- no raceway in OpenStreetMap, or none under the start/finish line, or one that is not a loop;
- several loops that are different layouts, or too many to tell;
- the start/finish line lies between two tracks side by side;
- another loop reaches further into the box of the circuit than the chosen one, or the loop is much smaller than the
  box: the track mapped is not the whole circuit;
- several circuits share the start/finish line and several loops fit: layouts of one venue that nothing tells apart.

The build writes a report with the reason for every circuit left out.

## Accuracy and limits

- The shape is as good as the map. On three circuits compared with GPS laps, the laps stay 2 to 3 m from the outline on
  average, and 95 % of their points within 4 to 9 m.
- Every outline of the first publication was looked at once, drawn over the ways and the timing lines of its circuit.
  They were not compared one by one with aerial imagery or with laps.
- Where several loops fit, the single closed way is the main layout in most venues, not in all of them: a circuit of
  this dataset that is a shorter layout of its venue can get the outline of the long one.
- On five circuits the start/finish line contradicts the order of the timing lines; their outline has no `oriented`.
- An outline follows the map, not the dataset version: it can describe a track as it was mapped before a rebuild.

## Using it

Place the timing lines of a circuit along its outline, in Python, with nothing to install:

```python
import json, math, urllib.request

base = "https://raw.githubusercontent.com/lapviz/LapViz.Circuits/main/data/"
circuits = {c["code"]: c for c in json.load(urllib.request.urlopen(base + "circuits.json"))}
outlines = {o["code"]: o for o in json.load(urllib.request.urlopen(base + "outlines.json"))["outlines"]}

def along(points, lat, lon):
    """Metres from the start/finish line, along the outline, of the point of the outline closest to a position."""
    k = math.cos(math.radians(lat))
    best, travelled = (float("inf"), 0.0), 0.0
    for a, b in zip(points, points[1:] + points[:1]):
        ax, ay = (a[1] - lon) * 111320 * k, (a[0] - lat) * 111320
        bx, by = (b[1] - lon) * 111320 * k, (b[0] - lat) * 111320
        length = math.hypot(bx - ax, by - ay)
        t = max(0.0, min(1.0, -(ax * (bx - ax) + ay * (by - ay)) / length ** 2))
        best = min(best, (math.hypot(ax + t * (bx - ax), ay + t * (by - ay)), travelled + t * length))
        travelled += length
    return best[1]

outline = outlines["genk"]
for number, a, b in circuits["genk"]["segments"]:
    metres = along(outline["points"], (a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    print(f"line {number}: {round(metres) % outline['length']} m of {outline['length']}")
```

```
line 1: 1 m of 1304
line 2: 546 m of 1304
line 3: 889 m of 1304
```

The same function places a GPS position on the map of the track. To draw the map, project the points to a plane
(`x = (lon - lon0) * cos(lat0)`, `y = lat - lat0`) and close the path.

Show the credit of the header wherever an outline is shown, for example under the map:
`© OpenStreetMap contributors`, linked to <https://www.openstreetmap.org/copyright>.

To refresh a copy, download the file again and compare `generated`. The file is in every tagged version of the
repository as it was that day; it has no manifest of its own.

## Correcting an outline

The file is generated: do not edit it, changes would be lost at the next build.

- **The shape is wrong or missing**: correct the track in OpenStreetMap (the `ways` of the outline are the ways to
  look at; a track is one or several ways tagged `highway=raceway`, ideally one closed way for the main layout, with
  `oneway=yes` and pit lanes tagged `raceway=pitlane`). The next build picks it up.
- **A timing line or the box is wrong**: correct the circuit on lapviz.com, see [CONTRIBUTING.md](../CONTRIBUTING.md).
- **The rules chose the wrong loop**: open an issue with the code of the circuit.

## How it is built

```
python3 tools/outlines.py --dry-run --report report.md   # Build and report, write nothing
python3 tools/outlines.py                                # Build and write data/outlines.json
python3 tools/outlines.py --check                        # Check the published file
```

Plain Python 3 with the standard library. The ways come from the public Overpass API, without a key. Nothing is written
when the API cannot be read in full, when the result fails the checks (`--check`: licence notice, one outline per
circuit, closed lines inside the box of their circuit, lengths, a floor on the count, the layout of the file), or when
more than 10 outlines would disappear at once.

The file is built by a maintainer, not by the daily sync of the circuits. Between two builds, an outline whose circuit
was removed, or whose box or start/finish line moved away from it, is only a warning of `--check` (an error with
`--strict`): it never blocks the publication of the circuits, and it is put right at the next build.

## Licence

`data/outlines.json` is a database derived from OpenStreetMap. It is made available under the
[Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/) (ODbL); any rights in its individual
contents are licensed under the [Database Contents License 1.0](https://opendatacommons.org/licenses/dbcl/1-0/).
© OpenStreetMap contributors, <https://www.openstreetmap.org/copyright>.

What it means in practice (a summary, not legal advice; the licence is the reference):

- **Showing outlines** (a track map in an application, an image, a video): show the credit
  "© OpenStreetMap contributors". Your application, your code and your other data keep their own licences.
- **Publishing a database made from the outlines** (corrected, converted, merged with other shapes): it must be under
  the ODbL too, with the same credit.
- **Keep it apart from the circuits.** `data/circuits.json` is under CC BY 4.0, with no share-alike. Do not copy
  outlines into it, or into a file you publish under another licence than the ODbL.

The notice is also in [LICENSE-OUTLINES.md](../LICENSE-OUTLINES.md).
