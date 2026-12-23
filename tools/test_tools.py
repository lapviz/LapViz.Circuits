#!/usr/bin/env python3
"""Tests of tools/sync.py and tools/validate.py: python3 -m unittest discover -s tools -p "test_*.py"

Standard library only. No network: lapviz.com is replaced by fakes.
"""

import copy
import datetime
import json
import shutil
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import sync
import validate

ROOT = Path(__file__).resolve().parent.parent
PUBLISHED = json.loads((ROOT / "data" / "circuits.json").read_text(encoding="utf-8"))


def api_configuration(circuit):
    """The API shape of a published circuit (what /api/circuit/configurations returns)."""
    p = lambda point: {"latitude": point[0], "longitude": point[1], "altitude": 0}  # noqa: E731
    corners = [{"number": n, "name": name, "description": None, "latitude": a[0], "longitude": a[1]}
               for n, name, a in circuit.get("corners", [])]
    return {"corners": corners, "id": circuit["id"], "name": circuit["name"], "location": circuit.get("location"), "code": circuit["code"],
            "countryCode": circuit.get("country"), "type": 2 if circuit.get("type") == "Open" else 1,
            "useDirection": False, "zoom": circuit.get("zoom", 17), "test": circuit.get("test", False),
            "updated": circuit.get("updated"), "center": p(circuit["center"]),
            "boundingBox": {"start": p(circuit["box"][0]), "end": p(circuit["box"][1])},
            "segments": [{"number": n, "boundary": {"start": p(a), "end": p(b)}} for n, a, b in circuit["segments"]]}


def with_corners(circuit, *numbers):
    """The circuit with corners in the middle of its box."""
    (lat1, lon1), (lat2, lon2) = circuit["box"]
    middle = [round((lat1 + lat2) / 2, 6), round((lon1 + lon2) / 2, 6)]
    return dict(circuit, corners=[[n, f"T{n}", middle] for n in numbers])


class Validate(unittest.TestCase):
    def errors(self, circuits):
        return validate.validate(validate.canonical(circuits))[0]

    def test_published_dataset_is_valid(self):
        self.assertEqual([], self.errors(PUBLISHED))

    def test_rejects_duplicate_id_and_code(self):
        circuits = copy.deepcopy(PUBLISHED)
        circuits.append(dict(circuits[0]))
        self.assertTrue(any("same id or code" in e for e in self.errors(circuits)))
        circuits[-1] = dict(circuits[0], id="circuits/other", code=circuits[0]["code"].upper())
        self.assertTrue(any("same id or code" in e for e in self.errors(circuits)))

    def test_rejects_invalid_coordinates(self):
        for bad in ([91, 4.6], [50.3, 181], [0, 0], ["50", 4.6], [50.3]):
            circuits = copy.deepcopy(PUBLISHED)
            circuits[0]["center"] = bad
            self.assertTrue(self.errors(circuits), bad)

    def test_rejects_bad_geometry(self):
        circuits = copy.deepcopy(PUBLISHED)
        circuits[1]["segments"][0][2] = [circuits[1]["segments"][0][1][0] + 0.01, circuits[1]["segments"][0][1][1]]
        self.assertTrue(any("m long" in e for e in self.errors(circuits)))
        circuits = copy.deepcopy(PUBLISHED)
        circuits[1]["segments"] = []
        self.assertTrue(any("no timing line" in e for e in self.errors(circuits)))
        circuits = copy.deepcopy(PUBLISHED)
        circuits[1]["box"][1] = list(circuits[1]["box"][0])
        self.assertTrue(any("empty box" in e for e in self.errors(circuits)))
        circuits = copy.deepcopy(PUBLISHED)
        circuits[1]["center"] = list(circuits[1]["box"][0])
        self.assertTrue(any("corner of the box" in e for e in self.errors(circuits)))

    def test_checks_the_corners(self):
        good = with_corners(PUBLISHED[1], 3, 2, 1)  # A layout driven backwards: any order, each number once
        self.assertEqual([], self.errors([PUBLISHED[0], good] + PUBLISHED[2:]))
        first = good["corners"][0]
        for bad in ([], [first, first], [[0, "T0", first[2]]], [[1, " ", first[2]]], [[1, "T1", [first[2][0] + 1, first[2][1]]]],
                    [[1, "T1"]], "T1"):
            self.assertTrue(self.errors([PUBLISHED[0], dict(good, corners=bad)] + PUBLISHED[2:]), bad)

    def test_rejects_truncated_dataset_and_bad_json(self):
        self.assertTrue(any("floor" in e for e in self.errors(PUBLISHED[:10])))
        self.assertTrue(validate.validate(b"[{")[0])
        self.assertTrue(validate.validate(b'{"circuits": []}')[0])

    def test_rejects_non_canonical_layout(self):
        raw = json.dumps(PUBLISHED, indent=1).encode("utf-8")
        self.assertTrue(any("canonical" in e for e in validate.validate(raw)[0]))

    def test_checks_the_manifest(self):
        raw = validate.canonical(PUBLISHED)
        now = datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc)
        manifest = sync.manifest_for(raw, len(PUBLISHED), "2026.12.01", now)
        self.assertEqual([], validate.validate(raw, manifest)[0])
        self.assertTrue(validate.validate(raw, dict(manifest, sha256="0" * 64))[0])

    def test_duplicate_names_only_warn(self):
        circuits = copy.deepcopy(PUBLISHED)
        circuits[1]["name"] = circuits[0]["name"]
        errors, warnings, _ = validate.validate(validate.canonical(circuits))
        self.assertEqual([], errors)
        self.assertTrue(any("same name" in w for w in warnings))


