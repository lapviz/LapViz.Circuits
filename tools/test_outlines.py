#!/usr/bin/env python3
"""Tests of tools/outlines.py. No network: python3 -m unittest discover -s tools -p "test_*.py"."""

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import outlines as tool  # noqa: E402

LAT, LON = 50.0, 4.0
K = math.cos(math.radians(LAT))


def at(x, y):
    """[lat, lon] of a point x metres east and y metres north of the test venue."""
    return [LAT + y / tool.METRES, LON + x / (tool.METRES * K)]


def ring_xy(i):
    """Node i (1..16) of the test track: an oval of 300 m by 200 m, about 800 m round, counter-clockwise."""
    angle = math.radians(22.5 * (i - 1))
    return 150 * math.cos(angle), 100 * math.sin(angle)


NODES = {i: ring_xy(i) for i in range(1, 17)}
NODES.update({100: (0, 0), 200: (-128, -38), 301: (300, -80), 302: (450, 0), 303: (300, 80)})


def way(nodes, **tags):
    return {"nodes": list(nodes), "points": [at(*NODES[n]) for n in nodes], "tags": tags}


RING = way(list(range(1, 17)) + [1])
HALVES = {"11": way(range(1, 10)), "12": way(list(range(9, 17)) + [1])}
SHORTCUT = way([5, 100, 13])  # Across the oval: a second layout, about 600 m
BYPASS = way([9, 200, 11])  # Cuts one corner: the same track without a chicane
PERIMETER = sum(math.dist(NODES[i], NODES[i % 16 + 1]) for i in range(1, 17))  # About 787 m


def line(i, j, number=1, outward=True):
    """A timing line across the edge between the nodes i and j, drawn from the inside of the oval outward."""
    (ax, ay), (bx, by) = NODES[i], NODES[j]
    mx, my = (ax + bx) / 2, (ay + by) / 2
    ends = [at(mx * 0.9, my * 0.9), at(mx * 1.1, my * 1.1)]
    return [number] + (ends if outward else ends[::-1])


def circuit(code="test", lines=None, box=(-200, -150, 200, 150), **more):
    west, south, east, north = box
    return dict({"code": code, "name": code, "center": at(0, 0), "box": [at(west, north), at(east, south)],
                 "useDirection": True, "segments": lines or [line(1, 2)]}, **more)


def near(point, node, metres=1.0):
    return tool.distance(point, at(*NODES[node])) <= metres


