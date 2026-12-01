# Using the dataset in an application

Three ways to consume LapViz circuit data. All of them use the same circuit identifiers (`id` and `code`), so an
application can start with one and move to another without changing how it stores circuits.

| | A. Static file | B. Automatic sync | C. LapViz API |
|---|---|---|---|
| Works offline | yes | yes (last copy) | no |
| Stays current | at each release of your app | daily | live |
| Network | none at run time | two small GETs per check | one GET per query |
| Best for | embedded devices, simple tools | mobile and desktop lap timers | web services, search |

Whatever the method: show the attribution (see [ATTRIBUTION.md](../ATTRIBUTION.md)).

## URLs

| File | URL |
|---|---|
| Manifest (latest) | `https://raw.githubusercontent.com/lapviz/LapViz.Circuits/main/data/manifest.json` |
| Dataset (latest) | `https://raw.githubusercontent.com/lapviz/LapViz.Circuits/main/data/circuits.json` |
| Dataset (one version, immutable) | `https://raw.githubusercontent.com/lapviz/LapViz.Circuits/<datasetVersion>/data/circuits.json` |
| JSON Schema | `https://raw.githubusercontent.com/lapviz/LapViz.Circuits/main/schema/circuits.schema.json` |

`raw.githubusercontent.com` is served by a CDN, needs no authentication and sends `ETag` headers. The manifest's `url`
field always points to the immutable URL of the version it describes: download that one, not the "latest" URL, so
that the file you get matches the manifest's checksum even if a new version is published meanwhile.

## Versions

Three version numbers evolve independently:

