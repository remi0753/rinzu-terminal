"""Verify installed topics, the CLI's read-only query and the VM's actual signatures."""

import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import unittest

from cell_broker import ROOT, registered_directory


TOOLS = Path(os.environ.get("RZUI_VM_TOOLS", ROOT / "build/commands"))
CLI = TOOLS / "rzui"
TOPICS = {
    "guide",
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
    if name == "guide":
        return {
            "version": 1,
            "topic": "guide",
            "markdown": (TOOLS / "skills/rzui-panel/SKILL.md").read_text(),
        }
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
        self.broker = self.enterContext(registered_directory())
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
        for address in (None, str(self.broker / "attach"), str(self.broker / "query")):
            if address:
                self.env["RINZU_CELL_UI_QUERY"] = address
            report = self.caps()
            self.assertFalse(report["available"])
            for key in ("session", "panel", "input", "id", "pid", "directory"):
                self.assertNotIn(key, report)

    def test_legacy_addresses_cannot_redirect(self):
        # An unrelated socket, even one belonging to the parent process,
        # must not receive a single connection via a legacy variable.
        path = str(Path(self.env["HOME"]) / "query")
        with socket.socket(socket.AF_UNIX) as fake:
            fake.bind(path)
            fake.listen()
            fake.setblocking(False)
            self.env.update(
                RINZU_CELL_UI_QUERY=path, RINZU_UI_SOCKET=str(self.broker / "attach")
            )
            self.assertFalse(self.caps()["available"])
            with self.assertRaises(BlockingIOError):
                fake.accept()

    def test_substituted_listener_receives_no_data(self):
        # Register this parent, but make a different same-user process
        # listen at its query path. A pathname alone must not authenticate it.
        path = self.enterContext(registered_directory(query=True)) / "query"
        listen = """
import socket, sys
with socket.socket(socket.AF_UNIX) as server:
    server.bind(sys.argv[1])
    server.listen()
    server.settimeout(4)
    print("ready", flush=True)
    with server.accept()[0] as connection:
        connection.settimeout(2)
        assert connection.recv(1) == b""
"""
        with subprocess.Popen(
            [sys.executable, "-c", listen, str(path)], stdout=subprocess.PIPE
        ) as fake:
            self.assertEqual(fake.stdout.readline(), b"ready\n")
            self.assertEqual(self.caps()["reason"], "denied")
            self.assertEqual(fake.wait(timeout=6), 0)

    def test_untrusted_query_directory(self):
        directory = self.enterContext(registered_directory(query=True))
        with socket.socket(socket.AF_UNIX) as query:
            query.bind(str(directory / "query"))
            query.listen()
            query.setblocking(False)
            directory.chmod(0o755)
            try:
                self.assertEqual(self.caps()["reason"], "denied")
                with self.assertRaises(BlockingIOError):
                    query.accept()
            finally:
                directory.chmod(0o700)

    def test_stale_query(self):
        # A killed terminal leaves a socket inode but no listener. A live
        # attach socket must not be used for discovery or as a fallback.
        path = self.enterContext(registered_directory(query=True)) / "query"
        with socket.socket(socket.AF_UNIX) as query:
            query.bind(str(path))
            query.listen()
        report = self.caps()
        self.assertEqual(report["reason"], "stale-socket")
        self.assertFalse(report["available"])
        self.assertNotIn("session", report)
        self.assertIn("foreground", report["hint"])
        self.assertNotIn(str(self.broker), json.dumps(report))
        self.assertTrue(path.is_socket())

    def test_socket_permission(self):
        path = str(self.enterContext(registered_directory(query=True)) / "query")
        self.assertEqual(self.caps()["reason"], "unreachable")
        with socket.socket(socket.AF_UNIX) as query:
            query.bind(path)
            query.listen()
            result = subprocess.run(
                [
                    "/usr/bin/sandbox-exec",
                    "-p",
                    "(version 1)(allow default)(deny network-outbound)",
                    CLI,
                    "capabilities",
                    "--json",
                ],
                env=self.env,
                capture_output=True,
                timeout=6,
                check=True,
            )
            info = json.loads(result.stdout)
            self.assertEqual(info["reason"], "permission-denied")
            self.assertIn("approval", info["hint"])
            self.assertFalse(info["available"])
            self.assertNotIn("session", info)

    def test_query(self):
        path = str(self.enterContext(registered_directory(query=True)) / "query")
        with socket.socket(socket.AF_UNIX) as query:
            query.bind(path)
            query.listen()
            query.settimeout(3)
            for reply, busy in [
                (b"RZUQ\x01\x00\x05", False),
                (b"RZUQ\x01\x01\x05", True),
                (b"RZUQ\x01\x00\x0d", False),
                (b"RZUQ\x01\x01\x0d", True),
                (b"RZUQ\x01\x00\x15", False),
                (b"RZUQ\x01\x01\x15", True),
                (b"RZUQ\x01\x00\x1d", False),
                (b"RZUQ\x01\x01\x1d", True),
                (b"RZUQ\x01\x00\x2d", False),
                (b"RZUQ\x01\x00\x35", False),
                (b"RZUQ\x01\x01\x3d", True),
                (b"RZUQ\x01\x00\x25", None),
                (b"RZUQ\x01\x00\x1f", None),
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
                    self.assertEqual(
                        result["script"]["run"],
                        busy is not None and bool(reply[-1] & 32),
                    )
                    if busy is not None:
                        self.assertEqual(result["session"]["keep"], bool(reply[-1] & 8))
                        self.assertEqual(
                            result["session"]["application"], bool(reply[-1] & 16)
                        )
                    self.assertNotIn("id", result)
                    self.assertNotIn("fd", result)
                    if busy is None:
                        self.assertNotIn("session", result)

    def test_describe(self):
        for name in TOPICS:
            response = invoke("describe", name, "--json", env=self.env)
            self.assertEqual((response.returncode, response.stderr), (0, b""))
            self.assertEqual(
                json.loads(response.stdout),
                topic("control.schema" if name == "control" else name),
            )
        for name in ("", "../vm.sb", "/dev/zero", "canvas.json", "control.schema"):
            response = invoke("describe", name, "--json", env=self.env)
            self.assertEqual(response.returncode, 2)
            self.assertEqual(json.loads(response.stdout)["status"], "invalid")
            self.assertEqual(response.stderr, b"")

    def test_reference_without_environment(self):
        for name in ("script", "guide"):
            response = invoke("describe", name, "--json", env={})
            self.assertEqual((response.returncode, response.stderr), (0, b""))
            self.assertEqual(json.loads(response.stdout), topic(name))

    def test_help_and_guide(self):
        help_text = invoke("--help", env={})
        self.assertEqual((help_text.returncode, help_text.stderr), (0, b""))
        for command in (
            "rzui mcp",
            "rzui capabilities --json",
            "rzui describe guide --json",
        ):
            self.assertIn(command, help_text.stdout.decode())
        guide = topic("guide")["markdown"]
        for step in (
            "ui_capabilities",
            "ui_describe",
            "ui_check",
            "ui_show",
            "ui_status",
            "ui_ask",
            "ui_close",
        ):
            self.assertIn(step, guide)

    def test_reference(self):
        self.assertEqual(
            {p.name for p in (TOOLS / "spec").iterdir()},
            {
                f"{'control.schema' if name == 'control' else name}.json"
                for name in TOPICS - {"guide"}
            },
        )
        actual = []
        for name in TOPICS - {"control"}:
            entry = topic(name)
            self.assertEqual((entry["topic"], entry["version"]), (name, 1))
            actual += entry.get("hooks", []) + entry.get("functions", [])
            actual += entry.get("developmentOnly", [])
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

    @unittest.skipUnless(os.environ.get("RZUI_TEST_SCHEMA"), "needs jsonschema")
    def test_component_schema(self):
        from jsonschema import Draft202012Validator

        schema = topic("components")["inputSchema"]
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema)
        examples = [
            item["ui"] for item in topic("examples")["examples"] if "ui" in item
        ]
        children = [
            dict(type="button", id="x", label="OK"),
            dict(type="slider", id="y", value=100),
            dict(type="graph", values=[0, 80]),
            dict(type="text", text="説明", wrap=True),
        ]
        view = dict(version=1, type="column", padding=32, gap=1, children=children)
        invalid = [
            dict(view, gap=-1),
            dict(view, onclick="code"),
            dict(view, version=2),
            dict(view, children=examples),
            dict(view, children=[dict(children[0], id="")]),
            dict(view, children=[dict(children[1], value=101)]),
            dict(view, children=[dict(children[0], id="a\tb")]),
            dict(view, children=[dict(children[3], wrap=0)]),
            dict(examples[0], selection="multiple"),
        ]
        for allowed, inputs in ((True, [view, *examples]), (False, invalid)):
            for item in inputs:
                with self.subTest(item=item):
                    self.assertEqual(validator.is_valid(item), allowed)
                    result = invoke(
                        "check",
                        "--ui",
                        "-",
                        env=self.env,
                        data=json.dumps(item).encode(),
                    )
                    self.assertEqual(
                        result.returncode, 0 if allowed else 1, result.stderr
                    )

    def test_unicode_diagnostics(self):
        example = topic("diagnostics")["example"]
        line = example["invalid"].splitlines()[example["line"] - 1]
        self.assertEqual(line.index("circl(") + 1, example["column"])
        invalid = invoke("check", "-", env=self.env, data=example["invalid"].encode())
        self.assertEqual(invalid.returncode, 1)
        location = f"{example['line']}:{example['column']}: {example['code']}"
        self.assertIn(location, invalid.stderr.decode())
        structured = invoke(
            "check", "-", "--json", env=self.env, data=example["invalid"].encode()
        )
        self.assertEqual((structured.returncode, structured.stderr), (2, b""))
        issue = json.loads(structured.stdout)["diagnostics"][0]
        for key in ("code", "line", "column", "topic", "suggestion"):
            self.assertEqual(issue[key], example[key])
        fixed = invoke("check", "-", env=self.env, data=example["fixed"].encode())
        self.assertEqual(fixed.returncode, 0, fixed.stderr)
        self.assertIn(
            example["suggestion"],
            [item["name"] for item in topic(example["topic"])["functions"]],
        )


if __name__ == "__main__":
    unittest.main()