class OutlineTests(unittest.TestCase):
    def test_a_ring_is_the_outline_from_the_start_line_in_the_direction_of_travel(self):
        outline, how = tool.outline_of(circuit(), {"7": RING})
        self.assertEqual(how, "only")
        self.assertEqual(outline["code"], "test")
        self.assertEqual(outline["ways"], [7])
        self.assertTrue(outline["oriented"])
        self.assertAlmostEqual(outline["length"], PERIMETER, delta=2)
        self.assertEqual(len(outline["points"]), 17)  # The 16 nodes and the point on the line, not repeated at the end
        start = line(1, 2)
        self.assertLess(tool.distance(outline["points"][0], [(start[1][0] + start[2][0]) / 2, (start[1][1] + start[2][1]) / 2]), 1)
        # A line drawn from the inside outward counts counter-clockwise: node 2 comes first
        self.assertTrue(near(outline["points"][1], 2))
        self.assertTrue(near(outline["points"][-1], 1))

    def test_the_start_line_drawn_the_other_way_reverses_the_outline(self):
        outline, _ = tool.outline_of(circuit(lines=[line(1, 2, outward=False)]), {"7": RING})
        self.assertTrue(near(outline["points"][1], 1))
        self.assertTrue(near(outline["points"][-1], 2))

    def test_a_line_drawn_short_of_the_way_still_designates_it(self):
        (ax, ay), (bx, by) = NODES[1], NODES[2]
        mx, my = (ax + bx) / 2, (ay + by) / 2
        short = [1, at(mx * 0.88, my * 0.88), at(mx * 0.98, my * 0.98)]  # Ends 3 m inside the way, its middle 10 m
        outline, _ = tool.outline_of(circuit(lines=[short]), {"7": RING})
        self.assertIsNotNone(outline)
        far = [1, at(mx * 0.70, my * 0.70), at(mx * 0.90, my * 0.90)]  # Its middle is 29 m from the way
        self.assertEqual(tool.outline_of(circuit(lines=[far]), {"7": RING}), (None, "no raceway on the start/finish line"))

    def test_ways_end_to_end_are_stitched(self):
        outline, how = tool.outline_of(circuit(), HALVES)
        self.assertEqual((how, outline["ways"]), ("only", [11, 12]))
        self.assertAlmostEqual(outline["length"], PERIMETER, delta=2)

    def test_pit_lanes_and_surfaces_are_not_the_track(self):
        ways = {"7": RING, "8": way([5, 100, 13], raceway="pitlane"), "9": way([3, 100, 15], area="yes")}
        outline, how = tool.outline_of(circuit(), ways)
        self.assertEqual((how, outline["ways"]), ("only", [7]))

    def test_several_loops_the_one_drawn_as_a_single_way_is_chosen(self):
        outline, how = tool.outline_of(circuit(), {"7": RING, "8": SHORTCUT})
        self.assertEqual((how, outline["ways"]), ("way", [7]))
        self.assertAlmostEqual(outline["length"], PERIMETER, delta=2)

    def test_several_layouts_made_of_several_ways_leave_no_outline(self):
        outline, why = tool.outline_of(circuit(), dict(HALVES, **{"8": SHORTCUT}))
        self.assertIsNone(outline)
        self.assertIn("2 loops fit the timing lines", why)

    def test_a_sector_line_singles_out_the_loop(self):
        lines = [line(1, 2), line(7, 8, 2), line(10, 11, 3)]  # The shortcut misses the lines 2 and 3
        outline, how = tool.outline_of(circuit(lines=lines), dict(HALVES, **{"8": SHORTCUT}))
        self.assertEqual(how, "only")
        self.assertTrue(outline["oriented"])
        self.assertAlmostEqual(outline["length"], PERIMETER, delta=2)

    def test_a_chicane_and_its_bypass_are_one_track_the_longest_is_kept(self):
        outline, how = tool.outline_of(circuit(), dict(HALVES, **{"8": BYPASS}))
        self.assertEqual(how, "longest")
        self.assertAlmostEqual(outline["length"], PERIMETER, delta=2)

    def test_a_start_line_against_the_order_of_the_lines_leaves_the_direction_unknown(self):
        lines = [line(1, 2), line(10, 11, 2), line(7, 8, 3)]  # Counter-clockwise by line 1, clockwise by their order
        outline, _ = tool.outline_of(circuit(lines=lines), {"7": RING})
        self.assertNotIn("oriented", outline)

    def test_without_direction_rule_the_order_of_the_lines_then_the_one_way_give_the_direction(self):
        lines = [line(1, 2), line(10, 11, 2), line(7, 8, 3)]
        by_order, _ = tool.outline_of(circuit(lines=lines, useDirection=False), {"7": RING})
        self.assertTrue(by_order["oriented"])
        self.assertTrue(near(by_order["points"][1], 1))  # Clockwise
        one_way, _ = tool.outline_of(circuit(useDirection=False), {"7": way(list(range(1, 17)) + [1], oneway="yes")})
        self.assertTrue(one_way["oriented"])
        self.assertTrue(near(one_way["points"][1], 2))  # Along the way
        unknown, _ = tool.outline_of(circuit(useDirection=False), {"7": RING})
        self.assertNotIn("oriented", unknown)

    def test_a_loop_against_a_one_way_is_not_a_loop(self):
        head_on = {"11": way(range(1, 10), oneway="yes"), "12": way([1] + list(range(16, 8, -1)), oneway="yes")}
        outline, why = tool.outline_of(circuit(), head_on)
        self.assertIsNone(outline)
        self.assertEqual(why, "no loop passes on every timing line in order")
        # Run the other way round, a one-way track is still a loop
        reverse, _ = tool.outline_of(circuit(lines=[line(1, 2, outward=False)]), {"7": way(list(range(1, 17)) + [1], oneway="yes")})
        self.assertTrue(near(reverse["points"][1], 1))

    def test_a_loop_much_smaller_than_the_box_is_not_the_track(self):
        outline, why = tool.outline_of(circuit(box=(-1000, -800, 1000, 800)), {"7": RING})
        self.assertIsNone(outline)
        self.assertEqual(why, "the loop is much smaller than the box of the circuit")

    def test_a_loop_that_fills_the_box_better_is_another_layout(self):
        extension = way([2, 303, 302, 301, 16])
        outline, why = tool.outline_of(circuit(box=(-200, -150, 500, 150)), {"7": RING, "8": extension})
        self.assertIsNone(outline)
        self.assertEqual(why, "another loop fills the box of the circuit better")

    def test_a_loop_out_of_the_box_is_not_a_candidate(self):
        extension = way([2, 303, 302, 301, 16])  # Leaves the box: the ring is the only loop of this circuit
        outline, how = tool.outline_of(circuit(), {"7": RING, "8": extension})
        self.assertEqual((how, outline["ways"]), ("only", [7]))

    def test_no_raceway_or_none_on_the_line(self):
        self.assertEqual(tool.outline_of(circuit(), {}), (None, "no raceway in OpenStreetMap"))
        elsewhere = [1, at(0, 20), at(0, 40)]
        self.assertEqual(tool.outline_of(circuit(lines=[elsewhere]), {"7": RING}), (None, "no raceway on the start/finish line"))
        self.assertEqual(tool.outline_of(circuit(), {"7": way(range(1, 10))}), (None, "the raceway on the start/finish line is not a closed loop"))

    def test_two_raceways_under_one_line_leave_no_outline(self):
        (ax, ay), (bx, by) = NODES[1], NODES[2]
        mx, my = (ax + bx) / 2, (ay + by) / 2
        NODES.update({401: (ax * 1.12, ay * 1.12), 402: (bx * 1.12, by * 1.12)})
        beside = way([1, 401, 402, 2])  # A second track 17 m outside, joined to the first
        wide = [1, at(mx * 0.94, my * 0.94), at(mx * 1.18, my * 1.18)]  # Its middle is between the two
        outline, why = tool.outline_of(circuit(lines=[wide]), {"7": RING, "8": beside})
        self.assertIsNone(outline)
        self.assertIn("two raceways at the same distance", why)