| Version | Where | Changes when |
|---|---|---|
| **Dataset version**, e.g. `2026.12.01` | `datasetVersion` in the manifest, and a git tag | the data changes (at most a few times a day). `YYYY.MM.DD` of the publication day in UTC, then `YYYY.MM.DD.2`, `.3`… |
| **Schema version**, e.g. `1.0.0` | `schemaVersion` in the manifest | the format changes. Minor: new optional fields, which old readers ignore. Major: a change old readers cannot handle. |
| **Library version** | the NuGet package of [LapViz.Telemetry](https://github.com/lapviz/LapViz.Telemetry) or any other reader | its own release cycle. A dataset update never requires a library release. |

Accept any dataset whose `schemaVersion` has the major version your code was written for; refuse a new major version
and keep your current copy.

## A. Static file

Download `data/circuits.json` (or a tagged version for reproducible builds) and ship it with your application, as an
asset or resource. Read it at start-up. Nothing else is needed. Record the `datasetVersion` you shipped, so that
method B can take over later.

## B. Automatic synchronisation

Recommended strategy:

1. **Ship a copy** with the application (method A) so that it works on first start without network.
2. **Check the manifest** at most once a day, and only when the network is available: `GET` the manifest URL (about
   1 KB). Send `If-None-Match` with the `ETag` of your previous response: a `304` means nothing changed.
3. **Compare** its `datasetVersion` with the version of your copy. Equal: stop.
4. **Check compatibility**: if the major `schemaVersion` is not the one you support, stop and keep your copy.
5. **Download** the file at the manifest's `url` to a temporary file.
6. **Verify** the downloaded bytes: size equals `size`, SHA-256 equals `sha256`, the JSON parses, it has
   `circuitCount` circuits. Any difference: delete the temporary file and keep your copy.
7. **Replace atomically**: rename the temporary file over the current one (same directory, so the rename is atomic),
   then save the manifest next to it. A crash at any point leaves either the old or the new copy, never half a file.
8. **On any error** (no network, timeout, HTTP error, bad checksum), keep using the last valid copy and try again at
   the next check. Never delete the current copy before a new one is verified.

### Python (standard library)

```python
import hashlib, json, os, tempfile, urllib.request
from pathlib import Path

MANIFEST = "https://raw.githubusercontent.com/lapviz/LapViz.Circuits/main/data/manifest.json"
SUPPORTED_SCHEMA_MAJOR = 1

def get(url):
    request = urllib.request.Request(url, headers={"User-Agent": "MyLapTimer/1.0 (+https://example.com)"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()

def sync(folder: Path) -> list:
    """Updates folder/circuits.json if a new version exists; always returns the circuits of the last valid copy."""
    data, local = folder / "circuits.json", folder / "manifest.json"
    try:
        manifest = json.loads(get(MANIFEST))
        current = json.loads(local.read_text("utf-8")) if local.exists() else {}
        if (manifest["datasetVersion"] != current.get("datasetVersion")
                and int(manifest["schemaVersion"].split(".")[0]) == SUPPORTED_SCHEMA_MAJOR):
            raw = get(manifest["url"])
            if len(raw) != manifest["size"] or hashlib.sha256(raw).hexdigest() != manifest["sha256"]:
                raise ValueError("checksum mismatch")
            if len(json.loads(raw)) != manifest["circuitCount"]:
                raise ValueError("unexpected circuit count")
            fd, tmp = tempfile.mkstemp(dir=folder)
            with os.fdopen(fd, "wb") as f:
                f.write(raw)
            os.replace(tmp, data)  # Atomic: the old copy stays until the new one is complete
            local.write_text(json.dumps(manifest), "utf-8")
    except Exception as e:  # Offline, HTTP error, bad file: keep the last valid copy
        print(f"circuits not updated: {e}")
    return json.loads(data.read_text("utf-8"))
```

### JavaScript (browser or Node.js 18+)

```js
const MANIFEST = "https://raw.githubusercontent.com/lapviz/LapViz.Circuits/main/data/manifest.json";

async function sha256Hex(buffer) {
  const digest = await crypto.subtle.digest("SHA-256", buffer);
  return [...new Uint8Array(digest)].map(b => b.toString(16).padStart(2, "0")).join("");
}

// `store` is your persistence: localStorage, IndexedDB, a file... Returns the circuits of the last valid copy.
async function syncCircuits(store) {
  try {
    const manifest = await (await fetch(MANIFEST)).json();
    if (manifest.datasetVersion !== store.get("datasetVersion") && manifest.schemaVersion.startsWith("1.")) {
      const response = await fetch(manifest.url);
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const buffer = await response.arrayBuffer();
      if (buffer.byteLength !== manifest.size || await sha256Hex(buffer) !== manifest.sha256)
        throw new Error("checksum mismatch");
      const text = new TextDecoder().decode(buffer);
      if (JSON.parse(text).length !== manifest.circuitCount) throw new Error("unexpected circuit count");
      store.set("circuits", text);            // Write the data first...
      store.set("datasetVersion", manifest.datasetVersion); // ...then the version that describes it
    }
  } catch (e) {
    console.warn("circuits not updated:", e); // Offline or bad file: keep the last valid copy
  }
  return JSON.parse(store.get("circuits") ?? "[]");
}

// Which circuit is this GPS position on? The first box that contains it.
function detect(circuits, lat, lon) {
  return circuits.find(c => {
    const [[lat1, lon1], [lat2, lon2]] = c.box;
    return lat >= Math.min(lat1, lat2) && lat <= Math.max(lat1, lat2)
        && lon >= Math.min(lon1, lon2) && lon <= Math.max(lon1, lon2);
  });
}
```

### C# (.NET)

Any JSON library reads the file. The open source [LapViz.Telemetry](https://github.com/lapviz/LapViz.Telemetry)
library (MIT, NuGet `LapViz.Telemetry` 2.0 or later) reads it into circuit objects and times laps with them. It does
no network access: the application downloads the file, with the strategy above.

```csharp
using LapViz.Telemetry.Services;

var circuits = CircuitDataset.LoadFile("circuits.json");      // or CircuitDataset.Load(stream)
var service = new StaticCircuitService(circuits);
var circuit = await service.GetByCode("mettet");
```

Download and verification in C#, with `HttpClient` and `SHA256.HashData`, follow the Python example step by step:
download to a temporary file in the same folder, compare size and hash with the manifest, then `File.Move(temp, path,
overwrite: true)`.

## C. LapViz API

Read circuits live from lapviz.com, for example to look up circuits near a position. See [API.md](API.md) for the
endpoints, the rate limit and the differences from the dataset. Combining B and C works well: the dataset for offline
detection and timing, the API for the rare circuit created on lapviz.com since the last sync.
