"""Semantic analysis over the Funny HW2 AST."""
from dataclasses import dataclass
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "HW2"))
from funny_parser import ast as A
from funny_parser.parser import parse_program
from funny_parser.tokens import Diagnostic


ERROR = "error"
INT = "int"
ARRAY = "int[]"
BOOL = "bool"


@dataclass
class Signature:
    params: list[str]
    result: str | list[str]
    formula: bool = False


class Checker:
    def __init__(self, diagnostics, *, course=False):
        self.course = course
        self.diagnostics = diagnostics
        self.signatures = {"length": Signature([ARRAY], INT)}
        self.readonly = set()

    def error(self, node, message):
        self.diagnostics.append(Diagnostic(node.line, node.col, message, "semantic"))
        return ERROR

    def module(self, module):
        # Collect signatures before bodies so recursive and forward calls work.
        for decl in module.decls:
            if decl.name in self.signatures:
                self.error(decl, f"Повторное объявление '{decl.name}' в модуле")
                continue
            formula = isinstance(decl, A.Formula)
            result = BOOL
            if not formula:
                types = [v.type for v in decl.returns]
                result = types[0] if len(types) == 1 else types
            self.signatures[decl.name] = Signature([v.type for v in decl.params], result, formula)
        checked = []
        for decl in module.decls:
            try:
                self.declaration(decl)
                checked.append(decl)
            except RecursionError:
                self.error(decl, "Слишком глубокая вложенность при проверке типов")
        module.decls = checked

    def declaration(self, decl):
        scope = {}
        self.scope = scope
        self.declare(scope, decl.params)
        self.readonly = set(scope)
        if isinstance(decl, A.Formula):
            self.expected(decl.body, scope, BOOL)
            return
        if decl.requires:
            self.expected(decl.requires, scope, BOOL)
        self.declare(scope, decl.returns)
        if decl.ensures:
            self.expected(decl.ensures, scope, BOOL)
        self.declare(scope, decl.uses)
        self.implicit = decl.uses if self.course and not decl.uses else None
        self.statement(decl.body, scope)
        for var in decl.uses:
            if var.type is None and scope[var.name] is var:
                self.error(var, f"Не удалось вывести тип '{var.name}'")

    def declare(self, scope, variables):
        for var in variables:
            if var.name in scope:
                self.error(var, f"Повторное объявление '{var.name}'")
            else:
                scope[var.name] = var

    def lookup(self, scope, name, node):
        if name not in scope:
            self.error(node, f"Неизвестная переменная '{name}'")
        return scope.get(name)

    def expected(self, expr, scope, expected):
        actual = self.expression(expr, scope)
        if actual == expected:
            return True
        if actual != ERROR:
            self.error(expr, f"Ожидался тип {expected}, получен {actual}")
        return False

    def expression(self, expr, scope, *, multiple=False):
        expr.type = self.infer(expr, scope, multiple)
        return expr.type

    def infer(self, e, scope, multiple):
        if isinstance(e, A.IntLit):
            return INT
        if isinstance(e, A.BoolLit):
            return BOOL
        if isinstance(e, A.Var):
            var = self.lookup(scope, e.name, e)
            if var is None:
                return ERROR
            if var.type is None:
                return self.error(e, f"Тип '{e.name}' ещё не выведен при чтении")
            return var.type
        if isinstance(e, (A.Call, A.FormulaRef)):
            return self.call(e, scope, multiple)
        if isinstance(e, (A.Index, A.ArrayStore)):
            store = isinstance(e, A.ArrayStore)
            var = self.lookup(scope, e.array, e)
            valid = var is not None
            if var and var.type != ARRAY and not (store and var.type is None):
                self.error(e, f"Для '{e.array}' требуется int[], получен {var.type or 'невыведенный тип'}")
                valid = False
            index_ok = self.expected(e.index, scope, INT)
            value_ok = not store or self.expected(e.value, scope, INT)
            return (ARRAY if store else INT) if valid and index_ok and value_ok else ERROR
        if isinstance(e, A.Quantifier):
            inner = scope.copy()
            if self.course and e.var.name not in self.scope:
                # Only a binding from an enclosing quantifier can be shadowed.
                inner.pop(e.var.name, None)
            self.declare(inner, [e.var])
            return BOOL if self.expected(e.body, inner, BOOL) else ERROR
        if isinstance(e, (A.Neg, A.Not)):
            operand = INT if isinstance(e, A.Neg) else BOOL
            return operand if self.expected(e.operand, scope, operand) else ERROR
        if isinstance(e, (A.Binary, A.Compare, A.Logical)):
            operand = BOOL if isinstance(e, A.Logical) else INT
            left = self.expected(e.left, scope, operand)
            right = self.expected(e.right, scope, operand)
            result = INT if isinstance(e, A.Binary) else BOOL
            return result if left and right else ERROR
        raise TypeError(type(e).__name__)

    def call(self, e, scope, multiple):
        signature = self.signatures.get(e.name)
        valid = True
        for i, arg in enumerate(e.args):
            if signature and i < len(signature.params):
                if not self.expected(arg, scope, signature.params[i]):
                    valid = False
            else:
                self.expression(arg, scope)
        if not signature:
            return self.error(e, f"Неизвестная функция или формула '{e.name}'")
        if signature.formula != isinstance(e, A.FormulaRef):
            return self.error(e, f"'{e.name}': здесь требуется " +
                              ("формула" if isinstance(e, A.FormulaRef) else "функция"))
        if len(signature.params) != len(e.args):
            return self.error(e, f"'{e.name}': ожидалось аргументов {len(signature.params)}, получено {len(e.args)}")
        if isinstance(signature.result, list) and not multiple:
            return self.error(e, f"'{e.name}' возвращает несколько значений; требуется кортежное присваивание")
        return signature.result if valid else ERROR

    def statement(self, s, scope):
        if isinstance(s, A.Block):
            for child in s.stmts:
                self.statement(child, scope)
        elif isinstance(s, A.Assign):
            self.assign(s, scope)
        elif isinstance(s, (A.Assert, A.Assume)):
            self.expected(s.pred, scope, BOOL)
        elif isinstance(s, A.If):
            self.expected(s.cond, scope, BOOL)
            self.statement(s.then, scope)
            if s.otherwise:
                self.statement(s.otherwise, scope)
        elif isinstance(s, A.While):
            self.expected(s.cond, scope, BOOL)
            if s.invariant:
                self.expected(s.invariant, scope, BOOL)
            self.statement(s.body, scope)

    def assign(self, s, scope):
        if self.implicit is not None:
            for i, name in enumerate(s.targets):
                if name not in scope:
                    line, col = s.target_positions[i] if s.target_positions else (s.line, s.col)
                    var = A.VarDef(name, None, line=line, col=col)
                    scope[name] = var
                    self.implicit.append(var)
        result = self.expression(s.value, scope, multiple=len(s.targets) > 1)
        types = result if isinstance(result, list) else [result]
        valid = result != ERROR
        if valid and len(types) != len(s.targets):
            self.error(s, f"Целей присваивания {len(s.targets)}, возвращаемых значений {len(types)}")
            valid = False
        pending = {}
        for i, name in enumerate(s.targets):
            pos = s
            if s.target_positions:
                line, col = s.target_positions[i]
                pos = A.Node(line=line, col=col)
            # ArrayStore already resolved its base at this same position.
            var = scope.get(name) if isinstance(s.value, A.ArrayStore) else self.lookup(scope, name, pos)
            if var is None:
                valid = False
            elif name in self.readonly:
                self.error(pos, f"Параметр '{name}' доступен только для чтения")
                valid = False
            elif i < len(types) and types[i] != ERROR:
                expected = pending.get(name, var.type)
                if types[i] not in (INT, ARRAY) or (expected and expected != types[i]):
                    self.error(pos, f"'{name}': ожидался {expected or 'int или int[]'}, получен {types[i]}")
                    valid = False
                else:
                    pending[name] = types[i]
        if valid and not s.recovered:
            for name, typ in pending.items():
                scope[name].type = typ


def analyze(text, *, course=False):
    module, diagnostics = parse_program(text, infer_locals=True, course=course)
    Checker(diagnostics, course=course).module(module)
    diagnostics.sort(key=lambda d: (d.line, d.col))
    return module, diagnostics
