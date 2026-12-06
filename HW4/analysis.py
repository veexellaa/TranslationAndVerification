"""Control flow, backwards liveness and greedy coloring."""
from itertools import combinations


def uses(ins):
    return {arg for arg in ins.args if isinstance(arg, str)}


def cfg(fn):
    return {name: block[-1].labels for name, block in fn.blocks.items()}


def liveness(fn):
    edges = cfg(fn)
    needed, defined = {}, {}
    for label, block in fn.blocks.items():
        read, written = set(), set()
        for ins in block:
            read.update(uses(ins) - written)
            written.update(ins.dst)
        needed[label], defined[label] = read, written
    entry = {label: set() for label in edges}
    out = {label: set() for label in edges}
    while True:
        changed = False
        for label in reversed(fn.blocks):
            out[label] = set().union(*(entry[t] for t in edges[label]))
            before = needed[label] | (out[label] - defined[label])
            if before != entry[label]:
                entry[label] = before
                changed = True
        if not changed:
            return entry, out


def allocation(fn):
    graph = {name: set() for name in fn.types if name.startswith("%")}
    _, live_out = liveness(fn)
    for label, block in fn.blocks.items():
        live = live_out[label].copy()
        for ins in reversed(block):
            # A multi-result instruction writes all its destinations together.
            defs = set(ins.dst) & graph.keys()
            for a in defs:
                for b in (live & graph.keys()) - {a}:
                    graph[a].add(b)
                    graph[b].add(a)
            for a, b in combinations(defs, 2):
                graph[a].add(b)
                graph[b].add(a)
            live.difference_update(ins.dst)
            live.update(uses(ins))
    colors = {}
    for name in sorted(graph, key=lambda n: (-len(graph[n]), int(n[1:]))):
        taken = {colors[n] for n in graph[name] if n in colors}
        colors[name] = next(i for i in range(len(taken) + 1) if i not in taken)
    return {n: sorted(neighbors) for n, neighbors in graph.items()}, colors
