"""Verify installed topics, the CLI's read-only query and the VM's actual signatures."""

import json
import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import unittest

from cell_broker import ROOT
from test_cell_tool import broker_directory


TOOLS = Path(os.environ.get("RZUI_VM_TOOLS", ROOT / "build/commands"))
CLI = TOOLS / "rzui"
TOPICS = {
    "events",
    "components",
    "script",
    "canvas",
    "control",
    "examples",
    "diagnostics",
}


def invoke(*args, data=b"", env=None):
    return subprocess.run(
        [CLI, *args], input=data, capture_output=True, timeout=6, env=env
    )


def topic(name):
    return json.loads((TOOLS / "spec" / f"{name}.json").read_text())


def signatures():
    source = (ROOT / "packages/rzui-vm/src/model.rinzu").read_text()
    rows = re.findall(
        r'name = "(\w+)",\s*args = (\[[^\]]*\]),\s*result = "(\w+)",\s*context = "(\w+)"',
        source,
    )
    return [
        dict(name=n, args=json.loads(a), result=r, context=c) for n, a, r, c in rows
    ]


class Discovery(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.broker = broker_directory(self)
        self.attach = self.enterContext(socket.socket(socket.AF_UNIX))
        self.attach.bind(str(self.broker / "attach"))
        self.attach.listen()
        self.attach.setblocking(False)
        self.env = dict(
            HOME=root,
            TMPDIR=root,
            PATH="/usr/bin:/bin",
            RINZU_RZUI_TOOL=str(CLI),
            RINZU_CELL_UI_TOOL=str(TOOLS / "tool.sh"),
            RINZU_UI_SOCKET=str(self.broker / "attach"),
        )

    def tearDown(self):
        with self.assertRaises(BlockingIOError):
            self.attach.accept()
        self.assertFalse(list(Path(self.env["TMPDIR"]).glob("rzui-*")))

    def caps(self):
        p = invoke("capabilities", "--json", env=self.env)
        self.assertEqual((p.returncode, p.stderr), (0, b""))
        info = json.loads(p.stdout)
        self.assertEqual(info["version"], 1)
        self.assertEqual(set(info["topics"]), TOPICS)
        self.assertEqual(info["script"], {"version": 2, "run": False})
        return info

    def test_old_host(self):
        for address in (None, self.env["RINZU_UI_SOCKET"], str(self.broker / "query")):
            if address:
                self.env["RINZU_CELL_UI_QUERY"] = address
            report = self.caps()
            self.assertFalse(report["available"])
            for key in ("session", "panel", "input", "id", "pid", "directory"):
                self.assertNotIn(key, report)

    def test_query(self):
        path = str(self.broker / "query")
        self.env["RINZU_CELL_UI_QUERY"] = path
        with socket.socket(socket.AF_UNIX) as query:
            query.bind(path)
            query.listen()
            query.settimeout(3)
            for reply, busy in [
                (b"RZUQ\x01\x00\x05", False),
                (b"RZUQ\x01\x01\x05", True),
                (b"RZUQ\x02\x00\x05", None),
                (b"RZUQ\x01\x02\x00", None),
                (b"RZUQ\x01\x00\x05\x00", None),
                (b"", None),
            ]:
                with subprocess.Popen(
                    [CLI, "capabilities", "--json"],
                    env=self.env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                ) as cli:
                    channel, _ = query.accept()
                    with channel:
                        channel.settimeout(2)
                        with channel.makefile("rb") as incoming:
                            self.assertEqual(incoming.read(), b"RZUQ\x01")
                        channel.sendall(reply)
                    out, err = cli.communicate(timeout=3)
                    self.assertEqual((cli.returncode, err), (0, b""))
                    result = json.loads(out)
                    self.assertEqual(result["available"], busy is not None)
                    self.assertEqual(result.get("session", {}).get("busy"), busy)
                    self.assertNotIn("id", result)
                    self.assertNotIn("fd", result)
                    if busy is None:
                        self.assertNotIn("session", result)

    def test_reference(self):
        self.assertEqual(
            {p.name for p in (TOOLS / "spec").iterdir()},
            {
                f"{'control.schema' if name == 'control' else name}.json"
                for name in TOPICS
            },
        )
        actual = []
        for name in TOPICS - {"control"}:
            entry = topic(name)
            self.assertEqual((entry["topic"], entry["version"]), (name, 1))
            actual += entry.get("hooks", []) + entry.get("functions", [])
        expected = signatures()
        self.assertEqual(len(actual), len(expected))
        self.assertGreater(len(expected), 60)
        self.assertEqual(
            {item["name"]: item for item in actual},
            {item["name"]: item for item in expected},
        )
        self.assertEqual(topic("script")["language"], 2)
        self.assertEqual(
            set(topic("control.schema")["$defs"]), {"request", "response", "event"}
        )

    def test_examples(self):
        for sample in topic("examples")["examples"]:
            with self.subTest(example=sample["name"]):
                ui = "ui" in sample
                data = json.dumps(sample["ui"]) if ui else sample["script"]
                args = ["check", "--ui", "-"] if ui else ["check", "-"]
                result = invoke(*args, env=self.env, data=data.encode())
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_unicode_diagnostics(self):
        example = topic("diagnostics")["example"]
        line = example["invalid"].splitlines()[example["line"] - 1]
        self.assertEqual(line.index("circl(") + 1, example["column"])
        invalid = invoke("check", "-", env=self.env, data=example["invalid"].encode())
        self.assertEqual(invalid.returncode, 1)
        location = f"{example['line']}:{example['column']}: {example['code']}"
        self.assertIn(location, invalid.stderr.decode())
        fixed = invoke("check", "-", env=self.env, data=example["fixed"].encode())
        self.assertEqual(fixed.returncode, 0, fixed.stderr)
        self.assertIn(
            example["suggestion"],
            [item["name"] for item in topic(example["topic"])["functions"]],
        )


if __name__ == "__main__":
    unittest.main()
