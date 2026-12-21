"""The gate's output sink (`gate.Output`) and what is read from a cut output: the fast path gives the text the line-by-line walk gave, a flood of id
lines is bounded and read as "more than once", and a value read from the lines of the whole output is never a silently smaller one."""
from __future__ import annotations

import random
import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_factory as tf  # noqa: E402
from factory import gate, mutate, mutation_tool, stacks  # noqa: E402

REPO = Path(__file__).resolve().parent.parent


class RefOutput:
    """The line-by-line sink, as `gate.Output` was before the fast path: every chunk is walked line by line. The reference of the differential test."""

    def __init__(self) -> None:
        self.head, self.tail, self.total = bytearray(), bytearray(), 0
        self.ids: list[tuple[int, bytes]] = []
        self.kept = 0
        self.over = 0
        self.at, self.line, self.skip = 0, bytearray(), False

    def __call__(self, chunk: bytes) -> None:
        room = max(gate.OUTPUT_HEAD - len(self.head), 0)
        self.head += chunk[:room]
        self.tail += chunk[room:]
        if len(self.tail) > 2 * gate.OUTPUT_TAIL:
            del self.tail[:len(self.tail) - gate.OUTPUT_TAIL]
        base, pos = self.total, 0
        self.total += len(chunk)
        while pos < len(chunk):
            nl = chunk.find(b"\n", pos)
            end = len(chunk) if nl < 0 else nl + 1
            self._feed(chunk[pos:end], base + pos, nl >= 0)
            pos = end

    def _feed(self, piece: bytes, at: int, whole: bool) -> None:
        if not self.line and not self.skip:
            self.at = at
        if not self.skip:
            self.line += piece
            n = len(gate.IDS_MARK)
            if len(self.line) > gate.MAX_IDS_LINE + n + 1 or (len(self.line) >= n and not self.line.startswith(gate.IDS_MARK)) \
                    or (len(self.line) < n and not gate.IDS_MARK.startswith(bytes(self.line))):
                if self.line.startswith(gate.IDS_MARK) and self.at + len(self.line) > gate.OUTPUT_HEAD:
                    self.over += 1
                self.skip, self.line = True, bytearray()
        if whole:
            self._end()

    def _end(self) -> None:
        if not self.skip and self.line.startswith(gate.IDS_MARK) and self.at + len(self.line) > gate.OUTPUT_HEAD:
            if len(self.ids) < gate.IDS_LINES_KEPT and self.kept + len(self.line) <= gate.IDS_KEPT:
                self.ids.append((self.at, bytes(self.line)))
                self.kept += len(self.line)
            else:
                self.over += 1
        self.line, self.skip = bytearray(), False

    text = gate.Output.text


def small_caps(head=100, tail=100, **more):
    """Patches that make a cut easy to reach."""
    pairs = {"OUTPUT_HEAD": head, "OUTPUT_TAIL": tail, **more}
    stack = [mock.patch.object(gate, k, v) for k, v in pairs.items()]
    return _All(stack)


class _All:
    def __init__(self, patches):
        self.patches = patches

    def __enter__(self):
        for p in self.patches:
            p.start()

    def __exit__(self, *a):
        for p in reversed(self.patches):
            p.stop()


def printed(*parts: bytes | str, sink=None) -> str:
    s = sink or gate.Output()
    for p in parts:
        s(p if isinstance(p, bytes) else p.encode())
    return s.text()


def cut_text(middle_lines: int = 200, before: str = "start\n", after: str = "", head=60, tail=300, line="noise {i:04d}\n") -> str:
    with small_caps(head, tail):
        return printed(before, "".join(line.format(i=i) for i in range(middle_lines)), after)


