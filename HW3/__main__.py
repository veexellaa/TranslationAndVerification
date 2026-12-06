import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from .semantic import A, Diagnostic, analyze


def render(module, diagnostics):
    options = {"indent": 2, "ensure_ascii": sys.stdout.encoding != "utf-8"}
    def encode(tree):
        return json.dumps({"ast": A.to_dict(tree), "errors": [asdict(d) for d in diagnostics]},
                          **options)

    try:
        return encode(module)
    except RecursionError:
        # A deeply nested block can pass type checking yet exceed the JSON encoder's stack.
        partial = A.Module([], line=module.line, col=module.col)
        for decl in module.decls:
            try:
                encode(A.Module([decl]))
            except RecursionError:
                diagnostics.append(Diagnostic(decl.line, decl.col, "Слишком глубокий AST для вывода JSON",
                                              "output"))
            else:
                partial.decls.append(decl)
        diagnostics.sort(key=lambda d: (d.line, d.col))
        return encode(partial)


def main():
    parser = argparse.ArgumentParser(description="Семантический анализ Funny")
    parser.add_argument("file", nargs="?", type=Path, help="файл UTF-8 (по умолчанию stdin)")
    args = parser.parse_args()
    try:
        source = args.file.read_text(encoding="utf-8-sig") if args.file else sys.stdin.read()
    except (OSError, UnicodeError) as exc:
        parser.exit(2, f"{exc}\n")
    module, diagnostics = analyze(source)
    print(render(module, diagnostics))
    return int(bool(diagnostics))


if __name__ == "__main__":
    sys.exit(main())
