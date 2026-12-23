# LapViz API: circuit endpoints

lapviz.com is the authoritative source of this dataset. Applications can read circuits from its API instead of, or
alongside, the files of this repository. This page documents only the endpoints that exist today (checked
2026-12-01). The full OpenAPI description is at <https://lapviz.com/swagger/v1/swagger.json> and can be explored at
<https://lapviz.com/swagger/index.html>. Developer information: <https://lapviz.com/developers>.

| | |
|---|---|
| Base URL | `https://lapviz.com` |
| Authentication | None for the endpoints below |
| Rate limit | Per IP address, currently 300 requests per minute. The limit can change: read the `RateLimit-Limit`, `RateLimit-Policy` (e.g. `300;w=60`) and `RateLimit-Remaining` response headers. Beyond it: HTTP 429; wait and retry. |
| Format | JSON, UTF-8. Coordinates are objects `{"latitude", "longitude", "altitude"}` in decimal degrees. |
| Licence of the data | Same as this repository: CC BY 4.0, attribution "Circuit data by LapViz.com — CC BY 4.0" |

Please send a descriptive `User-Agent` (your application name and a URL). For a complete copy of the dataset,
download [`data/circuits.json`](../data/circuits.json) rather than crawling the API.

## `GET /api/circuit/configurations`

The timing geometry of circuits around a position: what a lap timer needs.

| Parameter | Description |
|---|---|
| `lastUpdateDateTime` | Only circuits changed after this instant, ISO 8601 (`2000-01-01T00:00:00Z` for all). Send the time of your previous call to receive only what changed. |
| `lat`, `lon` | Centre of the search, decimal degrees. |
| `radius` | Kilometres, at most 200 (larger values are reduced to 200). |

Returns an array of circuit configurations. Circuits without a bounding box or a timing line are left out.
Provisional circuits (detected automatically and not checked yet, see `search`) are included; this dataset excludes them.

```bash
curl 'https://lapviz.com/api/circuit/configurations?lastUpdateDateTime=2000-01-01T00:00:00Z&lat=50.301&lon=4.6515&radius=1'
```

```json
[{
  "id": "circuits/mettet", "name": "Circuit Jules Tacheny Mettet", "location": "Mettet", "code": "mettet",
  "countryCode": "be", "type": 1, "useDirection": false, "sectorTimeout": 0, "zoom": 17, "test": false,
  "updated": "2026-10-28T17:46:12.433+00:00",
  "center": {"latitude": 50.301014, "longitude": 4.651518, "altitude": 0},
  "boundingBox": {"start": {"latitude": 50.302476, "longitude": 4.64633, "altitude": 0},
                  "end": {"latitude": 50.299552, "longitude": 4.656706, "altitude": 0}, "center": {…}, "lengthMeters": 805.46},
  "segments": [{"number": 1, "boundary": {"start": {"latitude": 50.301146, "longitude": 4.651559, "altitude": 0},
                                         "end": {"latitude": 50.301537, "longitude": 4.65134, "altitude": 0},
                                         "center": {…}, "lengthMeters": 46.17}}, …],
  "corners": [],
  "weatherForecastCode": null
}]
```

## `GET /api/circuit/search`

Circuits by name, code, venue or location. Paged.

| Parameter | Description |
|---|---|
| `text` | Words to look for; omitted for every circuit. |
| `p` | Page number, from 1. |
| `s` | Page size, 1 to 100 (default 20). |

Returns `{"totalRecords": n, "circuits": [...]}`. Each circuit has `id`, `code`, `venue` (name), `track` (layout,
may be null), `countryCode`, `location`, `latitude`, `longitude`, `zoom`, `test`, `provisional`, `sectors` (number of
timing lines) and a few display fields. No timing geometry: use `configurations` for that.

## `GET /api/circuit/nearby`

The 10 circuits closest to a position, nearest first: `lat`, `lon`, `radius` (km, at most 200). Same response shape
as `search`, with `totalRecords` = number of circuits within the radius.

## `GET /api/analysis/circuits/{code}`

One circuit by code, with its named corners and driving tips written by drivers. Anonymous calls are allowed; with
an API key it also returns the caller's best lap there. No timing geometry. The tips are user content and are not part
of this dataset.

## Mapping between the API and the dataset

| Dataset (`circuits.json`) | API (`configurations`) |
|---|---|
| `id` | `id` (identical) |
| `code` | `code` (identical) |
| `name`, `location` | `name`, `location` |
| `country` | `countryCode` |
| `type` omitted / `"Open"` | `type` `1` (Closed) / `2` (Open) |
| `useDirection` | `useDirection`: **see the difference below** |
| `sectorTimeout`, `zoom`, `test`, `updated` | same names |
| `center` `[lat, lon]` | `center` `{latitude, longitude}` |
| `box` `[[lat, lon], [lat, lon]]` | `boundingBox.start`, `boundingBox.end` |
| `segments[i]` `[number, [lat, lon], [lat, lon]]` | `segments[i].number`, `.boundary.start`, `.boundary.end` |
| `corners[i]` `[number, name, [lat, lon]]` | `corners[i].number`, `.name`, `.latitude`, `.longitude`; the API also returns `.description`, a guide of the corner that is not part of this dataset |
| `weather` | `weatherForecastCode` (deprecated, null) |

Differences to know when switching between the two:

- **Direction.** The API returns `useDirection: false` for every circuit. The dataset publishes `true`, because the
  lines are drawn in the direction of travel and checking it rejects false crossings (pit lane, spins). If you read
  the API, apply the direction rule of [DATA.md](DATA.md#timing-lines) anyway.
- **Provisional circuits** are in the API, not in the dataset.
- **Rejected geometry.** When lapviz.com holds a timing line that fails validation (longer than 150 m, or outside the
  box), the dataset keeps the last valid lines. The API returns what lapviz.com holds.
- **Removed circuits** leave the dataset at the next daily sync. The API stops returning them at once.

## What the API does not offer yet

These would make the API a full alternative to the files. They are not available today:

- a single request returning **every** circuit configuration (today: `configurations` is limited to a 200 km radius);
- lookup of one circuit's geometry by `code` or `id`;
- `useDirection` returned as the dataset publishes it;
- a manifest-like "dataset version" to test for changes without a position.