class TheDifferentialTest(unittest.TestCase):
    """The fast path of `gate.Output` against the sink that walks every chunk line by line: the same text for the same bytes, however they are split."""

    PIECES = [b"", b"\n", b"\r\n", b"\r", b"plain line", b"x" * 70, "é€ multibyte".encode(), b"FACTORY-TE", b"FACTORY-TEST-IDSX nope", b"FACTORY-TEST-IDS",
              b"mid FACTORY-TEST-IDS line", b" FACTORY-TEST-IDS v1 indented"]

    def stream(self, rnd: random.Random) -> bytes:
        out = bytearray()
        for _ in range(rnd.randint(1, 40)):
            kind = rnd.random()
            if kind < 0.25:
                out += b"FACTORY-TEST-IDS v1 " + bytes(rnd.choice(b"ABCDEFabcdef0123") for _ in range(rnd.randint(0, 60)))
            else:
                out += rnd.choice(self.PIECES)
            if rnd.random() < 0.8:
                out += rnd.choice([b"\n", b"\n", b"\r\n"])
        return bytes(out)

    def split(self, rnd: random.Random, data: bytes) -> list[bytes]:
        cuts = sorted(rnd.sample(range(len(data) + 1), min(len(data) + 1, rnd.choice([0, 1, 2, 5, 12, 40, 200])))) if data else []
        edges = [0, *cuts, len(data)]
        return [data[a:b] for a, b in zip(edges, edges[1:], strict=False)]

    def test_the_text_is_the_same_as_the_line_by_line_walk_for_many_streams(self):
        rnd = random.Random(20260721)
        cut = 0
        for case in range(400):
            data = self.stream(rnd)
            chunks = self.split(rnd, data)
            head, tail = rnd.choice([(20, 30), (40, 60), (100, 100), (7, 50)])
            with small_caps(head, tail, IDS_LINES_KEPT=rnd.choice([2, 3, 8]), IDS_KEPT=rnd.choice([100, 100000]), MAX_IDS_LINE=rnd.choice([40, 8 * 1024 * 1024])):
                new, ref = gate.Output(), RefOutput()
                for c in chunks:
                    new(c)
                    ref(c)
                got, want = new.text(), ref.text()
            self.assertEqual(got, want, f"case {case}: {chunks!r}")
            self.assertEqual((new.ids, new.over, new.total), (ref.ids, ref.over, ref.total), f"case {case}")
            cut += gate.cut_bytes(want) > 0
        self.assertGreater(cut, 100)   # the test does reach the cut, the id lines kept from it and the ones that were not

    def test_a_mark_split_across_chunks_at_every_point_is_the_same_as_whole(self):
        line = b"FACTORY-TEST-IDS v1 " + b"Q" * 30 + b"\n"
        data = b"a\n" * 30 + line + b"b\n" * 30
        with small_caps(20, 20):
            whole = printed(data)
            for i in range(1, len(data)):
                self.assertEqual(printed(data[:i], data[i:]), whole, i)
            self.assertEqual(printed(*[bytes([b]) for b in data]), whole)
        self.assertEqual(whole.count("FACTORY-TEST-IDS"), 1)

    def test_twenty_mebibytes_of_two_byte_lines_are_taken_fast(self):
        chunk = b"y\n" * 32768
        s = gate.Output()
        started = time.perf_counter()
        for _ in range(320):
            s(chunk)
        took = time.perf_counter() - started
        self.assertLess(took, 2.0)   # the line-by-line walk took 4.5 s for 20 MiB (5 MiB/s); this takes about a hundredth of a second
        self.assertIn("output cut", s.text())