class Merge(unittest.TestCase):
    def test_same_data_gives_identical_bytes(self):
        circuits, added, _ = sync.merge(PUBLISHED, [api_configuration(c) for c in PUBLISHED])
        self.assertEqual([], added)
        self.assertEqual(validate.canonical(PUBLISHED), validate.canonical(circuits))

    def test_keeps_order_appends_new_and_keeps_missing(self):
        configurations = [api_configuration(c) for c in PUBLISHED[1:]]
        new = api_configuration(dict(PUBLISHED[0], id="circuits/new", code="new-circuit", name="New Circuit"))
        circuits, added, notes = sync.merge(PUBLISHED, configurations + [new])
        self.assertEqual([c["code"] for c in PUBLISHED] + ["new-circuit"], [c["code"] for c in circuits])
        self.assertEqual(PUBLISHED[0], circuits[0])  # Not listed, but not known as deleted: kept
        self.assertTrue(any("not listed by lapviz.com, kept" in n for n in notes))
        self.assertEqual(1, len(added))

    def test_deleted_circuit_is_removed(self):
        configurations = [api_configuration(c) for c in PUBLISHED[2:]]
        circuits, _, notes = sync.merge(PUBLISHED, configurations, {PUBLISHED[0]["code"].lower()})
        self.assertEqual([c["code"] for c in PUBLISHED[1:]], [c["code"] for c in circuits])
        self.assertFalse(any(f"`{PUBLISHED[0]['code'].lower()}`" in n for n in notes))

    def test_inconsistent_lines_keep_the_published_ones(self):
        broken = api_configuration(PUBLISHED[0])
        broken["segments"][0]["boundary"]["end"]["latitude"] += 0.05  # About 5 km long
        circuits, _, notes = sync.merge(PUBLISHED, [broken])
        self.assertEqual(PUBLISHED[0]["segments"], circuits[0]["segments"])
        self.assertTrue(any("published lines kept" in n for n in notes))

    def test_new_circuit_with_inconsistent_lines_is_not_added(self):
        broken = api_configuration(dict(PUBLISHED[0], id="circuits/new", code="new-circuit"))
        broken["segments"][0]["boundary"]["end"]["latitude"] += 0.05
        circuits, _, _ = sync.merge(PUBLISHED, [broken])
        self.assertNotIn("new-circuit", [c["code"] for c in circuits])


