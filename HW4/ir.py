"""Typed three-address IR and lowering from a checked Funny module."""
from dataclasses import dataclass, field

from HW3.semantic import A


@dataclass
class Instruction:
    op: str
    dst: tuple[str, ...] = ()
    args: tuple[str | int | bool, ...] = ()
    labels: tuple[str, ...] = ()
    callee: str | None = None


@dataclass
class Function:
    params: list[str]
    returns: list[str]
    types: dict[str, str]
    blocks: dict[str, list[Instruction]] = field(default_factory=dict)


def i32(value):
    return (value + 2**31) % 2**32 - 2**31


class Builder:
    def __init__(self, decl):
        variables = decl.params + decl.returns + decl.uses
        self.fn = Function([v.name for v in decl.params], [v.name for v in decl.returns],
                           {v.name: v.type for v in variables})
        self.block = self.label()
        self.counter = 0
        for var in decl.returns + decl.uses:
            if var.type == "int[]":
                self.emit("empty", dst=(var.name,))
            else:
                self.emit("mov", dst=(var.name,), args=(0,))
        self.statement(decl.body)
        self.emit("ret", args=tuple(self.fn.returns))

    def label(self):
        label = f"B{len(self.fn.blocks)}"
        self.fn.blocks[label] = []
        return label

    def temp(self, typ):
        name = f"%{self.counter}"
        self.counter += 1
        self.fn.types[name] = typ
        return name

    def emit(self, op, **fields):
        self.fn.blocks[self.block].append(Instruction(op, **fields))

    def call(self, expr):
        args = tuple(self.expr(a) for a in expr.args)
        types = expr.type if isinstance(expr.type, list) else [expr.type]
        dst = tuple(self.temp(t) for t in types)
        if expr.name == "length":
            self.emit("length", dst=dst, args=args)
        else:
            self.emit("call", dst=dst, args=args, callee=expr.name)
        return dst

    def expr(self, e):
        if isinstance(e, A.IntLit):
            return i32(e.value)
        if isinstance(e, A.BoolLit):
            return e.value
        if isinstance(e, A.Var):
            return e.name
        if isinstance(e, A.Call):
            return self.call(e)[0]
        if isinstance(e, (A.Binary, A.Compare)):
            op, args = e.op, (self.expr(e.left), self.expr(e.right))
        elif isinstance(e, A.Neg):
            op, args = "neg", (self.expr(e.operand),)
        elif isinstance(e, A.Index):
            op, args = "get", (e.array, self.expr(e.index))
        elif isinstance(e, A.ArrayStore):
            op, args = "set", (e.array, self.expr(e.index), self.expr(e.value))
        else:
            raise TypeError(type(e).__name__)
        dst = self.temp(e.type)
        self.emit(op, dst=(dst,), args=args)
        return dst

    def condition(self, e, yes, no):
        if isinstance(e, A.Not):
            self.condition(e.operand, no, yes)
        elif isinstance(e, A.Logical):
            rhs = self.label()
            targets = {"and": (rhs, no), "or": (yes, rhs), "->": (rhs, yes)}
            self.condition(e.left, *targets[e.op])
            self.block = rhs
            self.condition(e.right, yes, no)
        else:
            self.emit("br", args=(self.expr(e),), labels=(yes, no))

    def statement(self, s):
        if isinstance(s, A.Block):
            for child in s.stmts:
                self.statement(child)
        elif isinstance(s, A.Assign):
            values = self.call(s.value) if len(s.targets) > 1 else (self.expr(s.value),)
            for name, value in zip(s.targets, values):
                self.emit("mov", dst=(name,), args=(value,))
        elif isinstance(s, A.If):
            yes, end = self.label(), self.label()
            no = self.label() if s.otherwise else end
            self.condition(s.cond, yes, no)
            self.block = yes
            self.statement(s.then)
            self.emit("jmp", labels=(end,))
            if s.otherwise:
                self.block = no
                self.statement(s.otherwise)
                self.emit("jmp", labels=(end,))
            self.block = end
        elif isinstance(s, A.While):
            head, body, end = self.label(), self.label(), self.label()
            self.emit("jmp", labels=(head,))
            self.block = head
            self.condition(s.cond, body, end)
            self.block = body
            self.statement(s.body)
            self.emit("jmp", labels=(head,))
            self.block = end
        elif not isinstance(s, (A.Assert, A.Assume)):
            raise TypeError(type(s).__name__)


def lower(module):
    return {d.name: Builder(d).fn for d in module.decls if isinstance(d, A.Function)}