class TheCutIdLines(unittest.TestCase):
    def test_a_first_line_longer_than_the_head_that_is_an_id_line_is_in_the_text_once(self):
        ids = "FACTORY-TEST-IDS v1 " + "Q" * 150 + "\n"
        text = cut_text(60, before=ids, head=100, tail=200)
        self.assertEqual(text.count("FACTORY-TEST-IDS"), 1)
        self.assertEqual(len(re.findall(r"^FACTORY-TEST-IDS v1 (\S+)$", text, flags=re.M)), 1)
        self.assertTrue(text.startswith("[factory] output cut:"))   # nothing of the line is in the head part, so no blank line and no half line

    def test_a_first_line_longer_than_the_head_that_is_not_an_id_line_leaves_nothing_of_it(self):
        text = cut_text(60, before="W" * 150 + "\n", head=100, tail=200)
        self.assertNotIn("W", text)
        self.assertTrue(text.startswith("[factory] output cut:"))
        self.assertGreater(gate.cut_bytes(text), 150)   # what was left out counts the whole line

    def test_a_flood_of_id_lines_in_the_middle_is_bounded_and_read_as_more_than_once(self):
        with small_caps(20, 50):
            s = gate.Output()
            s(b"head\n")
            for _ in range(500):
                s(b"FACTORY-TEST-IDS v1 AAAA\n")
            s(b"tail line\n" * 8)
            text = s.text()
        self.assertLessEqual(len(s.ids), gate.IDS_LINES_KEPT)
        self.assertLessEqual(s.kept, gate.IDS_KEPT)
        self.assertLess(len(text), 600)
        ids = stacks.Ids(r"^FACTORY-TEST-IDS v1 (\S+)$")
        got = gate.parse_ids(text, ids)
        self.assertIsNone(got.passed)
        self.assertEqual(got.problem, f"more than {gate.IDS_LINES_KEPT} lines begin with FACTORY-TEST-IDS: the stage must print it exactly once")
        self.assertIn(f"{500 - gate.IDS_LINES_KEPT} not kept", text)

    def test_a_flood_that_keeps_one_line_is_still_not_read_as_one(self):
        with small_caps(20, 50), mock.patch.object(gate, "IDS_LINES_KEPT", 1):
            s = gate.Output()
            s(b"head\n")
            for _ in range(5):
                s(b"FACTORY-TEST-IDS v1 AAAA\n")
            s(b"tail line\n" * 8)
            text = s.text()
        self.assertEqual(len(re.findall(r"^FACTORY-TEST-IDS v1 (\S+)$", text, flags=re.M)), 1)   # one line of them is in the text ...
        self.assertTrue(gate.parse_ids(text, stacks.Ids(r"^FACTORY-TEST-IDS v1 (\S+)$")).problem.startswith("more than 1 lines"))   # ... and it is not "once"

    def test_one_id_line_in_the_middle_is_still_kept_and_read(self):
        import base64
        import json
        import zlib
        payload = base64.b64encode(zlib.compress(json.dumps({"passed": {"a::t": 1}, "failed": []}).encode())).decode()
        with small_caps(60, 100):
            s = gate.Output()
            s(b"start\n")
            for i in range(100):
                s(f"noise {i:04d}\n".encode())
                if i == 40:
                    s(f"FACTORY-TEST-IDS v1 {payload}\n".encode())
            s(b"the end\n")
            text = s.text()
        got = gate.parse_ids(text, stacks.Ids(r"^FACTORY-TEST-IDS v1 (\S+)$"))
        self.assertEqual((got.problem, got.passed), ("", {"a::t": 1}))
        self.assertIn("output cut", text)


class TheCutLine(unittest.TestCase):
    def test_cut_bytes_reads_the_line_the_sink_writes(self):
        self.assertEqual(gate.cut_bytes("ok\n"), 0)
        self.assertEqual(gate.cut_bytes(gate.OUTPUT_CUT.format(n=1234)), 1234)
        text = cut_text(100)
        self.assertEqual(gate.cut_bytes(text), int(re.search(r"output cut: (\d+) bytes", text).group(1)))
        self.assertGreater(gate.cut_bytes(text), 0)
        self.assertEqual(gate.cut_bytes("an [factory] output cut: 5 bytes omitted in a line"), 0)   # a line of its own, not a part of one

    def test_the_reason_names_the_cut(self):
        self.assertEqual(gate.cut_reason("fine\n", "x"), "")
        why = gate.cut_reason(cut_text(100), "the tests cannot be counted")
        self.assertIn("the output was cut (", why)
        self.assertIn("bytes left out): the tests cannot be counted", why)


class TheLastCutLineCounts(unittest.TestCase):
    """A build can print a line that looks like the cut line; the real one stands where the tail begins, and the last one is the one that counts."""
    FORGED = gate.OUTPUT_CUT.format(n=5)
    REAL = gate.OUTPUT_CUT.format(n=999)

    def test_a_forged_line_in_the_head_does_not_move_the_cut_before_a_count_line(self):
        text = self.FORGED + "head\nRan 3 tests in 0.1s\n" + self.REAL + "tail\n"
        self.assertEqual(gate.cut_bytes(text), 999)
        hits = list(re.finditer(r"^Ran (\d+) tests", text, re.MULTILINE))
        self.assertFalse(gate.read_ok(text, "^Ran (\\d+) tests", hits))   # printed before the real cut: not read
        self.assertIsNone(gate.count_tests(text, None))

    def test_a_single_real_cut_with_one_anchored_line_after_it_is_still_read(self):
        text = "head\n" + self.REAL + "tail\nRan 7 tests in 0.1s\n"
        hits = list(re.finditer(r"^Ran (\d+) tests", text, re.MULTILINE))
        self.assertTrue(gate.read_ok(text, "^Ran (\\d+) tests", hits))
        self.assertEqual(gate.count_tests(text, None), 7)

    def test_a_forged_line_in_the_tail_only_makes_the_read_stricter(self):
        text = "head\n" + self.REAL + "Ran 7 tests in 0.1s\n" + self.FORGED
        self.assertEqual(gate.cut_bytes(text), 5)
        self.assertIsNone(gate.count_tests(text, None))


