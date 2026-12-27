# LapViz Circuits

**The open circuit database for motorsport.** Racing circuit layouts, timing lines and sectors, maintained by
[LapViz](https://lapviz.com) and its community. Free to use in any application, commercial ones included, under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

LapViz Circuits is an open, technology-independent database of motorsport circuits, track layouts, timing lines and
sectors. Build your own lap timer, telemetry analysis tool or motorsport platform on a shared, freely available
circuit database, instead of drawing every start line again.

- **One JSON file**, documented by a JSON Schema. No runtime, SDK or account needed: download it and read it in any
  language.
- **Ready for lap timing**: for every layout, a bounding box to detect the circuit from a GPS position, the
  start/finish line and sector lines, and the direction of travel. Some also have their corners, numbered and named.
- **Updated every day** from [lapviz.com](https://lapviz.com/circuits), where circuits are proposed, reviewed and
  corrected.
- **Track outlines**: for about six circuits in ten, the shape of the track as a closed line, to draw a track map. Built
  from OpenStreetMap, in a separate file under its own licence (ODbL).
- **Versioned**, with a small manifest (version, count, SHA-256) so that applications can refresh their copy safely
  and work offline.

[![Validate](https://github.com/lapviz/LapViz.Circuits/actions/workflows/validate.yaml/badge.svg)](https://github.com/lapviz/LapViz.Circuits/actions/workflows/validate.yaml)
[![Sync](https://github.com/lapviz/LapViz.Circuits/actions/workflows/sync.yaml/badge.svg)](https://github.com/lapviz/LapViz.Circuits/actions/workflows/sync.yaml)
[![Data: CC BY 4.0](https://img.shields.io/badge/data-CC%20BY%204.0-blue)](LICENSE)

## Coverage

260+ circuit layouts in 40 countries, from Formula 1 circuits to local karting tracks, with the most detail in
Western Europe (United Kingdom, France, Italy, Belgium, Spain…) and a growing number in the Americas, Asia and Oceania.
The exact figures of each version are in the manifest; browse the circuits on the
[lapviz.com circuit map](https://lapviz.com/circuits).

Each layout is one record: venues with several layouts (GP, national, karting) have several records.

## Download

| File | Latest | Description |
|---|---|---|
| Dataset | [`data/circuits.json`](https://raw.githubusercontent.com/lapviz/LapViz.Circuits/main/data/circuits.json) | All circuits, about 90 KB |
| Manifest | [`data/manifest.json`](https://raw.githubusercontent.com/lapviz/LapViz.Circuits/main/data/manifest.json) | Version, count, size and SHA-256 of the dataset |
| JSON Schema | [`schema/circuits.schema.json`](schema/circuits.schema.json) | Format of the dataset ([manifest schema](schema/manifest.schema.json)) |
| Track outlines | [`data/outlines.json`](https://raw.githubusercontent.com/lapviz/LapViz.Circuits/main/data/outlines.json) | Shape of the track of 185 circuits, about 356 KB. **ODbL 1.0**, © OpenStreetMap contributors ([format](docs/OUTLINES.md), [schema](schema/outlines.schema.json)) |

Every published version is a git tag and a [release](https://github.com/lapviz/LapViz.Circuits/releases), with a
permanent URL: `https://raw.githubusercontent.com/lapviz/LapViz.Circuits/<version>/data/circuits.json`.

## Data

```json
{"id":"circuits/mettet","name":"Circuit Jules Tacheny Mettet","location":"Mettet","code":"mettet","country":"be",
 "useDirection":true,"zoom":17,"updated":"2026-10-28T17:46:12.433+00:00","center":[50.301014,4.651518],
 "box":[[50.302476,4.64633],[50.299552,4.656706]],
 "segments":[[1,[50.301146,4.651559],[50.301537,4.65134]],[2,[50.300857,4.65046],[50.300616,4.650594]],[3,[50.300443,4.653965],[50.300161,4.654117]]]}
```

- `id` and `code`: stable identifiers, the same as on lapviz.com and in its API.
- `box`: if a GPS position is inside, the vehicle is on this circuit.
- `segments`: timing lines `[number, [lat, lon], [lat, lon]]`. Line 1 is start/finish, the others are sector lines.
- `corners`, on the circuits where they are known: `[number, name, [lat, lon]]`, in the order driven, with the numbers of
  the venue's map.
- Coordinates are `[latitude, longitude]`, WGS 84.

Every field, the timing-line conventions and the direction rule: **[docs/DATA.md](docs/DATA.md)**.

### Track outlines

`data/outlines.json` holds the shape of the track, for the circuits where OpenStreetMap gives one without doubt:

```json
{"code":"genk","length":1304,"oriented":true,"ways":[67660672],"points":[[50.988416,5.564389],[50.987966,5.565233],…]}
```

A closed line that starts on the start/finish line and follows the direction of travel, with the OpenStreetMap ways it
comes from. A circuit without outline is normal. Format, rules, limits and how to correct a shape:
**[docs/OUTLINES.md](docs/OUTLINES.md)**. This file is under the ODbL, not CC BY 4.0: see [Licence](#licence).

## Using it

Three supported ways, with the same identifiers, so you can move from one to another:

1. **Static file.** Ship `circuits.json` with your application. Works offline, nothing else to do.
2. **Automatic sync.** Check the manifest once a day, download a new version when there is one, verify its checksum,
   replace your copy atomically, and keep the last valid copy when offline.
3. **LapViz API.** Query [lapviz.com](https://lapviz.com) live for circuits around a position.

Strategy and examples in Python, JavaScript and C#: **[docs/INTEGRATION.md](docs/INTEGRATION.md)**. API endpoints, rate
limit and differences from the files: **[docs/API.md](docs/API.md)**.

Detect the circuit of a GPS position in Python, with nothing to install:

```python
import json, urllib.request

url = "https://raw.githubusercontent.com/lapviz/LapViz.Circuits/main/data/circuits.json"
circuits = json.load(urllib.request.urlopen(url))

def detect(lat, lon):
    for c in circuits:  # File order matters: the first box that contains the position wins
        (lat1, lon1), (lat2, lon2) = c["box"]
        if min(lat1, lat2) <= lat <= max(lat1, lat2) and min(lon1, lon2) <= lon <= max(lon1, lon2):
            return c

print(detect(50.3010, 4.6515)["name"])  # Circuit Jules Tacheny Mettet
```

In .NET, the open source [LapViz.Telemetry](https://github.com/lapviz/LapViz.Telemetry) library (MIT) reads this file
(`CircuitDataset.LoadFile`) and times laps, sectors and predictive deltas on it. It is one consumer among others: the
dataset depends on no library.

## Versions

| | Example | Changes when |
|---|---|---|
| Dataset version | `2026.12.01` | the data changes (publication date, UTC; `.2`, `.3`… for later publications that day) |
| Schema version | `1.1.0` | the format changes (major = incompatible) |
| Library versions | LapViz.Telemetry `2.x` | on their own cycle: a new circuit never needs a library release |

Releases are only published when the data changed.

## How it is published

```
lapviz.com (source of truth) ──daily──▶ tools/sync.py ──▶ tools/validate.py ──▶ commit + tag + release
   proposals, review, corrections        public API, no key    rules below           only when the data changed
```

Before anything is published, `tools/validate.py` checks that identifiers are unique, coordinates are valid, boxes are
not empty, every circuit has timing lines numbered 1..n that are at most 150 m long and lie in the box, the count did
not drop below a floor, and the manifest matches the file. If lapviz.com cannot be read or the result fails a check,
nothing is written and the last valid version stays published. A circuit whose new lines on lapviz.com are
inconsistent keeps its previous lines. A circuit deleted on lapviz.com is removed, see
[CONTRIBUTING.md](CONTRIBUTING.md#removing-a-circuit).

The sync and the checks are plain Python 3 with the standard library; run them yourself with
`python3 tools/sync.py --dry-run`.

The track outlines are built apart, from OpenStreetMap, by `tools/outlines.py`, with their own checks: a circuit gets
no outline rather than a doubtful one. See [docs/OUTLINES.md](docs/OUTLINES.md).

## Contributing

Circuits are proposed and corrected on lapviz.com, which keeps one reviewed source for everybody: draw a new circuit
at <https://lapviz.com/circuitsubmit> (no account needed). See [CONTRIBUTING.md](CONTRIBUTING.md) for corrections,
issues and changes to the tools and documentation.

## Licence

- **Circuit data** (`data/circuits.json`, `data/manifest.json`): [Creative Commons Attribution 4.0 International](LICENSE) (CC BY 4.0). Use it for anything,
  commercial and proprietary applications included, modify and redistribute it, with this attribution:

  > Circuit data by [LapViz.com](https://lapviz.com) — [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

  Examples for mobile, web, desktop applications and redistributed datasets: **[ATTRIBUTION.md](ATTRIBUTION.md)**.
- **Track outlines** (`data/outlines.json`): [Open Database License 1.0](LICENSE-OUTLINES.md) (ODbL), because they are
  derived from OpenStreetMap. Show "© OpenStreetMap contributors" wherever you show an outline; a database you publish
  from them must be under the ODbL too. The circuit data contains nothing from OpenStreetMap and is not affected. Details:
  [docs/OUTLINES.md](docs/OUTLINES.md#licence).
- **Software** (`tools/`, `.github/`): [MIT](tools/LICENSE).

The data was previously distributed inside the LapViz.Telemetry package (versions 1.x) under the MIT licence; copies
obtained that way keep the rights granted with them.

---

Maintained by [LapViz](https://lapviz.com), the lap timing and data analysis platform for karting, cars and motorbikes.