class BuildTests(unittest.TestCase):
    def test_open_and_test_circuits_have_no_outline(self):
        circuits = [circuit("a"), circuit("b", type="Open"), circuit("c", test=True)]
        outlines, missing, chosen = tool.build(circuits, {"7": RING})
        self.assertEqual([o["code"] for o in outlines], ["a"])
        self.assertEqual((missing, chosen), ({}, {"a": "only"}))

    def test_layouts_that_share_a_start_line_cannot_be_told_apart(self):
        ways = {"7": RING, "8": SHORTCUT}
        outlines, missing, _ = tool.build([circuit("long"), circuit("short")], ways)
        self.assertEqual(outlines, [])
        self.assertIn("share the start/finish line (short)", missing["long"])
        # One loop only: both circuits are that loop
        outlines, missing, _ = tool.build([circuit("long"), circuit("short")], {"7": RING})
        self.assertEqual([o["code"] for o in outlines], ["long", "short"])

    def test_one_track_run_both_ways_is_two_circuits_with_the_same_shape(self):
        ways = {"7": RING, "8": SHORTCUT}
        both = [circuit("forward"), circuit("reverse", lines=[line(1, 2, outward=False)])]
        outlines, missing, _ = tool.build(both, ways)
        self.assertEqual(missing, {})
        forward, reverse = outlines
        self.assertEqual(forward["ways"], reverse["ways"])
        self.assertTrue(near(forward["points"][1], 2) and near(reverse["points"][1], 1))

    def test_report_names_the_reasons(self):
        circuits = [circuit("a"), circuit("b", box=(-1000, -800, 1000, 800))]
        outlines, missing, chosen = tool.build(circuits, {"7": RING})
        report = tool.report_of(circuits, outlines, missing, chosen, [], "2026-01-01T00:00:00Z")
        self.assertIn("1 outlines for 2 closed circuits", report)
        self.assertIn("| the loop is much smaller than the box of the circuit | 1: b |", report)


