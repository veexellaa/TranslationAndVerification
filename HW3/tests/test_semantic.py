import json
import os
import subprocess
import sys
import unittest
from dataclasses import fields
from pathlib import Path

from HW3.semantic import A, analyze

ROOT = Path(__file__).resolve().parents[2]


class Semantics(unittest.TestCase):
    def test_hw2_programs(self):
        for path in sorted((ROOT / "HW2/tests/parser/positive").glob("*.fn")):
            with self.subTest(program=path.name):
                _, errors = analyze(path.read_text(encoding="utf-8"))
                self.assertEqual(errors, [])

    def test_typed_tree(self):
        source = (ROOT / "HW3/examples/arrays.fn").read_text()
        module, errors = analyze(source)
        self.assertEqual(errors, [])
        fn = module.decls[0]
        self.assertEqual([v.type for v in fn.uses], ["int[]", "int"])
        self.assertEqual(fn.body.stmts[0].value.type, ["int[]", "int"])
        self.assertEqual(fn.body.stmts[1].value.type, "int[]")

        def walk(node):
            if isinstance(node, A.Expr):
                self.assertIn("type", A.to_dict(node))
            if isinstance(node, A.Node):
                for f in fields(node):
                    walk(getattr(node, f.name))
            elif isinstance(node, list):
                for child in node:
                    walk(child)
        walk(module)

    def test_predicates_and_recursion(self):
        source = """f(n:int) requires P(n) returns r:int ensures P(r) uses a {
          a[0] = n;
          while (false) invariant forall(i:int | i >= 0 -> P(i)) { assume true; }
          if (n > 0) r = f(a[0] - 1); else r = 0;
        }
        P(x:int) => exists(k:int | not (k < x) and true)"""
        module, errors = analyze(source)
        self.assertEqual(errors, [])
        self.assertEqual(module.decls[0].requires.type, "bool")
        self.assertEqual(module.decls[0].uses[0].type, "int[]")

    def test_independent_errors_and_positions(self):
        source = """pair() returns a:int, b:int {}
f(p:int) returns r:int uses p:int {
  r, missing = pair();
  p = unknown;
  r = length(4);
}"""
        _, errors = analyze(source)
        self.assertEqual([(e.line, e.col, e.message) for e in errors], [
            (2, 29, "Повторное объявление 'p'"),
            (3, 6, "Неизвестная переменная 'missing'"),
            (4, 3, "Параметр 'p' доступен только для чтения"),
            (4, 7, "Неизвестная переменная 'unknown'"),
            (5, 14, "Ожидался тип int[], получен int"),
        ])

    def test_inference_after_invalid_assignment(self):
        source = """f(a:int[]) returns r:int uses x, y, z {
          x = length(2);
          x = a;
          y[a] = 0;
          y = 3;
          z = z;
          x = y;
        }"""
        module, errors = analyze(source)
        self.assertEqual([v.type for v in module.decls[0].uses], ["int[]", "int", None])
        self.assertEqual([e.line for e in errors], [1, 2, 4, 6, 7])
        self.assertEqual(module.decls[0].body.stmts[0].value.type, "error")

    def test_rejections(self):
        cases = [
            ("f() returns r:int {} f() => true", "Повторное объявление 'f'"),
            ("f() requires r > 0 returns r:int {}", "Неизвестная переменная 'r'"),
            ("f() returns r:int ensures x > 0 uses x:int {}", "Неизвестная переменная 'x'"),
            ("f(i:int) => forall(i:int | true)", "Повторное объявление 'i'"),
            ("f() => forall(i:int | true) and i > 0", "Неизвестная переменная 'i'"),
            ("f(a:int[]) returns r:int { a[0] = 3; }", "только для чтения"),
            ("f(a:int[]) returns r:int { r = -a; }", "Ожидался тип int, получен int[]"),
            ("f(a:int[]) returns r:int { r = a[a]; }", "Ожидался тип int, получен int[]"),
            ("f() returns r:int { r = length(); }", "ожидалось аргументов 1, получено 0"),
            ("f() returns r:int { r = missing(); }", "Неизвестная функция"),
            ("f() returns r:int { assert f(); }", "требуется формула"),
            ("P() => true f() returns r:int { r = P(); }", "требуется функция"),
            ("f() returns r:int { if (forall(i:int | true)) {} }", "только в предикатах"),
            ("f() returns a:int,b:int { a = f() + 1; }", "требуется кортежное"),
            ("f() returns a:int,b:int { a,b = length(); }", "ожидалось аргументов"),
            ("f() returns a:int,b:int { a,b = one(); } one() returns r:int {}", "Целей присваивания 2"),
            ("f(p) returns r:int {}", "после имени переменной"),
            ("f() returns r {}", "после имени переменной"),
        ]
        for source, expected in cases:
            with self.subTest(source=source):
                _, errors = analyze(source)
                self.assertTrue(any(expected in e.message for e in errors), errors)
                self.assertTrue(all(e.line > 0 and e.col > 0 for e in errors))

    def test_lexical_recovery_does_not_infer(self):
        for rhs in ("01", "1 @", "length(a) + 01"):
            with self.subTest(rhs=rhs):
                module, errors = analyze(f"f(a:int[]) returns r:int uses x {{ x={rhs}; x=a; }}")
                self.assertEqual([e.phase for e in errors], ["lexical"])
                self.assertEqual(module.decls[0].uses[0].type, "int[]")

    def test_cli_resource_diagnostics(self):
        inputs = ["+".join(["1"] * n) for n in (450, 1500)]
        if getattr(sys, "get_int_max_str_digits", lambda: 0)():
            inputs.append("9" * (sys.get_int_max_str_digits() + 1))
        for expr in inputs:
            for package in ("HW3", "HW4"):
                with self.subTest(size=len(expr), package=package):
                    source = f"f() returns r:int {{ r={expr}; }}\ng() returns r:int {{ r=1; }}"
                    run = subprocess.run([sys.executable, "-B", "-m", package], cwd=ROOT, input=source,
                                         capture_output=True, text=True, encoding="utf-8",
                                         env={**os.environ, "PYTHONIOENCODING": "utf-8"})
                    self.assertEqual(run.returncode, 1, run.stderr)
                    result = json.loads(run.stdout)
                    self.assertEqual(result["errors"][0]["line"], 1)
                    if package == "HW3":
                        self.assertEqual(result["ast"]["decls"][-1]["name"], "g")

    def test_deep_block_json_recovery(self):
        source = "f() returns r:int " + "{" * 550 + "r=1;" + "}" * 550 + "\ng() returns r:int {}"
        run = subprocess.run([sys.executable, "-B", "-m", "HW3"], cwd=ROOT, input=source,
                             capture_output=True, text=True, encoding="utf-8",
                             env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        result = json.loads(run.stdout)
        self.assertIn(run.returncode, (0, 1))
        self.assertEqual(bool(result["errors"]), bool(run.returncode))
        self.assertEqual(result["ast"]["decls"][-1]["name"], "g")

    def test_cli(self):
        for src, code in [("f() returns r:int { r = 1; }", 0), ("f() returns r:int { r = x; }", 1)]:
            with self.subTest(code=code):
                run = subprocess.run([sys.executable, "-B", "-m", "HW3"], cwd=ROOT, input=src,
                                     text=True, capture_output=True, encoding="utf-8",
                                     env={**os.environ, "PYTHONIOENCODING": "utf-8"})
                self.assertEqual(run.returncode, code, run.stderr)
                result = json.loads(run.stdout)
                self.assertEqual(result["ast"]["node"], "Module")
                self.assertEqual(bool(result["errors"]), bool(code))