class TheCountPatternWhoseGroupDidNotTakePart(unittest.TestCase):
    def test_a_group_that_did_not_take_part_is_an_error_not_a_type_error(self):
        with self.assertRaises(ValueError):
            gate.count_tests("ok\n", r"(?:(\d+) passed|ok)")
        self.assertEqual(gate.count_tests("3 passed\n", r"(?:(\d+) passed|ok)"), 3)


class TheCountsOfACutOutput(unittest.TestCase):
    def go_lines(self, n=100):
        return "".join(f"--- PASS: Test{i} (0.00s)\n" for i in range(n))

    def test_a_line_for_each_test_is_counted_when_the_output_is_whole_and_not_when_it_was_cut(self):
        self.assertEqual(gate.count_tests(self.go_lines(100), None), 100)
        with small_caps(100, 200):
            text = printed(self.go_lines(100))
        self.assertGreater(gate.cut_bytes(text), 0)
        self.assertIsNone(gate.count_tests(text, None))   # 11 of them were all that was left

    def test_a_total_the_runner_printed_at_the_end_is_still_read(self):
        text = cut_text(300, after="Ran 300 tests in 1.0s\n\nOK\n")
        self.assertEqual(gate.count_tests(text, None), 300)
        text = cut_text(300, after="=== 12 passed in 0.1s ===\n")
        self.assertEqual(gate.count_tests(text, None), 12)

    def test_a_total_printed_by_an_unanchored_builtin_pattern_is_read_once_after_the_cut(self):
        text = cut_text(300, after="Tests  4 passed (4)\n")
        self.assertEqual(gate.count_tests(text, None), 4)

    def test_a_count_that_adds_up_the_lines_of_a_cut_output_is_not_read(self):
        two = "test result: ok. 3 passed; 0 failed\n"
        text = cut_text(300, before=two, after=two)   # a crate's line in each end, the ones in the middle are gone
        self.assertIsNone(gate.count_tests(text, None))
        self.assertEqual(gate.count_tests(two + two, None), 6)   # whole: as before

    def test_a_contract_regex_that_counts_lines_or_adds_up_is_not_read_from_a_cut_output(self):
        text = cut_text(300, after="ok one\nok two\n")
        self.assertIsNone(gate.count_tests(text, r"^ok "))
        self.assertEqual(gate.count_tests("ok one\nok two\n", r"^ok "), 2)
        text = cut_text(300, before="n=5 tests\n", after="n=7 tests\n")
        self.assertIsNone(gate.count_tests(text, r"^n=(\d+) tests"))
        self.assertEqual(gate.count_tests("n=5 tests\nn=7 tests\n", r"^n=(\d+) tests"), 12)
        self.assertEqual(gate.count_tests(cut_text(300, after="n=7 tests\n"), r"^n=(\d+) tests"), 7)   # one, at the end
        self.assertIsNone(gate.count_tests(cut_text(300, after="total n=7 tests\n"), r"n=(\d+) tests"))   # not anchored

    def count_rule(self, mode, pattern=r"^FACTORY-TESTS passed=(\d+)$"):
        return stacks.Count(pattern, mode)

    def test_a_stacks_count_rule_by_mode(self):
        end = "FACTORY-TESTS passed=9\n"
        cut_one = cut_text(300, after=end)
        self.assertEqual(gate.count_with(cut_one, self.count_rule("one")), 9)
        self.assertEqual(gate.count_with(cut_one, self.count_rule("sum")), 9)
        self.assertIsNone(gate.count_with(cut_one, self.count_rule("lines")))          # the lines of the middle are gone
        self.assertIsNone(gate.count_with(cut_one, self.count_rule("one", r"FACTORY-TESTS passed=(\d+)$")))   # not anchored
        two = cut_text(300, before="FACTORY-TESTS passed=4\n", after=end)
        self.assertIsNone(gate.count_with(two, self.count_rule("sum")))                # a part of the sum may be in the middle
        self.assertIsNone(gate.count_with(two, self.count_rule("one")))
        self.assertIsNone(gate.count_with(cut_text(300), self.count_rule("sum")))     # none left
        # whole: as before
        self.assertEqual(gate.count_with("FACTORY-TESTS passed=4\nFACTORY-TESTS passed=9\n", self.count_rule("sum")), 13)
        self.assertEqual(gate.count_with("a\nb\n", self.count_rule("lines", r"^[ab]$")), 2)
        self.assertEqual(gate.count_with("a\n", self.count_rule("lines", r"^z$")), 0)
        self.assertIn("the output was cut", gate.count_problem(cut_one, self.count_rule("lines")))
        self.assertNotIn("cut", gate.count_problem("none\n", self.count_rule("one")))

    def test_the_gate_of_a_contract_is_red_with_the_cut_in_the_reason(self):
        text = cut_text(300, after="")
        with mock.patch.object(gate, "run_cmd", return_value=(0, text.replace("noise", "--- PASS: noise"))):
            g = gate.run_gate(Path("."), contract={"test_cmd": "x"}, min_count=0, timeout=5)
        self.assertFalse(g.ok)
        self.assertIn("the output was cut (", g.reason)
        self.assertEqual(g.count, 0)
        with mock.patch.object(gate, "run_cmd", return_value=(1, text.replace("noise", "--- PASS: noise"))):
            g = gate.run_gate(Path("."), contract={"test_cmd": "x"}, min_count=0, timeout=5)
        self.assertIn("test command exited 1: the output was cut", g.reason)
        ok = cut_text(300, after="Ran 300 tests in 1.0s\n\nOK\n")
        with mock.patch.object(gate, "run_cmd", return_value=(0, ok)):
            g = gate.run_gate(Path("."), contract={"test_cmd": "x"}, min_count=0, timeout=5)
        self.assertEqual((g.ok, g.count), (True, 300))   # a cut output with a total at its end is green as it was