class OverpassTests(unittest.TestCase):
    ELEMENT = {"type": "way", "id": 7, "nodes": [1, 2, 3], "tags": {"highway": "raceway", "oneway": "yes"},
               "geometry": [{"lat": 50.0, "lon": 4.0}, {"lat": 50.001, "lon": 4.0}, {"lat": 50.001, "lon": 4.001}]}

    def test_ways_are_read_with_their_nodes(self):
        ways = tool.fetch([circuit()], ask=lambda query: {"elements": [self.ELEMENT, {"type": "node", "id": 1}]}, pause=0)
        self.assertEqual(ways, {"7": {"nodes": [1, 2, 3], "points": [[50.0, 4.0], [50.001, 4.0], [50.001, 4.001]],
                                      "tags": {"highway": "raceway", "oneway": "yes"}}})

    def test_the_query_asks_for_the_raceways_of_each_box(self):
        asked = []
        tool.fetch([circuit()], ask=lambda query: asked.append(query) or {"elements": []}, pause=0)
        self.assertIn('way["highway"="raceway"](%.6f,%.6f,%.6f,%.6f);' % tool.box_of(circuit()), asked[0])
        self.assertIn("(49.998653,", asked[0])  # South first: 150 m south of the venue
        self.assertIn("out body geom;", asked[0])

    def test_a_partial_or_failed_answer_is_an_error(self):
        with self.assertRaises(RuntimeError):
            tool.fetch([circuit()], ask=lambda query: {"elements": [self.ELEMENT], "remark": "runtime error: Query timed out"}, pause=0)
        with self.assertRaises(RuntimeError):
            tool.fetch([circuit()], ask=lambda query: {"error": "busy"}, pause=0)

        def down(query):
            raise OSError("no network")
        with self.assertRaises(OSError):
            tool.fetch([circuit()], ask=down, pause=0)

    def test_malformed_ways_are_ignored(self):
        for broken in ({"type": "way", "id": 1, "nodes": [1, 2], "geometry": [{"lat": 50, "lon": 4}]},
                       {"type": "way", "id": 1, "nodes": [1, 2], "geometry": [{"lat": 95, "lon": 4}, {"lat": 50, "lon": 4}]},
                       {"type": "way", "id": 1, "nodes": ["1", 2], "geometry": [{"lat": 50, "lon": 4}, {"lat": 50, "lon": 4}]},
                       {"type": "relation", "id": 1}, "way"):
            self.assertIsNone(tool.way_of(broken))


