import itertools
import json
from pathlib import Path
import subprocess
import sys
import unittest

from HW3.semantic import analyze
from HW4.__main__ import snapshot
from HW4.analysis import allocation, cfg, liveness
from HW4.ir import Function, Instruction, lower
from HW4.optimize import PASSES, optimize
from HW4.runtime import execute


ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "HW4/examples"


class IRTests(unittest.TestCase):
    def compile(self, source):
        ast, errors = analyze(source)
        self.assertEqual(errors, [])
        return lower(ast)

    def equivalent(self, source, name, cases):
        original = self.compile(source)
        for size in range(len(PASSES) + 1):
            for passes in itertools.combinations(PASSES, size):
                optimized = optimize(original, passes)
                for args, expected in cases:
                    with self.subTest(passes=passes, args=args):
                        for prog in (original, optimized):
                            if isinstance(expected, type):
                                with self.assertRaises(expected):
                                    execute(prog, name, args)
                            else:
                                self.assertEqual(execute(prog, name, args), expected)

    def test_control_flow(self):
        self.equivalent((EXAMPLES / "sum.fn").read_text(), "sum",
                        [([-2], (0,)), ([0], (0,)), ([1], (1,)), ([10], (55,))])
        self.equivalent("""f(x:int) returns r:int {
            if (not (x == 0) and 12 / x > 2) r = 1;
            else if (x == 0 or 10 / x < 0) r = 2; else r = 3;
        }""", "f", [([0], (2,)), ([-1], (2,)), ([2], (1,)), ([6], (3,))])
        self.equivalent("f(x:int) returns r:int { if (x != 0 -> 9/x > 1) r=7; }",
                        "f", [([0], (7,)), ([10], (0,))])

    def test_call_array_and_recursion(self):
        self.equivalent((ROOT / "HW3/examples/arrays.fn").read_text(), "copy",
                        [([[]], ((42,),)), ([[2, 3]], ((2, 3, 42),))])
        self.equivalent("""f(n:int) returns r:int {
          if (n <= 1) r = 1; else r = n * f(n-1);
        }""", "f", [([5], (120,))])
        self.equivalent("""f() returns a:int[],b:int[] {
          a[0]=4; b=a; a[2]=9;
        }""", "f", [([], ((4, 0, 9), (4,)))])

    def test_effects_and_integer_rules(self):
        self.equivalent("""f(x:int) returns r:int uses dead {
          dead = 0 * (7/x); r=0;
        }""", "f", [([0], ZeroDivisionError), ([1], (0,))])
        self.equivalent("""f(a:int[]) returns r:int uses dead {
          dead = read(a); r=0;
        } read(a:int[]) returns n:int { n=a[0]; }""", "f",
                        [([[]], IndexError), ([[7]], (0,))])
        self.equivalent("f() returns r:int uses a { a[-1]=0; r=1; }",
                        "f", [([], IndexError)])
        self.equivalent("""f() returns a:int,b:int,c:int {
          a = 2147483647 + 1; b = a / -1; c = -7/3;
        }""", "f", [([], (-2147483648, -2147483648, -2))])

    def test_passes_and_snapshot(self):
        raw = self.compile((EXAMPLES / "sum.fn").read_text())
        before = snapshot(raw)
        self.assertEqual(snapshot(optimize(raw, [])), before)
        for name in PASSES:
            with self.subTest(name=name):
                self.assertNotEqual(snapshot(optimize(raw, [name])), before)
        after = snapshot(optimize(raw))
        self.assertEqual(snapshot(raw), before)
        self.assertLess(after["sum"]["metrics"]["instructions"], before["sum"]["metrics"]["instructions"])
        self.assertLess(after["sum"]["metrics"]["temporaries"], before["sum"]["metrics"]["temporaries"])
        expected = json.loads((EXAMPLES / "sum.json").read_text(encoding="utf-8-sig"))
        self.assertEqual(json.loads(json.dumps(dict(before=before, after=after))), expected)

    def test_cfg_and_allocation(self):
        src = """f(x:int,y:int) returns r:int { r=(x+1)*(y-1); }"""
        fn = self.compile(src)["f"]
        graph, colors = allocation(fn)
        self.assertIn("%1", graph["%0"])
        self.assertEqual(len(set(colors.values())), 2)
        for name, neighbors in graph.items():
            for other in neighbors:
                self.assertIn(name, graph[other])
                self.assertNotEqual(colors[name], colors[other])
        fn = self.compile((EXAMPLES / "sum.fn").read_text())["sum"]
        self.assertEqual(cfg(fn), {"B0": ("B1",), "B1": ("B2", "B3"),
                                   "B2": ("B1",), "B3": ()})
        entry, out = liveness(fn)
        self.assertEqual(entry["B1"], {"r", "i", "step"})
        self.assertEqual(out["B2"], entry["B1"])

    def test_temporary_live_across_blocks(self):
        fn = Function([], [], {"%0": "int", "%1": "int"}, {
            "B0": [Instruction("mov", ("%0",), (1,)), Instruction("jmp", labels=("B1",))],
            "B1": [Instruction("mov", ("%1",), (2,)), Instruction("ret", args=("%0", "%1"))]})
        self.assertEqual(liveness(fn)[1]["B0"], {"%0"})
        self.assertNotEqual(*allocation(fn)[1].values())
        self.assertEqual(optimize({"f": fn}, ["dce"])["f"], fn)

    def test_cli(self):
        for flags, source, code in [
                (["--passes", "none"], "f() returns r:int {}", 0),
                ([], "f() returns r:int { r = x; }", 1),
                (["--passes", "unknown"], "", 2)]:
            run = subprocess.run([sys.executable, "-B", "-m", "HW4", *flags],
                                 input=source, cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(run.returncode, code, run.stderr)
            if code == 0:
                report = json.loads(run.stdout)
                self.assertEqual(report["before"], report["after"])
            elif code == 1:
                self.assertEqual(json.loads(run.stdout)["errors"][0]["phase"], "semantic")
