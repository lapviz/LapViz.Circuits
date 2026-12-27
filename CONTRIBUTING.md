# Contributing

Thank you for helping to map the world's circuits.

## Circuits are edited on lapviz.com

[lapviz.com](https://lapviz.com) is the single source of this dataset. This repository is a published copy,
rewritten by the daily sync: a pull request that edits `data/circuits.json` would be overwritten the next day.
Instead:

- **Propose a new circuit or layout**: draw it at <https://lapviz.com/circuitsubmit>, no account needed. Each proposal
  is checked by a maintainer before publication.
- **Correct a circuit** (a timing line, a sector, a name, a place): open its page on
  [lapviz.com/circuits](https://lapviz.com/circuits) and propose the correction from the circuit editor
  (`https://lapviz.com/circuitsubmit?circuit=<code>`), or describe it
  in an [issue](https://github.com/lapviz/LapViz.Circuits/issues/new) with the circuit `code` and what is wrong.
- **Add or correct the corners** (position, number, name): on the page of the circuit, choose "Propose the corners"
  (`https://lapviz.com/circuitsubmit?circuit=<code>&tab=corners`), no account needed. Use the numbers of the venue's map.
- **Report a problem with the data** in general (wrong place, duplicate, closed circuit): open an issue.

Once accepted on lapviz.com, the change appears here with the next sync (every day, 03:17 UTC), in a new dataset
version.

The same steps, explained for drivers in English, French, Dutch, German, Italian and Spanish:
<https://lapviz.com/circuits/contribute>.

Proposals are subject to the [circuit proposal terms](https://lapviz.com/terms_en#circuit-proposals) of lapviz.com.
In short: draw the circuit yourself, from your own knowledge or GPS laps, or from sources whose terms allow it, and
never copy it from another application, database or map whose licence forbids it.

## What is welcome here

- Issues about the data, the format, the documentation or the sync.
- Pull requests on the documentation, the JSON Schema and the scripts in `tools/` (Python 3.8+, standard library only:
  keep it that way). Run `python3 -m unittest discover -s tools -p "test_*.py"` and `python3 tools/validate.py --manifest`
  before opening one.
- Links to projects that use the data: we are happy to list them.

## Removing a circuit

Delete it on lapviz.com (duplicate, mistake): the next sync removes it here and lists it in the release notes. A circuit
that is only hidden on lapviz.com, such as a closed one, stays in the dataset. Nothing is published when more than 5
circuits disappear at once: a maintainer checks the list in the log, then runs the sync workflow by hand with a higher
`max_removals`. Identifiers are never reused.

## Licences of contributions

By contributing to this repository, you agree that your contributions to the data are licensed under CC BY 4.0 and your
contributions to the software (`tools/`, `.github/`) under the MIT licence.
