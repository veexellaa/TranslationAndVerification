"""Independent local rewrites on a copy of the input IR."""
from copy import deepcopy
from dataclasses import replace

from .analysis import liveness, uses
from .runtime import SCALAR, scalar


PASSES = ("const", "algebra", "dce")
REMOVABLE = (SCALAR - {"/"}) | {"mov", "empty", "length"}


def simplify(ins):
    if len(ins.args) == 2:
        a, b = ins.args
        if (ins.op in ("+", "-") and b == 0) or (ins.op in ("*", "/") and b == 1):
            return replace(ins, op="mov", args=(a,))
        if (ins.op == "+" and a == 0) or (ins.op == "*" and a == 1):
            return replace(ins, op="mov", args=(b,))
        if ins.op == "*" and 0 in ins.args:
            return replace(ins, op="mov", args=(0,))
    return ins


def rewrite(block, passes):
    constants = {}
    for i, ins in enumerate(block):
        if "const" in passes:
            args = tuple(constants.get(a, a) for a in ins.args)
            ins = replace(ins, args=args)
            if ins.op in SCALAR and all(not isinstance(a, str) for a in args):
                if ins.op != "/" or args[1] != 0:
                    ins = replace(ins, op="mov", args=(scalar(ins.op, args),))
        if "algebra" in passes:
            ins = simplify(ins)
        for dst in ins.dst:
            constants.pop(dst, None)
        if ins.op == "mov" and not isinstance(ins.args[0], str):
            constants[ins.dst[0]] = ins.args[0]
        block[i] = ins


def eliminate(fn):
    while True:
        _, out = liveness(fn)
        changed = False
        for label, block in fn.blocks.items():
            live = out[label].copy()
            kept = []
            for ins in reversed(block):
                if ins.op in REMOVABLE and live.isdisjoint(ins.dst):
                    changed = True
                    continue
                kept.append(ins)
                live.difference_update(ins.dst)
                live.update(uses(ins))
            block[:] = reversed(kept)
        if not changed:
            return


def optimize(program, passes=PASSES):
    passes = set(passes)
    if passes - set(PASSES):
        raise ValueError(f"Unknown optimization: {passes - set(PASSES)}")
    result = deepcopy(program)
    for fn in result.values():
        for block in fn.blocks.values():
            rewrite(block, passes)
        if "dce" in passes:
            eliminate(fn)
        active = {d for block in fn.blocks.values() for ins in block for d in ins.dst}
        fn.types = {n: t for n, t in fn.types.items() if not n.startswith("%") or n in active}
    return result
