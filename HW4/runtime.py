"""Reference execution semantics shared by the interpreter and constant folder."""
import operator

from .ir import i32


COMPARE = {"==": operator.eq, "!=": operator.ne, "<": operator.lt, "<=": operator.le,
           ">": operator.gt, ">=": operator.ge}
ARITH = {"+": operator.add, "-": operator.sub, "*": operator.mul}
SCALAR = set(COMPARE) | set(ARITH) | {"neg", "/"}


def scalar(op, args):
    if op in COMPARE:
        return COMPARE[op](*args)
    if op in ARITH:
        return i32(ARITH[op](*args))
    if op == "neg":
        return i32(-args[0])
    a, b = args
    quotient = abs(a) // abs(b)
    return i32(-quotient if (a < 0) != (b < 0) else quotient)


def execute(program, name, args):
    fn = program[name]
    if len(args) != len(fn.params):
        raise ValueError(f"{name}: expected {len(fn.params)} arguments")
    env = {p: tuple(map(i32, v)) if fn.types[p] == "int[]" else i32(v)
           for p, v in zip(fn.params, args)}
    label = "B0"
    while True:
        for ins in fn.blocks[label]:
            vals = tuple(env[v] if isinstance(v, str) else v for v in ins.args)
            op = ins.op
            if op == "ret":
                return vals
            if op == "jmp":
                label, = ins.labels
                break
            if op == "br":
                label = ins.labels[0 if vals[0] else 1]
                break
            if op == "call":
                env.update(zip(ins.dst, execute(program, ins.callee, vals)))
                continue
            if op in SCALAR:
                result = scalar(op, vals)
            elif op == "mov":
                result, = vals
            elif op == "empty":
                result = ()
            elif op == "length":
                result = len(vals[0])
            elif op in ("get", "set"):
                array, index = vals[:2]
                if index < 0:
                    raise IndexError(index)
                if op == "get":
                    result = array[index]
                else:
                    result = array[:index] + (0,) * max(0, index - len(array)) + (vals[2],) + array[index+1:]
            else:
                raise ValueError(f"unknown instruction {op}")
            env[ins.dst[0]] = result
