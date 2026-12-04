"""Worst static stack-usage chains from gcc -fcallgraph-info=su output (*.ci under DIR/src), report-only (F3 is gated on the painted stack).
usage: chain.py DIR   (as a module: chains(DIR) -> {entry point: [bytes, chain]})"""
import re, sys, glob


def chains(d):
    nodes, edges = {}, {}
    for f in glob.glob(d + "/src/*.ci"):
        t = open(f).read()
        for m in re.finditer(r'node: \{ title: "([^"]+)" label: "([^"]*)"', t):
            s = re.search(r"(\d+) bytes \((\w+)\)", m.group(2))
            nodes[m.group(1)] = max(nodes.get(m.group(1), 0), int(s.group(1)) if s else 0)
        for m in re.finditer(r'edge: \{ sourcename: "([^"]+)" targetname: "([^"]+)"', t):
            edges.setdefault(m.group(1), set()).add(m.group(2))
    memo = {}

    def depth(n, stk=()):
        if n in memo:
            return memo[n]
        if n in stk:
            return (0, [n])
        best = (0, [])
        for c in edges.get(n, ()):
            if c in nodes:
                dd = depth(c, stk + (n,))
                if dd[0] > best[0]:
                    best = dd
        r = (nodes.get(n, 0) + best[0], [n] + best[1])
        memo[n] = r
        return r

    res = {}
    for n in sorted(nodes):
        if re.match(r"audio_process_(aec|agc|ns)_(process|create|set_config)$", n):
            dd = depth(n)
            res[n] = [dd[0], " > ".join(f"{x}({nodes[x]})" for x in dd[1])]
    return res


if __name__ == "__main__":
    for k, (b, c) in chains(sys.argv[1]).items():
        print(k, b, c)
