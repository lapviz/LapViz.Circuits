# Attribution

The circuit data (`data/circuits.json` and its manifest) is licensed under the
[Creative Commons Attribution 4.0 International licence (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/).
You may use it for any purpose, commercial ones included, in open source or proprietary software, modify it and
redistribute it, as long as you give appropriate credit.

## Recommended attribution

> Circuit data by [LapViz.com](https://lapviz.com) — [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

Where links are possible, link "LapViz.com" to `https://lapviz.com` and "CC BY 4.0" to
`https://creativecommons.org/licenses/by/4.0/`. Where they are not, write the text in full:
`Circuit data by LapViz.com (https://lapviz.com), CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/)`.

If you **changed** the data (merged it with other sources, corrected lines, converted it), say so:

> Circuit data based on [LapViz.com](https://lapviz.com), modified — [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

CC BY 4.0 lets you give credit "in any reasonable manner based on the medium". The examples below are reasonable
ways. They are guidance, not extra conditions.

## Examples

**Mobile application.** In the About, Credits or Licences screen of the app, and in the store description if circuits
are a feature:

```
Circuit data by LapViz.com — CC BY 4.0
https://lapviz.com · https://creativecommons.org/licenses/by/4.0/
```

**Website or web application.** In the footer, or next to the circuit map or list:

```html
Circuit data by <a href="https://lapviz.com">LapViz.com</a> —
<a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>
```

**Desktop application.** In the About dialog or the third-party notices file shipped with the application, with the
same text as for mobile.

**Device with a small screen or no screen** (lap timer, dashboard). In the manual, the companion app or the product
web page.

**Redistributed dataset** (a converted file, a database export, a package that embeds the data). Keep the attribution
and the licence with the files, for example in a `README` or `NOTICE` next to them:

```
Circuit data by LapViz.com (https://lapviz.com), licensed under CC BY 4.0
(https://creativecommons.org/licenses/by/4.0/). Source: https://github.com/lapviz/LapViz.Circuits
Modified: converted to GeoJSON.   <- only if you changed it
```

**API or service** that serves the data to others: include the attribution in the documentation of the API, and pass
the obligation on to your users.

## What CC BY 4.0 does not require

- No share-alike: your own application, code and data stay under the licence you choose.
- No permission to ask and no fee.
- No endorsement: do not suggest that LapViz endorses your product (section 2(a)(6) of the licence).

## Track outlines

`data/outlines.json` is not under CC BY 4.0. It is derived from OpenStreetMap and licensed under the
[Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/) (ODbL). Wherever you show an outline, show:

> © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors

An application that shows circuits of this dataset on outlines gives both credits, for example:

```
Circuit data by LapViz.com — CC BY 4.0 · Track outlines © OpenStreetMap contributors
```

Unlike CC BY 4.0, the ODbL has a share-alike rule for databases: a database you publish from the outlines must be
under the ODbL too. It does not extend to your application or to the circuit data. See
[docs/OUTLINES.md](docs/OUTLINES.md#licence) and [LICENSE-OUTLINES.md](LICENSE-OUTLINES.md).

## Software

The scripts in `tools/` and the workflows in `.github/` are software, licensed under the MIT licence
([tools/LICENSE](tools/LICENSE)). The CC BY 4.0 licence applies to the data, not to them.