STACK = """name = "demo"

[[stage]]
name = "test"
cmd = "true"
count = {{ pattern = '{count}', mode = "{mode}" }}
{extra}
"""


class TheStackGateOfACutOutput(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name) / "stacks"
        self.dir = Path(t.name) / "project"
        self.dir.mkdir()

    def gate(self, outputs, count=r"^FACTORY-TESTS passed=(\d+)$", mode="one", extra=""):
        d = self.root / "demo"
        (d / "files").mkdir(parents=True, exist_ok=True)
        (d / "guide.md").write_text("x\n")
        (d / "stack.toml").write_text(STACK.format(count=count, mode=mode, extra=extra))
        stack = stacks.load(self.root, "demo")
        results = iter(outputs)
        with mock.patch.object(gate, "run_cmd", side_effect=lambda *a, **k: next(results)):
            return gate.run_stack_gate(self.dir, stack=stack, min_count=0, timeout=5)

    def test_a_count_line_at_the_end_of_a_cut_output_is_read(self):
        g = self.gate([(0, cut_text(300, after="FACTORY-TESTS passed=9\n"))])
        self.assertTrue(g.ok, g.reason)
        self.assertEqual(g.count, 9)

    def test_a_count_by_lines_or_by_sum_is_red_and_names_the_cut(self):
        for mode, pattern in (("lines", r"^(noise)"), ("sum", r"^noise (\d+)")):
            g = self.gate([(0, cut_text(300))], count=pattern, mode=mode)
            self.assertFalse(g.ok)
            self.assertIn("the output was cut (", g.reason, mode)
            self.assertEqual(g.count, 0)

    def test_the_reported_count_of_a_red_stage_is_not_a_smaller_one(self):
        g = self.gate([(1, cut_text(300))], count=r"^(noise)", mode="lines")
        self.assertFalse(g.ok)
        self.assertEqual(g.count, 0)   # not the 3 of 300 lines that were left

    def test_a_stage_with_refusals_is_red_when_its_output_was_cut(self):
        extra = 'refuse = [ { pattern = "^SKIPPED", message = "no skips" } ]'
        g = self.gate([(0, cut_text(300, after="FACTORY-TESTS passed=9\n"))], extra=extra)
        self.assertFalse(g.ok)
        self.assertIn("an outcome the stack refuses cannot be ruled out", g.reason)
        self.assertIn("the output was cut (", g.reason)
        g = self.gate([(0, "FACTORY-TESTS passed=9\n")], extra=extra)   # whole: green as before
        self.assertTrue(g.ok, g.reason)

    def test_a_metric_is_read_from_the_end_of_a_cut_output_and_not_when_it_may_have_been_printed_twice(self):
        extra = 'metrics = [ { name = "cov", pattern = "^COV (\\\\d+)%$", min = 50.0 } ]'
        end = "FACTORY-TESTS passed=9\nCOV 90%\n"
        g = self.gate([(0, cut_text(300, after=end))], extra=extra)
        self.assertTrue(g.ok, g.reason)
        self.assertEqual(g.metrics, {"cov": 90.0})
        g = self.gate([(0, cut_text(300, before="COV 10%\n", after=end))], extra=extra)   # one in the head, one at the end: two
        self.assertFalse(g.ok)
        self.assertIn("metric cov cannot be read from stage test", g.reason)
        self.assertIn("the output was cut (", g.reason)
        g = self.gate([(0, cut_text(300, after="FACTORY-TESTS passed=9\n"))], extra=extra)   # none left: it may have been in the middle
        self.assertFalse(g.ok)
        self.assertIn("the output was cut (", g.reason)
        g = self.gate([(0, "FACTORY-TESTS passed=9\nCOV 10%\nCOV 20%\n")], extra=extra)   # whole: the old rule
        self.assertIn("printed 2 times", g.reason)

    def test_an_id_pattern_that_does_not_begin_with_the_mark_cannot_be_read_from_a_cut_output(self):
        ids = stacks.Ids(r"^ids: (\S+)$")
        got = gate.parse_ids(cut_text(300, after="ids: abc\n"), ids)
        self.assertIsNone(got.passed)
        self.assertIn("the output was cut (", got.problem)
        self.assertEqual(gate.parse_ids("ids: abc\n", ids).problem, "the test-id line is not base64 of zlib-compressed JSON")   # whole: read as before


