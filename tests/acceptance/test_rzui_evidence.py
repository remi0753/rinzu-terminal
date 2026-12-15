"""Recheck a local RZUI evidence table without adding it to the checkout."""

from collections import Counter, defaultdict
import csv
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import sys
import unittest

COLUMNS = "run_id,item,case,entry,trial,seed,expected,observed,unit,effects,cleanup,verdict,elapsed_ms"
SUMMARY = re.compile(
    r"^\|\s*`([\w-]+)`\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*`([0-9a-f]{64})`\s*\|$",
    re.M,
)


def source_version(root):
    """Hash the names and bytes of source inputs, including pending additions."""
    paths = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=root,
    )
    digest = sha256()
    for name in sorted(set(paths.split(b"\0")) - {b""}):
        path = root / name.decode()
        if path.is_file():
            digest.update(name + b"\0" + sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def measure(text):
    lines = text.splitlines()
    if not lines or lines[0] != COLUMNS:
        raise ValueError("unexpected evidence schema")
    rows = defaultdict(list)
    counts = defaultdict(Counter)
    keys = set()
    for line in lines[1:]:
        record = next(csv.reader([line], strict=True))
        if len(record) != 13 or not all(record[:12]):
            raise ValueError("missing evidence field")
        key = tuple(record[:6])
        if key in keys:
            raise ValueError(f"duplicate case {key}")
        keys.add(key)
        run, verdict = record[0], record[11]
        if verdict not in ("pass", "fail", "undetermined"):
            raise ValueError("unknown verdict")
        rows[run].append(line + "\n")
        counts[run][verdict] += 1
    return {
        run: (
            len(records),
            counts[run]["pass"],
            counts[run]["fail"],
            counts[run]["undetermined"],
            sha256("".join(records).encode()).hexdigest(),
        )
        for run, records in rows.items()
    }


def verify(text, report, run, version):
    recorded = {}
    for name, total, good, bad, missing, digest in SUMMARY.findall(report):
        if name in recorded:
            raise ValueError("duplicate summary")
        recorded[name] = int(total), int(good), int(bad), int(missing), digest
    if run not in recorded or recorded != measure(text):
        raise ValueError("case counts or hashes differ")
    versions = re.findall(r"^<!-- RZUI-SOURCE (\S+) ([0-9a-f]{64}) -->$", report, re.M)
    if [value for name, value in versions if name == run] != [version]:
        raise ValueError("wrong source revision")
    return recorded[run]


class Evidence(unittest.TestCase):
    row = "sample,8A,keep,cli,1,fixed,ok,ok,status,none,reaped,pass,\n"
    version = "a" * 64

    def setUp(self):
        self.text = COLUMNS + "\n" + self.row
        digest = sha256(self.row.encode()).hexdigest()
        self.report = (
            f"<!-- RZUI-SOURCE sample {self.version} -->\n"
            f"| `sample` | 1 | 1 | 0 | 0 | `{digest}` |"
        )

    def test_exact(self):
        self.assertEqual(verify(self.text, self.report, "sample", self.version)[1], 1)

    def test_invalid(self):
        for name, text, version in (
            ("missing", COLUMNS + "\n", self.version),
            ("duplicate", self.text + self.row, self.version),
            ("altered", self.text.replace("fixed", "other"), self.version),
            ("version", self.text, "b" * 64),
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                verify(text, self.report, "sample", version)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--verify"]:
        checkout = Path(__file__).resolve().parents[2]
        folder = checkout / "docs/design"
        summary = verify(
            (folder / "measurements/rzui-safety.csv").read_text(),
            (folder / "rzui-results.md").read_text(),
            sys.argv[2],
            source_version(checkout),
        )
        print(sys.argv[2], *summary)
    else:
        unittest.main()