class Corners(unittest.TestCase):
    def merge(self, published, configuration):
        circuits, _, notes = sync.merge([published], [configuration])
        return circuits[0].get("corners"), notes

    def setUp(self):
        self.plain = {k: v for k, v in PUBLISHED[0].items() if k != "corners"}
        self.cornered = with_corners(self.plain, 3, 2, 1)

    def test_corners_are_published_in_the_order_driven(self):
        corners, notes = self.merge(self.plain, api_configuration(self.cornered))
        self.assertEqual(self.cornered["corners"], corners)
        self.assertTrue(any("corners updated" in n for n in notes))

    def test_removed_corners_are_removed(self):
        self.assertIsNone(self.merge(self.cornered, api_configuration(self.plain))[0])

    def test_an_api_without_corners_keeps_the_published_ones(self):
        configuration = api_configuration(self.plain)
        del configuration["corners"]
        self.assertEqual((self.cornered["corners"], []), self.merge(self.cornered, configuration))

    def test_wrong_corners_never_block_the_publication(self):
        configuration = api_configuration(self.cornered)
        configuration["corners"][0]["latitude"] += 1
        corners, notes = self.merge(self.cornered, configuration)
        self.assertEqual(self.cornered["corners"], corners)
        self.assertTrue(any("published corners kept" in n for n in notes))
        corners, notes = self.merge(self.plain, configuration)
        self.assertIsNone(corners)
        self.assertTrue(any("corners not published" in n for n in notes))


class FindDeleted(unittest.TestCase):
    """The lookup by code of lapviz.com is replaced by a status per code (200 when not given)."""

    def find(self, statuses, listed):
        def lookup(url, attempts=3):
            status = statuses.get(url.rsplit("/", 1)[1].lower(), 200)
            if status != 200:
                raise urllib.error.HTTPError(url, status, "", None, None)
            return {}
        with mock.patch.object(sync, "get", lookup):
            return sync.find_deleted(PUBLISHED, [api_configuration(c) for c in listed])

    def setUp(self):
        self.codes = [c["code"].lower() for c in PUBLISHED]

    def test_only_unknown_codes_are_deleted(self):
        # 0: deleted; 1: hidden, still known; 2: lapviz.com fails on it
        self.assertEqual({self.codes[0]}, self.find({self.codes[0]: 404, self.codes[2]: 500}, PUBLISHED[3:]))

    def test_a_listed_circuit_is_never_looked_up(self):
        self.assertEqual(set(), self.find({code: 404 for code in self.codes}, PUBLISHED))

    def test_broken_lookup_deletes_nothing(self):
        self.assertEqual(set(), self.find({code: 404 for code in self.codes}, PUBLISHED[3:]))
        self.assertEqual(set(), self.find({code: 503 for code in self.codes}, PUBLISHED[3:]))


class Version(unittest.TestCase):
    def test_next_version(self):
        day = datetime.datetime(2026, 12, 1, 5, tzinfo=datetime.timezone.utc)
        self.assertEqual("2026.12.01", sync.next_version(None, day))
        self.assertEqual("2026.12.01", sync.next_version("2026.11.30.3", day))
        self.assertEqual("2026.12.01.2", sync.next_version("2026.12.01", day))
        self.assertEqual("2026.12.01.3", sync.next_version("2026.12.01.2", day))


