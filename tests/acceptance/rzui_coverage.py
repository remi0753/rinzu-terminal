"""Measure RZUI validation branches in a disposable build.

Run with python3 tests/acceptance/rzui_coverage.py. JSON on stdout includes
source positions, per-entry hits and hashes of all fixed verdicts. Counts
include constant loop conditions and exclude individual Boolean operands.
"""

from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
# Use stable range boundaries, counting unvisited decisions in the denominator.
# Scope is parsing and validation, excluding rendering and event dispatch.
SCOPES = {
    **{
        f"rzui-vm/src/{name}.rinzu": ("", "")
        for name in ("lexer", "parser", "model", "bytecode", "verify")
    },
    "rzui-runtime/src/widgets.rinzu": ("", ""),
    "rzui-runtime/src/components.rinzu": ("    fn replace(", "    private fn meter("),
    "rzui/src/messages.rinzu": ("", "fn status("),
    "rzui-runtime/src/protocol.rinzu": ("class Reader {", "fn readRequest("),
    "rzui-runtime/src/runtime.rinzu": ("fn receive(", "\nexport "),
}
ENTRIES = ("source", "instructions", "ui", "update", "reply")

# Record the result of the original expression exactly once, including
# short-circuit evaluation. Throwing before a result hits neither edge.
PROBES = """
fn rzHit(edge: Int) nothrow {
    try {
        let logged = rinzu.stdio.writeLine(f"EDGE {edge}");
    }
    catch errors {
        panic("coverage output failed");
    }
}

fn rzDecision(edge: Int, value: Bool) nothrow -> Bool {
    if value {
        rzHit(edge);
    }
    else {
        rzHit(edge + 1);
    }
    return value;
}
"""


def instrument(text, name, edges):
    first, last = SCOPES[name]
    start = text.index(first) if first else 0
    stop = text.index(last, start) if last else len(text)
    lines = text[start:stop].splitlines(keepends=True)
    offset = text.count("\n", 0, start) + 1
    suffixes = defaultdict(str)
    for index, line in enumerate(lines):
        match = re.match(r"^( *)(?:else )?(if|while|for|case) ", line)
        if not match:
            continue
        indent, kind = match.groups()
        edge = len(edges)
        location = f"{name}:{index + offset}:{kind}"
        if kind == "case":
            if not line.rstrip().endswith((": {", ": {}")):
                raise ValueError(location)
            edges.append(location)
            lines[index] = line.replace(": {", f": {{ rzHit({edge}); ")
        elif kind == "for":
            # Body and normal fall-through are different edges. An early
            # return from the body does not hit the fall-through probe.
            if not line.endswith(" {\n"):
                raise ValueError(location)
            end = lines.index(indent + "}\n", index + 1)
            edges.extend([location + ":body", location + ":exit"])
            suffixes[index] += f"{indent}    rzHit({edge});\n"
            suffixes[end] += f"{indent}rzHit({edge + 1});\n"
        else:
            end = index
            while not lines[end].endswith(" {\n"):
                if lines[end].rstrip().endswith((";", "}", "{")):
                    raise ValueError(location)
                end += 1
            edges.extend([location + ":true", location + ":false"])
            lines[index] = (
                line[: match.end()] + f"rzDecision({edge}, " + line[match.end() :]
            )
            lines[end] = lines[end][:-3] + ") {\n"
    body = "".join(line + suffixes[i] for i, line in enumerate(lines))
    return "import rinzu.stdio;\n" + text[:start] + body + text[stop:] + PROBES


def build(folder):
    edges = []
    sources = []
    for package in ("rzui", "rzui-vm", "rzui-runtime", "rzui-drawing", "cell-ui"):
        shutil.copytree(
            ROOT / "packages" / package,
            folder / "packages" / package,
            ignore=shutil.ignore_patterns("build", ".rinzu", "rinzu.lock", "*.dylib"),
        )
    for name in SCOPES:
        path = folder / "packages" / name
        path.write_text(instrument(path.read_text(), name, edges))
        sources.append(path)
    fixture = ROOT / "tests/acceptance/rzui-state"
    project = folder / "tests/acceptance/rzui-state"
    (project / "src").mkdir(parents=True)
    shutil.copyfile(fixture / "rinzu.toml", project / "rinzu.toml")
    body = (fixture / "tests/inputs.test.rinzu").read_text()
    body = body[: body.index("\nfn main()")].replace("import rinzu.testing;\n", "")
    body = body.replace("rinzu.testing.assertTrue(", "requireOutcome(")
    main = project / "src/main.rinzu"
    main.write_text(
        body
        + """
fn requireOutcome(ok: Bool, message: String) throws(Error) {
    if !ok {
        throw error(1, message);
    }
}

async fn main() nothrow {
    try {
        corpus();
        targeted();
    }
    catch [problem: Error, ...rest] {
        let status = rinzu.process.setExitStatus(1);
        try {
            let logged = rinzu.process.writeErrorLine(problem.message);
        }
        catch errors {}
    }
}
"""
    )
    sources.append(main)
    for mode in ("--write", "--check"):
        subprocess.run(["rinzu", "fmt", mode, *sources], check=True, stdout=sys.stderr)
    subprocess.run(
        [ROOT / "scripts/build-cell-ui.sh", folder / "packages/cell-ui"], check=True
    )
    executable = folder / "probe"
    subprocess.run(
        ["rinzu", "build", project, "--output", executable],
        check=True,
        stdout=sys.stderr,
    )
    return executable, edges


def report(executable, edges):
    reached = defaultdict(set)
    decisions = {}
    examples = {}
    current = None
    env = {**os.environ, "RZUI_TEST_SOAK": "", "RZUI_TEST_BATCH": "1"}
    with subprocess.Popen(
        [executable], stdout=subprocess.PIPE, text=True, env=env
    ) as process:
        for line in process.stdout:
            if line.startswith("RZUI-ENTRY "):
                current = line.strip().split()[1]
            elif line.startswith("RZUI-EXTRA "):
                current = "extra-" + line.split()[1]
            elif line.startswith("RZUI-CHECKED "):
                _, label, valid, invalid = line.split()
                if current != "extra-" + label or min(int(valid), int(invalid)) < 1:
                    raise ValueError(label)
                examples[label] = [int(valid), int(invalid)]
                current = None
            elif line.startswith("EDGE ") and current:
                reached[current].add(edges[int(line[5:])])
            elif line.startswith("RZUI-OUTCOMES "):
                _, label, *words = line.split()
                bits = "".join(format(int(word), "032b") for word in words)
                if len(bits) != 1024 or label in decisions or label != current:
                    raise ValueError(label)
                decisions[label] = hashlib.sha256(bits.encode()).hexdigest()
                current = None
        if (
            process.wait()
            or set(decisions) != set(ENTRIES)
            or set(examples) != set(ENTRIES)
            or not all(reached[key] and reached["extra-" + key] for key in ENTRIES)
        ):
            raise RuntimeError("incomplete coverage run")
    all_hits = set().union(*reached.values())
    baseline = set().union(*(reached[name] for name in ENTRIES))
    if all_hits == baseline:
        raise RuntimeError("the structured examples covered no additional branches")
    return {
        "baseline": len(baseline),
        "examples": examples,
        "decisions": decisions,
        "edges": edges,
        "hits": {key: sorted(hits) for key, hits in reached.items()},
        "covered": len(all_hits),
        "total": len(edges),
        "missed": sorted(set(edges) - all_hits),
    }


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="rzui-coverage-") as work:
        print(json.dumps(report(*build(Path(work))), sort_keys=True))