class TheShippedStacksOnACutOutput(unittest.TestCase):
    """The shipped stacks' test stages, with their own refusals, ids and metrics: a cut output that ends with the wrapper's own lines is read."""

    def payload(self) -> str:
        import base64
        import json
        import zlib
        return base64.b64encode(zlib.compress(json.dumps({"passed": {"a::t": 1}, "failed": []}).encode())).decode()

    def run_stack(self, name, ending):
        stack = stacks.load(REPO / "stacks", name)
        text = cut_text(300, after=ending)
        self.assertGreater(gate.cut_bytes(text), 0)

        def run(cmd, *a, **k):
            return (0, text) if cmd == stack.test_stage.cmd else (0, "")
        with mock.patch.object(gate, "run_cmd", side_effect=run):
            return gate.run_stack_gate(Path("."), stack=stack, min_count=0, timeout=5), stack

    def test_go_and_kotlin_are_green_on_a_cut_output_that_ends_with_their_wrapper_lines(self):
        ids = f"FACTORY-TEST-IDS v1 {self.payload()}\n"
        for name, tail in (("go", "FACTORY-TESTS passed=5 failed=0 skipped=0\ntotal:\t\t(statements)\t90.0%\n"),
                           ("kotlin", "FACTORY-TESTS passed=5 failed=0 skipped=0\nFACTORY-COVERAGE line=90.0\n")):
            g, stack = self.run_stack(name, ids + tail)
            self.assertTrue(g.ok, f"{name}: {g.reason}")
            self.assertEqual((g.count, g.metrics, g.test_ids), (5, {"coverage": 90.0}, {"a::t": 1}))

    def test_go_and_kotlin_still_refuse_a_skipped_or_failed_line_that_is_in_the_kept_part(self):
        for name in ("go", "kotlin"):
            g, stack = self.run_stack(name, "FACTORY-TESTS passed=5 failed=0 skipped=2\n")
            self.assertFalse(g.ok)
            self.assertIn("counted a failed or skipped test", g.reason, name)

    def test_python_is_red_on_a_cut_output_because_its_refusals_can_be_printed_anywhere(self):
        g, stack = self.run_stack("python", "=== 5 passed in 0.1s ===\nTOTAL 100 10 90%\n")
        self.assertFalse(g.ok)
        self.assertIn("an outcome the stack refuses cannot be ruled out", g.reason)
        self.assertIn("the output was cut (", g.reason)

    def test_only_a_refusal_that_is_the_count_line_is_judged_where_the_count_is(self):
        go = stacks.load(REPO / "stacks", "go")
        py = stacks.load(REPO / "stacks", "python")
        self.assertTrue(gate.refusals_on_count_line(go.test_stage.refuse, go.count))
        self.assertFalse(gate.refusals_on_count_line(py.test_stage.refuse, py.count))
        self.assertFalse(gate.refusals_on_count_line(go.test_stage.refuse, None))
        rule = stacks.Count(r"^FACTORY-TESTS passed=(\d+)$", "one")
        self.assertFalse(gate.refusals_on_count_line([stacks.Refusal(r"^FACTORY-TESTS passed=\d+ x|FACTORY-GUARD", "m")], rule))   # an alternative that may match anywhere
        self.assertFalse(gate.refusals_on_count_line([stacks.Refusal(r"^FACTORY-GUARD", "m")], rule))
        self.assertFalse(gate.refusals_on_count_line([stacks.Refusal(r"^ab", "m")], stacks.Count(r"^ab(\d+)$", "one")))   # a start too short to be a line of its own

    def test_the_backward_runs_strict_check_judges_the_same_way(self):
        go = stacks.load(REPO / "stacks", "go")
        py = stacks.load(REPO / "stacks", "python")
        self.assertEqual(gate.stage_problem(0, cut_text(300, after="FACTORY-TESTS passed=5 failed=0 skipped=0\n"), go), "")
        self.assertIn("cannot be ruled out", gate.stage_problem(0, cut_text(300, after="=== 5 passed in 0.1s ===\n"), py))