class FileTests(unittest.TestCase):
    def setUp(self):
        self.circuits = [circuit(f"c{i}") for i in range(tool.MIN_OUTLINES)]
        self.outlines, _, _ = tool.build(self.circuits, {"7": RING})
        self.generated = "2026-01-01T00:00:00Z"

    def errors(self, change=None, circuits=None, raw=None):
        outlines = json.loads(json.dumps(self.outlines))
        if change:
            change(outlines)
        return tool.check(raw or tool.canonical(self.generated, outlines), self.circuits if circuits is None else circuits, strict=True)[0]

    def test_what_the_tool_builds_is_valid_and_canonical(self):
        self.assertEqual(len(self.outlines), tool.MIN_OUTLINES)
        raw = tool.canonical(self.generated, self.outlines)
        errors, warnings, document = tool.check(raw, self.circuits)
        self.assertEqual((errors, warnings), ([], []))
        self.assertEqual(document["outlines"], self.outlines)
        self.assertEqual(document["license"], "ODbL-1.0")
        self.assertEqual(document["attribution"], "© OpenStreetMap contributors")
        self.assertEqual(raw.count(b"\n"), len(self.outlines) + 11)  # One outline per line, between the header and the end
        self.assertNotIn(b"\r", raw)

    def test_invalid_outlines_are_refused(self):
        def duplicate(outlines):
            outlines[1]["code"] = outlines[0]["code"]

        def repeated(outlines):
            outlines[0]["points"].append(outlines[0]["points"][0])

        def out_of_box(outlines):
            outlines[0]["points"][3] = [51.0, 4.0]

        def wrong_length(outlines):
            outlines[0]["length"] += 40

        def unknown_field(outlines):
            outlines[0]["width"] = 8

        def no_ways(outlines):
            outlines[0]["ways"] = []

        for change, expected in ((duplicate, "two outlines for the same circuit"), (repeated, "two points in a row are the same"),
                                 (out_of_box, "leaves the box of its circuit"), (wrong_length, "'length' is"),
                                 (unknown_field, "fields not in the schema: width"), (no_ways, "'ways' is not a list")):
            errors = self.errors(change)
            self.assertTrue(any(expected in e for e in errors), f"{expected!r} not in {errors[:3]}")

    def test_too_few_outlines_are_refused(self):
        self.assertTrue(any("fewer than the floor" in e for e in self.errors(lambda outlines: outlines.pop())))

    def test_the_licence_notice_cannot_be_dropped(self):
        raw = tool.canonical(self.generated, self.outlines).replace(b'"ODbL-1.0"', b'"CC-BY-4.0"')
        self.assertTrue(any("'license' is 'CC-BY-4.0'" in e for e in self.errors(raw=raw)))
        raw = tool.canonical(self.generated, self.outlines).replace("© OpenStreetMap contributors".encode("utf-8"), b"")
        self.assertTrue(any("'attribution'" in e for e in self.errors(raw=raw)))

    def test_another_layout_of_the_file_is_refused(self):
        document = json.loads(tool.canonical(self.generated, self.outlines))
        self.assertTrue(any("canonical layout" in e for e in self.errors(raw=json.dumps(document, indent=1).encode("utf-8"))))
        self.assertTrue(any("not valid UTF-8 JSON" in e for e in self.errors(raw=b"{")))

    def test_an_outline_that_no_longer_fits_its_circuit_warns_and_is_an_error_when_building(self):
        raw = tool.canonical(self.generated, self.outlines)
        moved = dict(self.circuits[1], segments=[line(9, 10)])  # The start/finish line went to the other end
        smaller = dict(self.circuits[2], box=[at(50, 150), at(200, -150)])  # 200 m of the track are now outside
        circuits = [moved, smaller] + self.circuits[3:]  # And the first circuit was removed
        errors, warnings, _ = tool.check(raw, circuits)
        self.assertEqual(errors, [])  # The daily publication of the circuits is never blocked by an outline
        self.assertEqual(len(warnings), 3)
        self.assertIn("#0 c0: no such circuit in the dataset", warnings[0])
        self.assertIn("#1 c1: does not start on the start/finish line", warnings[1])
        self.assertIn("#2 c2: leaves the box of its circuit", warnings[2])
        self.assertEqual(tool.check(raw, circuits, strict=True)[0], warnings)

    def test_publish_writes_only_a_valid_change(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "outlines.json"
            status, _ = tool.publish(self.circuits, self.outlines, target, dry_run=True)
            self.assertEqual((status, target.exists()), ("dry run", False))
            status, _ = tool.publish(self.circuits, self.outlines, target, generated=self.generated)
            self.assertEqual(status, "written")
            written = target.read_bytes()
            self.assertEqual(tool.check(written, self.circuits)[0], [])

            # Nothing changed: the file and its date stay
            self.assertEqual(tool.publish(self.circuits, self.outlines, target)[0], "unchanged")
            # Too many outlines gone at once, or an invalid result: refused
            status, lines = tool.publish(self.circuits, self.outlines[:-11], target, max_removals=200)
            self.assertEqual(status, "refused")  # Under the floor
            more = [circuit(f"d{i}") for i in range(20)]
            everything, _, _ = tool.build(self.circuits + more, {"7": RING})
            self.assertEqual(tool.publish(self.circuits + more, everything, target, generated=self.generated)[0], "written")
            status, lines = tool.publish(self.circuits + more, everything[:-11], target)
            self.assertEqual(status, "refused")
            self.assertTrue(any("11 outlines would disappear" in line for line in lines))
            self.assertEqual(tool.published(target), everything)
            self.assertEqual(tool.publish(self.circuits + more, everything[:-11], target, max_removals=11)[0], "written")


class PublishedFileTests(unittest.TestCase):
    """The published file, as the validation workflow checks it."""

    def test_published_outlines_are_valid(self):
        circuits = json.loads(tool.CIRCUITS.read_text(encoding="utf-8"))
        # Not strict: the circuits are published every day, the outlines are not built every day
        errors, _, document = tool.check(tool.OUTLINES.read_bytes(), circuits)
        self.assertEqual(errors, [])
        self.assertGreaterEqual(len(document["outlines"]), tool.MIN_OUTLINES)

    def test_published_outlines_carry_their_licence(self):
        document = json.loads(tool.OUTLINES.read_text(encoding="utf-8"))
        self.assertEqual((document["license"], document["attribution"]), ("ODbL-1.0", "© OpenStreetMap contributors"))
        schema = json.loads((tool.ROOT / "schema" / "outlines.schema.json").read_text(encoding="utf-8"))
        self.assertEqual(schema["properties"]["license"]["const"], document["license"])
        self.assertEqual(schema["properties"]["schemaVersion"]["pattern"][:3], "^" + document["schemaVersion"][:1] + "\\")


if __name__ == "__main__":
    unittest.main()
