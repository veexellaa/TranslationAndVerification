"""Funny frontend and optional executable predicates."""
import re

from HW3.semantic import A, analyze
from HW4.ir import Builder
from HW4.optimize import optimize
from .jvm import classfile


class CheckedBuilder(Builder):
    def __init__(self, decl, formulas):
        self.formulas = formulas
        self.bindings = {}
        self.expanding = set()
        super().__init__(decl)

    def expr(self, e):
        if isinstance(e, A.Var):
            return self.bindings.get(e.name, e.name)
        if isinstance(e, A.Index) and e.array in self.bindings:
            target = self.temp("int")
            self.emit("get", dst=(target,), args=(self.bindings[e.array], self.expr(e.index)))
            return target
        return super().expr(e)

    def condition(self, e, yes, no):
        if isinstance(e, A.Quantifier):
            raise ValueError(f"{e.line}:{e.col}: квантор нельзя исполнить на JVM")
        if isinstance(e, A.FormulaRef):
            if e.name in self.expanding:
                raise ValueError(f"{e.line}:{e.col}: рекурсивная формула {e.name}")
            formula = self.formulas[e.name]
            outer = self.bindings
            self.bindings = {p.name: self.expr(a) for p, a in zip(formula.params, e.args)}
            self.expanding.add(e.name)
            self.condition(formula.body, yes, no)
            self.expanding.remove(e.name)
            self.bindings = outer
            return
        super().condition(e, yes, no)

    def statement(self, s):
        if isinstance(s, (A.Assert, A.Assume)):
            ok, fail = self.label(), self.label()
            self.condition(s.pred, ok, fail)
            self.block = fail
            self.emit("fail", args=(s.line, s.col))
            self.block = ok
            return
        super().statement(s)


def compile_source(text, name, *, runtime_asserts=False, optimize_ir=True, strict=False):
    if not re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", name) or name in {
        "ImmutableIntArray", "FunnyRunner"
    }:
        raise ValueError("Недопустимое или зарезервированное имя класса. Задайте --class-name")
    module, errors = analyze(text, course=not strict)
    if errors:
        raise ValueError("\n".join(map(str, errors)))
    formulas = {d.name: d for d in module.decls if isinstance(d, A.Formula)}
    program = {}
    for decl in module.decls:
        if isinstance(decl, A.Function):
            builder = CheckedBuilder(decl, formulas) if runtime_asserts else Builder(decl)
            program[decl.name] = builder.fn
    return classfile(name, optimize(program) if optimize_ir else program)
