import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys

from HW3.semantic import analyze
from .analysis import allocation, cfg
from .ir import lower
from .optimize import PASSES, optimize


def snapshot(program):
    result = {}
    for name, fn in program.items():
        graph, colors = allocation(fn)
        result[name] = {**asdict(fn), "cfg": cfg(fn), "conflicts": graph, "colors": colors,
                        "metrics": {"instructions": sum(map(len, fn.blocks.values())),
                                    "temporaries": len(graph), "colors": len(set(colors.values()))}}
    return result


def main():
    parser = argparse.ArgumentParser(description="Funny IR and register allocation")
    parser.add_argument("file", type=Path, nargs="?", help="Funny source (default: stdin)")
    parser.add_argument("--passes", default=",".join(PASSES), help="const,algebra,dce or none")
    opts = parser.parse_args()
    passes = [] if opts.passes == "none" else opts.passes.split(",")
    if set(passes) - set(PASSES):
        parser.error("expected a comma-separated subset of const,algebra,dce or none")
    try:
        source = opts.file.read_text(encoding="utf-8-sig") if opts.file else sys.stdin.read()
    except (OSError, UnicodeError) as exc:
        parser.exit(2, f"{exc}\n")
    module, errors = analyze(source)
    if errors:
        print(json.dumps({"errors": [asdict(e) for e in errors]}))
        return 1
    before = lower(module)
    print(json.dumps({"before": snapshot(before), "after": snapshot(optimize(before, passes))}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
