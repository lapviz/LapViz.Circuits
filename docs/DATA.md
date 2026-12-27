# Data format

`data/circuits.json` is a UTF-8 JSON array (no BOM, LF line endings), one circuit per line. The JSON Schema is
[`schema/circuits.schema.json`](../schema/circuits.schema.json) (schema version in `data/manifest.json`).

```json
{"id":"circuits/mettet","name":"Circuit Jules Tacheny Mettet","location":"Mettet","code":"mettet","country":"be",
 "useDirection":true,"zoom":17,"updated":"2026-10-28T17:46:12.433+00:00","center":[50.301014,4.651518],
 "box":[[50.302476,4.64633],[50.299552,4.656706]],
 "segments":[[1,[50.301146,4.651559],[50.301537,4.65134]],[2,[50.300857,4.65046],[50.300616,4.650594]],[3,[50.300443,4.653965],[50.300161,4.654117]]]}
```

## Conventions

- **Coordinates** are `[latitude, longitude]` in decimal degrees, WGS 84. Note the order: GeoJSON uses
  `[longitude, latitude]`.
- **Optional fields are omitted** when they hold their default value (`type` Closed, `test` false, `sectorTimeout` 0).
- **Unknown fields must be ignored**: new optional fields can appear without a new major schema version.
- **The order of the array is stable**: existing circuits keep their position, new ones are appended. Bounding boxes
  can overlap (a karting track inside a larger circuit); the convention is to take the **first** circuit whose box
  contains the position.

## Fields

| Field | Required | Description |
|---|---|---|
| `id` | yes | Identifier on lapviz.com, e.g. `circuits/mettet`, `circuits/262-A`. Identical to the `id` of the LapViz API. Stable, never reused. |
| `code` | yes | Short identifier, unique in the dataset (compare case-insensitively), e.g. `mettet`, `100`. The usual lookup key. Stable. |
| `name` | yes | Name of the layout, as the circuit writes it. Not unique: a few layouts still share a name (to be renamed on lapviz.com). |
| `location` | | Town or locality. |
| `country` | | ISO 3166-1 alpha-2 code. **Compare case-insensitively**: both `gb` and `GB` occur. |
| `type` | | `Closed` (default, omitted): laps end on line 1. `Open`: a point-to-point stage that starts on line 1 and ends on the last line. |
| `useDirection` | | `true`: a crossing counts only in the direction of travel (see below). |
| `sectorTimeout` | | Seconds after which an unfinished sector is abandoned; 0 or omitted = none. |
| `zoom` | | Suggested web map zoom to show the whole circuit. |
| `test` | | `true` for test layouts. Most applications skip them. |
| `updated` | | Last change on lapviz.com, ISO 8601 with offset. |
| `center` | | `[lat, lon]` of the centre, for maps and distance searches. |
| `box` | yes | Bounding box, two opposite corners `[[lat, lon], [lat, lon]]` (in any order). A position inside it is on this circuit. |
| `segments` | yes | Timing lines `[number, [lat, lon], [lat, lon]]`, numbered `1..n`. |
| `corners` | | Corners `[number, name, [lat, lon]]` in the order driven (see below). Omitted when none is known, which is the case of most circuits. Since schema 1.1.0. |
| `weather` | | Deprecated and no longer filled. Use `center` with a weather service of your choice. |

## Timing lines

Line `1` is the start/finish line. Lines `2..n` are the sector lines in the order the vehicle crosses them, so a
circuit with lines 1, 2 and 3 has three sectors: 1→2, 2→3, 3→1. Lines are short (at most 150 m) and drawn across the
track.

A crossing is the intersection of the segment between two consecutive GPS positions with a timing line. Interpolate
the time along that segment for a precise crossing time.

**Direction (`useDirection: true`).** A crossing counts only when the vehicle moves toward the **left-hand side of
the line, looking from its first point to its second point**. Put another way, each line is drawn from the left edge
of the track to the right edge, as seen by a driver going the right way. With north up and east to the right, for a
line from `A` to `B` and a movement from `P` to `Q`:

```
cross = (B.lon - A.lon) * (Q.lat - P.lat) - (B.lat - A.lat) * (Q.lon - P.lon)
count the crossing when cross > 0
```

The sign does not change if you scale longitudes by `cos(latitude)`. This is the rule of the open source
[LapViz.Telemetry](https://github.com/lapviz/LapViz.Telemetry) library (`CrossingFilter.TowardApex`). It rejects
crossings in the wrong direction: a driver going back through the pit lane, a spin. When `useDirection` is false,
count crossings in both directions.

## Corners

```json
"corners":[[17,"T17",[29.2795498,-95.4250861]],[16,"T16",[29.2803398,-95.425026]],[15,"Gut Check",[29.2804492,-95.4237988]], …]
```

- The position is the **apex** of the corner, approximate: a few metres off is normal. Use it to name the corner a vehicle
  is in, not to time it.
- The array is in the **order driven**. The number is the one of the **venue's map**, so a layout driven the other way
  has the same corners with numbers going down, and a short layout can skip some. Do not use the number as an index.
- Numbers are unique within a circuit, from 1 to 99. The name is `T` and the number when the corner has no other name.
- A circuit without `corners` has corners that nobody has placed yet. Anyone can propose them, see
  [CONTRIBUTING.md](../CONTRIBUTING.md).

## Track outlines

The shape of the track is not in this file. Where it is known, it is in `data/outlines.json`, by circuit `code`, built
from OpenStreetMap and under another licence (ODbL): see [OUTLINES.md](OUTLINES.md).

## Relation to the LapViz API

The dataset and the API use the same identifiers (`id`, `code`) and the same geometry. The shapes differ: the API
returns objects (`{"latitude": …, "longitude": …}`, `boundingBox`, `segments[].boundary`), while the dataset is
compact (arrays). See [API.md](API.md) for the field-by-field mapping.
