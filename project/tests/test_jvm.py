import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from project.compiler import compile_source


ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "project/examples/Demo.funny"
RUNTIME = ROOT / "project/runtime"
JAR = RUNTIME / "funny-runtime.jar"


class JVMTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.out = Path(temp.name)
        subprocess.run(["javac", "-cp", JAR, "-d", cls.out, RUNTIME / "FunnyRunner.java"], check=True)
        demo = DEMO.read_text(encoding="utf-8")
        for name, optimized, checked in [
            ("Plain", False, False), ("Demo", True, False), ("Checked", True, True)
        ]:
            cls.build(name, demo, optimize_ir=optimized, runtime_asserts=checked)

    @classmethod
    def build(cls, name, source, **options):
        (cls.out / f"{name}.class").write_bytes(compile_source(source, name, **options))

    def invoke(self, name, method, *args, error=None):
        classpath = os.pathsep.join(map(str, (JAR, self.out)))
        run = subprocess.run(["java", "-Xverify:all", "-cp", classpath, "FunnyRunner",
                              name, method, *map(str, args)], capture_output=True, text=True, timeout=15)
        if error:
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("java.lang." + error, run.stderr)
            return
        self.assertEqual(run.returncode, 0, run.stderr)
        return json.loads(run.stdout)

    def test_java_abi(self):
        listing = subprocess.check_output(["javap", "-cp", self.out, "-s", "Demo"], text=True)
        self.assertIn("public final class Demo", listing)
        self.assertEqual(listing.count("public static"), 6)
        self.assertIn("public static int[] divide(int, int)", listing)
        self.assertIn("public static ImmutableIntArray grow()", listing)
        self.assertIn("descriptor: (LImmutableIntArray;)[I", listing)
        self.assertNotIn("positive(", listing)

    def test_both_pipelines(self):
        for name in ("Plain", "Demo"):
            for fn, args, expected in [
                ("divide", [17, 5], [3, 2]), ("divide", [1, 5], [0, 1]),
                ("useDivide", [17, 5], 32), ("factorial", [6], 720),
                ("grow", [], [42, 0, 0, 17]), ("copy", [[7, 9]], [7, 10, 2])
            ]:
                with self.subTest(name=name, fn=fn, args=args):
                    self.assertEqual(self.invoke(name, fn, *args), expected)

    def test_faults_and_short_circuit(self):
        self.build("Faults", """
            read(a:int[], i:int) returns r:int { r=a[i]; }
            write(i:int) returns r:int uses a { a[i]=9; r=0; }
            divide(x:int) returns r:int uses t { t=0*(1/x); r=0; }
            guard(x:int) returns r:int {
              if (x==0 or (x!=0 and 5/x>1)) r=1; else r=2;
            }
            wrap(x:int) returns a:int,b:int,c:int {
              a=x+1; b=-7/3; c=-2147483648 / -1;
            }
        """)
        self.invoke("Faults", "read", [1], 1, error="ArrayIndexOutOfBoundsException")
        self.invoke("Faults", "read", [], -1, error="ArrayIndexOutOfBoundsException")
        self.invoke("Faults", "write", -1, error="ArrayIndexOutOfBoundsException")
        self.invoke("Faults", "divide", 0, error="ArithmeticException")
        self.assertEqual(self.invoke("Faults", "guard", 0), 1)
        self.assertEqual(self.invoke("Faults", "guard", 10), 2)
        self.assertEqual(self.invoke("Faults", "wrap", 2**31-1), [-2**31, -2, -2**31])

    def test_arrays(self):
        self.build("ArraysDemo", (ROOT / "HW3/examples/arrays.fn").read_text())
        self.assertEqual(self.invoke("ArraysDemo", "copy", []), [42])
        self.assertEqual(self.invoke("ArraysDemo", "pair", [8, 3]), [[8, 3], 2])
        self.build("Init", """
          f() returns r:int[] uses a {
            a[3] = 17;
            r = a;
            a[3] = 1;
          }
          empty() returns a:int[] {}
        """)
        self.assertEqual(self.invoke("Init", "f"), [0, 0, 0, 17])
        self.assertEqual(self.invoke("Init", "empty"), [])

    def test_contracts(self):
        for n in (-1, 0):
            self.assertEqual(self.invoke("Demo", "checked", n), n)
            self.invoke("Checked", "checked", n, error="AssertionError")
        self.assertEqual(self.invoke("Checked", "checked", 7), 7)
        self.build("Pred", """
          test(a:int[], i:int) => length(a) > i and a[i] > 0
          ok(b:int[]) => test(b, 0)
          f(x:int[]) returns r:int { assert ok(x); r=1; }
        """, runtime_asserts=True)
        self.assertEqual(self.invoke("Pred", "f", [1]), 1)
        self.invoke("Pred", "f", [], error="AssertionError")
        with self.assertRaisesRegex(ValueError, "квантор"):
            compile_source("f() returns r:int { assert forall(i:int | true); }",
                           "Quant", runtime_asserts=True)

    def test_course_examples(self):
        self.build("Course", """
          in_range(x:int) => x >= 0 → x < 10;
          split(x:int) returns a:int,b:int { a=x/2; b=x-a; }
          sum_parts(n:int) returns r:int {
            // Суммируем части → проверяем результат
            left_part,right_part=split(n);
            i=0;
            r=right_part;
            while (i<left_part) invariant i>=0 { r=r+1; i=i+1; }
            assert in_range(r);
          }
          array_copy(a:int[]) returns b:int[] {
            tmp=a; tmp[0]=42; b=tmp;
          }
        """, runtime_asserts=True)
        self.assertEqual(self.invoke("Course", "sum_parts", 9), 9)
        self.invoke("Course", "sum_parts", 10, error="AssertionError")
        self.assertEqual(self.invoke("Course", "array_copy", [1, 2]), [42, 2])

    def test_scope_and_strict_mode(self):
        nested = "f() returns r:int { assert forall(j:int | exists(j:int | j>0)); }"
        compile_source(nested, "Scoped")
        for src in [nested, "f() returns r:int { v=1; r=v; }", "safe_div() returns r:int {}"]:
            with self.subTest(src=src), self.assertRaises(ValueError):
                compile_source(src, "Strict", strict=True)
        for src in [
            "f(n:int) returns r:int { while (n>0) n=n-1; }",
            "f() returns r:int { r=i; i=0; }",
            "f() returns r:int uses i { i=1; j=i; }",
            "f(n:int) returns r:int { assert forall(n:int | true); }",
            "f() returns r:int { x=1; x[0]=2; }",
        ]:
            with self.subTest(src=src), self.assertRaises(ValueError):
                compile_source(src, "Invalid")
        with self.assertRaisesRegex(ValueError, "2:9:"):
            compile_source("f() returns r:int { // комментарий\r\n  r =   missing; }", "Position")

    def test_diagnostics(self):
        for source in [
            "f() returns n:int { n=1 }",
            "f(a:int[]) returns r:int { a[0]=1; }",
            "f(x:int) returns r:int { x=1; }",
            "f() returns r:int { r=length(1); }",
            "f() returns r:int { r=f(1); }",
            "f() returns r:int uses s { r,s=f(); }",
            "f() returns a:int,b:int { a=f()+1; }",
            "f() returns r:int { r=unknown; }",
        ]:
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, r"1:\d+:"):
                compile_source(source, "Bad")

    def test_cli_with_jar(self):
        target = self.out / "external"
        for flags in ([], ["--runtime", JAR]):
            command = [sys.executable, "-B", "-m", "project", DEMO, "-d", target,
                       *flags, "--run", "copy", "[5,6]"]
            run = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(json.loads(run.stdout), [5, 10, 2])
        self.assertEqual(list(target.iterdir()), [target / "Demo.class"])
