from itertools import product
from pathlib import Path

from HW3.semantic import analyze
from HW4.ir import lower
from HW4.optimize import optimize
from HW4.runtime import execute


def main():
    module, errors = analyze(Path(__file__).with_name("procedures.fn").read_text(encoding="utf-8"))
    if errors:
        raise ValueError([str(e) for e in errors])
    raw = lower(module)
    programs = (raw, optimize(raw))
    limit = 2**31 - 1
    signed = [-2**31, -1, 0, 1, limit]
    natural = [0, 1, 2, 17, limit]
    cases = {
        "maximum": [(args, (max(args),)) for args in product(signed, repeat=2)],
        "distance": [((a, b), (abs(a-b),)) for a, b in product(natural, repeat=2)],
        "triangle": [((n,), (n*(n+1)//2,)) for n in [0, 1, 2, 10, 100, 65535]],
        "divide": [((a, b), divmod(a, b)) for a, b in
                   [*product(range(32), range(1, 10)), (limit, limit), (limit, limit-1)]],
    }
    for name, examples in cases.items():
        for args, expected in examples:
            for program in programs:
                actual = execute(program, name, args)
                if actual != expected:
                    raise AssertionError((name, args, expected, actual))
        print(f"{name}: {len(examples)} inputs passed on both IR versions")


if __name__ == "__main__":
    main()