class Run(unittest.TestCase):
    """sync.main on a copy of data/: a failure must leave the published files untouched."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        shutil.copy(ROOT / "data" / "circuits.json", self.folder / "circuits.json")
        shutil.copy(ROOT / "data" / "manifest.json", self.folder / "manifest.json")
        self.before = {name: (self.folder / name).read_bytes() for name in ("circuits.json", "manifest.json")}
        patches = [mock.patch.object(sync, "CIRCUITS", self.folder / "circuits.json"),
                   mock.patch.object(sync, "MANIFEST", self.folder / "manifest.json"),
                   mock.patch("sys.argv", ["sync.py"])]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(shutil.rmtree, self.folder)

    def run_with(self, fetch, deleted=()):
        known = lambda code: code.lower() not in deleted  # noqa: E731
        with mock.patch.object(sync, "fetch", fetch), mock.patch.object(sync, "exists", known):
            sync.main()

    def assert_unchanged(self):
        for name, data in self.before.items():
            self.assertEqual(data, (self.folder / name).read_bytes(), name)

    def test_api_down_keeps_the_dataset(self):
        def down():
            raise OSError("connection refused")
        with self.assertRaises(SystemExit):
            self.run_with(down)
        self.assert_unchanged()

    def test_partial_answer_keeps_the_dataset(self):
        with self.assertRaises(SystemExit):
            self.run_with(lambda: ([api_configuration(c) for c in PUBLISHED[:20]], []))
        self.assert_unchanged()

    def test_invalid_result_keeps_the_dataset(self):
        configurations = [api_configuration(c) for c in PUBLISHED]
        duplicate = api_configuration(dict(PUBLISHED[0], id="circuits/dup", code="dup"))
        duplicate["id"] = PUBLISHED[1]["id"]  # Same id as another circuit
        with self.assertRaises(SystemExit):
            self.run_with(lambda: (configurations + [duplicate], []))
        self.assert_unchanged()

    def test_no_change_writes_nothing(self):
        self.run_with(lambda: ([api_configuration(c) for c in PUBLISHED], []))
        self.assert_unchanged()

    def test_change_writes_data_and_matching_manifest(self):
        new = api_configuration(dict(PUBLISHED[0], id="circuits/new", code="new-circuit", name="New Circuit"))
        self.run_with(lambda: ([api_configuration(c) for c in PUBLISHED] + [new], []))
        raw = (self.folder / "circuits.json").read_bytes()
        manifest = json.loads((self.folder / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual([], validate.validate(raw, manifest)[0])
        self.assertEqual(len(PUBLISHED) + 1, manifest["circuitCount"])
        self.assertIn(manifest["datasetVersion"], manifest["url"])

    def run_without(self, count):
        """lapviz.com after the deletion of the first circuits."""
        self.run_with(lambda: ([api_configuration(c) for c in PUBLISHED[count:]], []),
                      {c["code"].lower() for c in PUBLISHED[:count]})

    def test_deleted_circuits_are_removed_and_reported(self):
        report = self.folder / "report.md"
        with mock.patch("sys.argv", ["sync.py", "--report", str(report)]):
            self.run_without(2)
        raw = (self.folder / "circuits.json").read_bytes()
        self.assertEqual(validate.canonical(PUBLISHED[2:]), raw)
        manifest = json.loads((self.folder / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual([], validate.validate(raw, manifest)[0])
        self.assertIn("### Removed circuits", report.read_text(encoding="utf-8"))
        self.assertIn(f"`{PUBLISHED[0]['code']}`", report.read_text(encoding="utf-8"))

    def test_too_many_deleted_circuits_keep_the_dataset(self):
        with self.assertRaises(SystemExit):
            self.run_without(sync.MAX_REMOVALS + 1)
        self.assert_unchanged()
        with mock.patch("sys.argv", ["sync.py", "--max-removals", str(sync.MAX_REMOVALS + 1)]):
            self.run_without(sync.MAX_REMOVALS + 1)
        self.assertEqual(len(PUBLISHED) - sync.MAX_REMOVALS - 1, len(json.loads((self.folder / "circuits.json").read_bytes())))


if __name__ == "__main__":
    unittest.main()