class TheOtherReadsOfACutOutput(unittest.TestCase):
    STACK = None

    def stack(self, ids_failed=True):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        root = Path(t.name)
        d = root / "demo"
        (d / "files").mkdir(parents=True)
        (d / "guide.md").write_text("x\n")
        ids = "ids = { pattern = '^FACTORY-TEST-IDS v1 (\\S+)$'" + (", failed = '^FAILED (\\S+)'" if ids_failed else "") + " }\n"
        refuse = 'refuse = [ { pattern = "^SKIPPED", message = "no skips" } ]\n'
        (d / "stack.toml").write_text('name = "demo"\n\n[[stage]]\nname = "test"\ncmd = "true"\ncount = { pattern = \'^FACTORY-TESTS passed=(\\d+)$\', mode = "one" }\n' + ids + refuse)
        return stacks.load(root, "demo")

    def test_a_run_that_exits_zero_with_a_count_that_cannot_be_read_is_not_a_red_one(self):
        stack = self.stack()
        self.assertEqual(gate.judge_red(0, cut_text(300), stack, 5), ("not_red", "", None))   # it cannot be said that the tests failed
        self.assertEqual(gate.judge_red(1, cut_text(300), stack, 5), ("red", "no_count", None))   # a failing exit is red whatever was cut
        self.assertEqual(gate.judge_red(0, "none\n", stack, 5), ("red", "no_count", None))   # as it was without a cut
        self.assertEqual(gate.judge_red(0, cut_text(300, after="FACTORY-TESTS passed=2\n"), stack, 5), ("red", "ran", 2))
        self.assertEqual(gate.judge_red(0, cut_text(300), None, 5, r"^n=(\d+)"), ("not_red", "", None))

    def test_a_stage_that_was_cut_is_not_sound_where_a_refusal_could_have_been_in_the_middle(self):
        stack = self.stack()
        why = gate.stage_problem(0, cut_text(300, after="FACTORY-TESTS passed=2\n"), stack)
        self.assertIn("an outcome the stack refuses cannot be ruled out", why)
        self.assertEqual(gate.stage_problem(0, "FACTORY-TESTS passed=2\n", stack), "")

    def test_the_run_of_the_old_tests_does_not_believe_an_id_line_when_the_failure_lines_may_be_cut(self):
        stack = self.stack()
        printed_ids = gate.ParsedIds({"a.py::t": 1}, (), "")
        got = gate.read_run(["a.py::t"], printed_ids, 0, cut_text(300, after="FACTORY-TESTS passed=1\n"), stack)
        self.assertEqual(got.status, {})
        self.assertIn("the output was cut (", got.problem)
        got = gate.read_run(["a.py::t"], printed_ids, 0, "FACTORY-TESTS passed=1\n", stack)   # whole: passed
        self.assertEqual(got.status, {"a.py::t": "passed"})
        stack = self.stack(ids_failed=False)   # no failure pattern: nothing the id line could be checked against
        got = gate.read_run(["a.py::t"], printed_ids, 0, cut_text(300, after="FACTORY-TESTS passed=1\n"), stack)
        self.assertEqual(got.status, {"a.py::t": "passed"})

    def test_a_mutation_tools_count_line_is_one_at_the_end_or_nothing(self):
        pattern = r"^MUT (?P<killed>\d+) of (?P<total>\d+)$"
        tool = mock.Mock(pattern=pattern, survivor=None, timeout_s=5, cmd="mut", spec=["pattern", "survivor", "timeout_s", "cmd"])
        stack = mock.Mock()
        stack.mutation.tool = tool
        for out, expected in ((cut_text(300, after="MUT 5 of 6\n"), True), (cut_text(300, before="MUT 1 of 6\n", after="MUT 5 of 6\n"), False), (cut_text(300), False),
                          (cut_text(300, before="MUT 5 of 6\n"), False)):
            with mock.patch.object(gate, "run_cmd", return_value=(0, out)), mock.patch.object(mutation_tool, "command", return_value="x"), \
                    mock.patch.object(mutation_tool, "changed_files", return_value=["a.py"]):
                got = mutation_tool.run_tool(Path("."), stack=stack, sources={}, added={}, timeout=5, floor=50.0, sandbox=None, path_first=None, env=None)
            self.assertEqual(got is not None, expected, out[:80])


