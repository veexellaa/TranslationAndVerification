import argparse
import os
from pathlib import Path
import subprocess
import tempfile

from .compiler import compile_source


def run_class(target, runtime, call):
    sources = Path(__file__).with_name("runtime")
    with tempfile.TemporaryDirectory() as work:
        javac = ["javac", "-d", work, "-encoding", "UTF-8"]
        classpath = [work]
        if runtime:
            if not runtime.is_file():
                raise ValueError(f"Файл рантайма не найден: {runtime}")
            javac.extend(["-classpath", str(runtime)])
            classpath.append(str(runtime.resolve()))
        else:
            javac.append(str(sources / "ImmutableIntArray.java"))
        subprocess.run([*javac, sources / "FunnyRunner.java"], check=True)
        classpath.append(str(target.parent.resolve()))
        return subprocess.run(["java", "-Xverify:all", "-cp", os.pathsep.join(classpath),
                               "FunnyRunner", target.stem, *call]).returncode


def main():
    parser = argparse.ArgumentParser(description="Funny → JVM")
    parser.add_argument("source", type=Path)
    parser.add_argument("-d", "--out", type=Path, default=Path("build"))
    parser.add_argument("--class-name", help="по умолчанию имя исходного файла без расширения")
    parser.add_argument("--runtime", type=Path, help="путь к funny-runtime.jar для запуска")
    parser.add_argument("--runtime-asserts", action="store_true")
    parser.add_argument("--no-opt", action="store_true")
    parser.add_argument("--run", nargs="+", metavar="ARG", help="имя функции и её аргументы")
    opts = parser.parse_args()
    name = opts.class_name or opts.source.stem
    try:
        data = compile_source(opts.source.read_text(encoding="utf-8-sig"), name,
                              runtime_asserts=opts.runtime_asserts, optimize_ir=not opts.no_opt)
        opts.out.mkdir(exist_ok=True, parents=True)
        target = opts.out / (name + ".class")
        if target.resolve() == opts.source.resolve():
            raise ValueError("Исходник совпадает с выходным файлом")
        with tempfile.TemporaryDirectory(dir=opts.out) as temp:
            pending = Path(temp) / target.name
            pending.write_bytes(data)
            pending.replace(target)
        if opts.run:
            return run_class(target, opts.runtime, opts.run)
        print(target)
        return 0
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