class TheVerdictOfCutRuns(unittest.TestCase):
    SITES = mutate.sites("def f(a):\n    return a + 1 if a > 2 else a - 3\n", "python", "src/app/domain/x.py")

    def verdict(self, kind: str, n: int = 5):
        return gate.mutation_verdict([(site, kind) for site in self.SITES[:n]], len(self.SITES), 60.0, "src/app/domain/.*")

    def test_cut_runs_say_the_output_was_too_long_and_are_not_environmental(self):
        got = self.verdict("cut")
        self.assertFalse(got.ok)
        self.assertEqual((got.cut, got.unjudged, got.counted, got.noticed), (5, 0, 0, 0))   # never counted, never noticed
        self.assertIn("5 run(s) printed more output than the factory keeps and could not be judged: print less in the tests", got.reason)
        self.assertNotIn("outlived", got.reason)
        self.assertNotIn("Make the tests faster", got.reason)
        self.assertTrue(got.note.startswith(gate.CUT_NOTE))
        self.assertFalse(got.environmental)

    def test_runs_that_outlived_the_timeout_are_still_environmental(self):
        got = self.verdict("unjudged")
        self.assertIn("outlived the test timeout", got.reason)
        self.assertTrue(got.note.startswith(gate.SLOW_NOTE))
        self.assertTrue(got.environmental)
        self.assertEqual(got.cut, 0)

    def test_the_count_is_kept_with_the_result(self):
        got = self.verdict("cut", 4)
        self.assertEqual(gate.MutationResult.from_json(got.to_json()).cut, 4)


class TheMutationCheckOnACutOutput(tf.MutationRun):
    """A change whose output was cut may have lost the line that says it did not compile: it is not counted as one that a test noticed."""

    def go(self, tail_has_marker: bool):
        junk = "for i in $(seq 1 200); do echo junk-$i; done"
        marker = "echo COMPILE-ERROR"
        script = f"{self.same} || {{ echo start; {junk}; {marker if not tail_has_marker else 'true'}; {junk}; {marker if tail_has_marker else 'true'}; exit 1; }}"
        with small_caps(40, 120):
            return self.run_it(script, invalid="COMPILE-ERROR", floor=60.0)

    def test_a_cut_output_without_the_compile_line_is_not_a_noticed_change(self):
        got = self.go(False)
        self.assertEqual((got.noticed, got.counted), (0, 0))
        self.assertGreater(got.cut, 0)   # its own count: the run printed more than is kept, it did not outlive the timeout
        self.assertEqual(got.unjudged, 0)
        self.assertFalse(got.ok)   # nothing could be judged: red, never a pass on changes that were never judged
        self.assertFalse(got.environmental)   # the tests' own output: the verdict is kept
        self.assertIn("printed more output than the factory keeps", got.reason)
        self.assertNotIn("outlived", got.reason)
        self.assertTrue(got.note.startswith(gate.CUT_NOTE), got.note)

    def test_the_compile_line_in_the_kept_end_still_makes_the_change_invalid(self):
        got = self.go(True)
        self.assertGreater(got.invalid, 0)
        self.assertEqual(got.unjudged, 0)

    def test_without_an_invalid_pattern_a_cut_output_is_noticed_as_before(self):
        with small_caps(40, 120):
            got = self.run_it(f"{self.same} || {{ for i in $(seq 1 300); do echo junk-$i; done; exit 1; }}", floor=100.0)
        self.assertEqual((got.ok, got.noticed), (True, got.counted))


for _name in [n for n in dir(tf.MutationRun) if n.startswith("test_")]:
    setattr(TheMutationCheckOnACutOutput, _name, None)   # the inherited tests are the parent's, not run again here


if __name__ == "__main__":
    unittest.main()
