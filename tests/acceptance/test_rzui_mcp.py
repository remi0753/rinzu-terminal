"""Drive the installed stdio server with and without a foreground owner."""

import json
import os
from pathlib import Path
import select
import socket
import subprocess
import tempfile
import unittest

from cell_broker import registered_directory
from test_rzui_discovery import TOPICS, invoke, topic
from test_rzui_owner import CLI, PanelCase, VIEW, command


def rpc(method, ident=None, **params):
    body = dict(jsonrpc="2.0", method=method, params=params)
    if ident is not None:
        body["id"] = ident
    return body


def initialize(version="2025-11-25"):
    return rpc(
        "initialize",
        1,
        protocolVersion=version,
        clientInfo={"name": "local", "version": "1"},
        capabilities={},
    )


def call(name, ident=2, **args):
    return rpc("tools/call", ident, name="ui_" + name, arguments=args)


READY = rpc("notifications/initialized")
PING = rpc("ping", "alive")


def stream(*entries):
    return b"".join(
        json.dumps(v, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
        for v in entries
    )


def value(case, reply, ident=2):
    case.assertEqual((reply["jsonrpc"], reply["id"]), ("2.0", ident))
    body = reply["result"]
    data = body["structuredContent"]
    case.assertEqual(
        body["content"], [{"type": "text", "text": body["content"][0]["text"]}]
    )
    case.assertEqual(json.loads(body["content"][0]["text"]), data)
    case.assertEqual(
        body["isError"],
        data.get("status")
        in {
            "invalid",
            "unavailable",
            "failed",
            "unknown",
            "busy",
            "conflict",
            "cancelled",
            "expired",
            "timeout",
            "disconnected",
        },
    )
    return data


class Stdio(unittest.TestCase):
    def setUp(self):
        work = self.enterContext(tempfile.TemporaryDirectory())
        self.env = dict(
            HOME=work, TMPDIR=work, PATH="/usr/bin:/bin", RINZU_RZUI_TOOL=str(CLI)
        )

    def tearDown(self):
        self.assertFalse(list(Path(self.env["TMPDIR"]).glob("rzui-*")))

    def execute(self, data, expected=0):
        outcome = subprocess.run(
            [CLI, "mcp"], input=data, capture_output=True, env=self.env, timeout=20
        )
        self.assertEqual(outcome.returncode, expected, outcome.stderr[:300])
        if not expected:
            self.assertEqual(outcome.stderr, b"")
        return [json.loads(row) for row in outcome.stdout.splitlines()]

    def exchange(self, *requests):
        replies = self.execute(stream(initialize(), READY, *requests))
        self.assertEqual(replies[0]["result"]["protocolVersion"], "2025-11-25")
        return replies[1:]

    def test_initialize(self):
        rows = self.execute(
            b"{\n"
            + stream(
                rpc("tools/list", 0),
                initialize("next"),
                call("show", 3, ui=VIEW),
                READY,
                PING,
                rpc("other", 4),
                rpc("tools/list", 5),
            )
        )
        self.assertEqual(len(rows), 7)
        self.assertEqual(
            [rows[i]["error"]["code"] for i in (0, 1, 3, 5)],
            [-32700, -32600, -32600, -32601],
        )
        self.assertEqual(rows[4], dict(id="alive", jsonrpc="2.0", result={}))
        self.assertEqual(
            rows[2]["result"]["capabilities"], {"tools": {"listChanged": False}}
        )
        self.assertEqual(rows[2]["result"]["protocolVersion"], "2025-11-25")
        instructions = rows[2]["result"]["instructions"]
        self.assertLessEqual(len(instructions), 512)
        for step in (
            "ui_capabilities",
            "ui_describe",
            "guide",
            "ui_check",
            "ui_ask",
            "ui_show",
            "ui_status",
        ):
            self.assertIn(step, instructions)
        self.assertEqual(
            self.execute(stream(initialize("2025-06-18")))[0]["result"][
                "protocolVersion"
            ],
            "2025-06-18",
        )
        tools = {v["name"]: v for v in rows[6]["result"]["tools"]}
        self.assertEqual(
            set(tools),
            {
                "ui_" + op
                for op in (
                    "capabilities",
                    "describe",
                    "check",
                    "show",
                    "status",
                    "update",
                    "ask",
                    "events",
                    "close",
                )
            },
        )
        self.assertEqual(
            set(tools["ui_describe"]["inputSchema"]["properties"]["topic"]["enum"]),
            TOPICS,
        )
        self.assertEqual(
            {
                name
                for name, tool in tools.items()
                if tool["annotations"]["readOnlyHint"]
            },
            {"ui_capabilities", "ui_describe", "ui_status", "ui_events"},
        )
        if os.environ.get("RZUI_TEST_SCHEMA"):
            from jsonschema import Draft202012Validator

            for tool in tools.values():
                Draft202012Validator.check_schema(tool["inputSchema"])
            for item in topic("examples")["examples"]:
                args = {k: v for k, v in item.items() if k != "name"}
                for name in ("ui_show", "ui_check"):
                    validator = Draft202012Validator(tools[name]["inputSchema"])
                    validator.validate(args)
                    self.assertFalse(validator.is_valid(dict(args, path="/dev/null")))
                    self.assertFalse(validator.is_valid({"script": "", "ui": VIEW}))

    def test_installed_samples(self):
        assets = os.environ.get("RZUI_TEST_ASSETS")
        root = (
            Path(assets) / "rzui"
            if assets
            else Path(__file__).resolve().parents[2] / "examples/rzui-vm"
        )
        examples = sorted(root.glob("*.rzui"))
        self.assertEqual(len(examples), 5)
        alias = Path(self.env["HOME"]) / "bin" / "rzui"
        alias.parent.mkdir()
        # install-rzui --reuse links both commands. Resolve reference files
        # beside the CLI and require the separately installed worker.
        alias.symlink_to(CLI)
        alias.with_name("rzui-vm").symlink_to(CLI.with_name("rzui-vm"))
        self.env["RINZU_RZUI_TOOL"] = str(alias)
        rows = self.exchange(
            call("describe", 2, topic="examples"),
            *(
                call("check", i, script=path.read_text())
                for i, path in enumerate(examples, 3)
            ),
        )
        self.assertEqual(len(rows), 6)
        self.assertEqual(value(self, rows[0]), topic("examples"))
        for i, row in enumerate(rows[1:], 3):
            self.assertEqual(
                value(self, row, i)["status"], "ok", (examples[i - 3], row)
            )

    def test_stale_terminal(self):
        # Two dead listeners must fail without a new reservation.
        for name in ("attach", "query"):
            folder = self.enterContext(registered_directory(query=name == "query"))
            path = str(folder / name)
            with socket.socket(socket.AF_UNIX) as listener:
                listener.bind(path)
                listener.listen()
        caps, show, ask = self.exchange(
            call("capabilities"), call("show", 3, ui=VIEW), call("ask", 4, ui=VIEW)
        )
        direct = json.loads(invoke("capabilities", "--json", env=self.env).stdout)
        self.assertEqual(direct, value(self, caps))
        self.assertEqual(direct["reason"], "stale-socket")
        for num, row in enumerate([show, ask], 3):
            reply = value(self, row, num)
            self.assertEqual(reply["status"], "unavailable")
            self.assertIn("stale", reply["reason"])
        for args in (["status", "stale-id"], ["show", "--ui", "-"]):
            result = invoke(*args, data=json.dumps(VIEW).encode(), env=self.env)
            self.assertEqual(result.returncode, 3)
            self.assertIn("stale", json.loads(result.stdout)["reason"])

    def test_unavailable(self):
        caps, status, run, ask = self.exchange(
            call("capabilities"),
            call("status", 3, id="guess"),
            call("show", 4, script="rzui 2;"),
            call("ask", 5, ui=VIEW),
        )
        details = value(self, caps)
        self.assertFalse(details["available"])
        self.assertEqual(details["script"], {"version": 2, "run": False})
        self.assertNotIn("session", details)
        self.assertEqual(
            details["mcp"],
            dict(
                maxInputBytes=524288,
                maxDepth=24,
                maxNodes=12288,
                partialInputMs=5000,
                maxDelegationMs=3600000,
            ),
        )
        direct = json.loads(invoke("capabilities", "--json", env=self.env).stdout)
        for key in ("mcp", "control", "topics", "limits", "ui", "script"):
            self.assertEqual(details[key], direct[key])
        for i, msg in enumerate((status, run, ask), 3):
            self.assertEqual(value(self, msg, i)["status"], "unavailable")

    def test_describe_and_check(self):
        queries = sorted(TOPICS) + ["..", "/dev/zero"]
        rows = self.exchange(
            *(call("describe", i, topic=name) for i, name in enumerate(queries, 2))
        )
        self.assertEqual(len(rows), len(queries))
        for i, (row, name) in enumerate(zip(rows, queries), 2):
            cli = invoke("describe", name, "--json", env=self.env)
            self.assertEqual(value(self, row, i), json.loads(cli.stdout))
        invalid = topic("diagnostics")["example"]
        samples = [
            {k: v for k, v in item.items() if k != "name"}
            for item in topic("examples")["examples"]
        ]
        samples.append(dict(script=invalid["fixed"]))
        first_invalid_id = 2 + len(samples)
        samples += [
            dict(script=invalid["invalid"]),
            dict(ui=dict(VIEW, version=2)),
            dict(script="rzui 1;\n"),
            dict(script="rzui 2; on draw() { text(1); }"),
            dict(script='rzui 2; on setup() { signal("answer","{}"); } on draw() {}'),
            dict(script='rzui 2; on key(k,m,s) { emitString("key",s); } on draw() {}'),
        ]
        rows = self.exchange(
            *(call("check", i, **args) for i, args in enumerate(samples, 2))
        )
        self.assertEqual(len(rows), len(samples))
        for i, (row, args) in enumerate(zip(rows, samples), 2):
            ui = "ui" in args
            data = json.dumps(args["ui"]) if ui else args["script"]
            cli = invoke(
                "check",
                *(["--ui"] if ui else []),
                "-",
                "--json",
                data=data.encode(),
                env=self.env,
            )
            checked = value(self, row, i)
            self.assertEqual(checked, json.loads(cli.stdout))
            self.assertEqual(
                checked["status"], "ok" if i < first_invalid_id else "invalid"
            )
            self.assertNotIn(self.env["TMPDIR"], str(checked))

    def test_check_explains_who_assigns_the_id(self):
        [row] = self.exchange(
            call("check", id="drawing", script="rzui 2; on draw() {}")
        )
        result = value(self, row)
        self.assertEqual(result["status"], "invalid")
        self.assertIn("ui_show", result["reason"])

    def test_framing(self):
        data = stream(
            initialize(),
            READY,
            call("check", script=topic("diagnostics")["example"]["invalid"]),
        )
        cut = data.index("🌐".encode()) + 1
        with subprocess.Popen(
            [CLI, "mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=self.env,
        ) as child:
            try:
                child.stdin.write(data[:cut])
                child.stdin.flush()
                self.assertTrue(
                    select.select([child.stdout], [], [], 3)[0],
                    "initial response buffered",
                )
                self.assertEqual(json.loads(child.stdout.readline())["id"], 1)
                child.stdin.write(data[cut:])
                child.stdin.flush()
                self.assertTrue(select.select([child.stdout], [], [], 3)[0])
                self.assertEqual(
                    value(self, json.loads(child.stdout.readline()))["diagnostics"][0][
                        "column"
                    ],
                    33,
                )
                self.assertEqual(child.communicate(timeout=4), (b"", b""))
            finally:
                if child.poll() is None:
                    child.kill()
        self.assertEqual(self.execute(b"x" * 524289, 1), [])
        self.assertEqual(self.execute(b'{"oops"')[0]["error"]["code"], -32700)

    def test_rejections(self):
        replies = self.exchange(
            call("check", path="/etc/hosts"),
            call("show", 3, version=1, ui=VIEW),
            call("show", 4, op="close", ui=VIEW),
            call("status", 5, id="a", trusted=True),
            call("run", 6, script="any"),
            call("describe", 7, topic="/etc/hosts"),
        )
        for i in (0, 1, 2, 3, 5):
            self.assertEqual(value(self, replies[i], i + 2)["status"], "invalid")
        self.assertEqual(replies[4]["error"]["code"], -32602)


class ToolCase(PanelCase):
    def exchange(self, *items, read=1):
        return self.send({"rpc": items, "read": read})["replies"]

    def begin(self):
        replies = self.exchange(initialize(), READY, PING, read=2)
        self.assertEqual(replies[1]["id"], "alive")
        self.seq = 10

    def tool(self, name, **args):
        self.seq += 1
        packet = call(name, self.seq, **args)
        reply = value(self, self.exchange(packet)[0], self.seq)
        if "requestId" in reply and self.schema:
            self.schema.validate(reply)
        return reply

    def shutdown(self):
        self.assertEqual(self.send({"rpc": None}), [0, "", ""])


class Conversation(ToolCase):
    def test_foreground_loss(self):
        self.begin()
        entry = self.tool("show", ui=VIEW)
        with self.panel() as peer:
            self.assertEqual(self.send("background"), "foreground")
            self.closed(peer)
            self.assertEqual(
                self.tool("status", id=entry["id"])["status"], "unavailable"
            )
            self.assertEqual(self.tool("show", ui=VIEW, keep=True)["status"], "invalid")
        self.shutdown()
        self.finish()

    def test_approved_updates(self):
        self.finish()
        scene = Path(__file__).parent / "rzui-input/data.rzui"
        self.env["RINZU_RZUI_DEVELOPMENT"] = "1"
        self.start(scene)
        self.begin()
        source = scene.read_text()
        self.assertEqual(
            self.tool("show", script=source + " ")["status"], "unavailable"
        )
        session = self.tool("show", script=source)["id"]
        with self.panel() as peer:
            worker = self.worker()
            for rev, patch in enumerate(
                [{"speed": 0}, {"rows": [{"name": "changed", "x": 0}]}], 1
            ):
                self.write(
                    {
                        "rpc": [
                            call(
                                "update",
                                100 + rev,
                                id=session,
                                ifRevision=rev,
                                data=patch,
                            )
                        ]
                    }
                )
                while True:
                    ready = select.select([peer.reader, self.master], [], [], 4)[0]
                    self.assertTrue(ready)
                    if self.master in ready:
                        answer = value(self, self.line()["replies"][0], 100 + rev)
                        self.assertEqual(
                            (answer["status"], answer["revision"]), ("applied", rev + 1)
                        )
                        break
                    peer.text_frame()
                    peer.result()
                self.assertIn("first" if rev == 1 else "changed", peer.text_frame())
                peer.result()
            self.assertEqual(self.worker(), worker)
            events = self.tool("events", id=session, after=0)["events"]
            self.assertFalse(any(e["source"] == "user" for e in events))
            phases = [
                (e["revision"], e["value"]) for e in events if e.get("name") == "phase"
            ]
            frozen = max(v for r, v in phases if r == 1)
            self.assertGreater(frozen, 0)
            self.assertTrue({2, 3} <= {r for r, _ in phases})
            self.assertEqual({v for r, v in phases if r > 1}, {frozen})
            self.assertEqual(self.tool("close", id=session)["status"], "closed")
            with self.assertRaises(ProcessLookupError):
                os.kill(worker, 0)
        self.shutdown()
        self.finish()

    def test_operations(self):
        self.begin()
        first = self.tool("show", ui=VIEW, requestId="shown")
        self.assertEqual(first["status"], "starting", first)
        session = first["id"]
        with self.panel() as peer:
            # Compare replay data byte for byte across both adapters.
            cli = self.reply(
                {
                    **command("show", "--ui", "-", "--request-id", "shown"),
                    "input": json.dumps(VIEW, separators=(",", ":")),
                }
            )
            self.assertEqual(first, cli)
            self.assertEqual(self.tool("show", ui=VIEW)["status"], "busy")
            state = self.tool("status", id=session, requestId="snapshot")
            self.assertEqual(
                state,
                self.reply(command("status", session, "--request-id", "snapshot")),
            )
            self.assertEqual(state["status"], "active")
            self.assertIsNone(state["displayedFrame"])
            patch = {"rows": [{"id": "b", "cells": ["new"]}, VIEW["rows"][0]]}
            edit = self.tool(
                "update", id=session, ifRevision=1, data=patch, requestId="edit"
            )
            self.assertEqual((edit["status"], edit["revision"]), ("applied", 2))
            self.assertIn("new", peer.text_frame())
            peer.result()
            self.assertEqual(
                edit,
                self.reply(
                    {
                        **command(
                            "update",
                            session,
                            "--if-revision",
                            "1",
                            "--data",
                            "-",
                            "--request-id",
                            "edit",
                        ),
                        "input": json.dumps(patch, separators=(",", ":")),
                    }
                ),
            )
            self.assertEqual(
                self.tool("update", id=session, ifRevision=1, data=patch)["status"],
                "conflict",
            )
            self.assertEqual(
                self.tool("update", id=session, ifRevision=2, data={"rows": [{}]})[
                    "status"
                ],
                "invalid",
            )
            self.assertEqual(self.tool("status", id=session)["revision"], 2)
            peer.key(36)
            peer.text_frame()
            peer.result()
            event = self.tool("events", id=session, after=0, requestId="page")
            self.assertEqual(
                event,
                self.reply(
                    command("events", session, "--after", "0", "--request-id", "page")
                ),
            )
            self.assertEqual(event["events"][-1]["itemId"], "a")
            ended = self.tool("close", id=session, requestId="done")
            self.assertEqual(
                ended, self.reply(command("close", session, "--request-id", "done"))
            )
            self.closed(peer)
        self.assertEqual(self.send("talk"), "conversation")
        self.shutdown()
        self.finish()

    def test_question(self):
        self.begin()
        self.exchange(call("ask", 5, ui=VIEW), read=0)
        with self.panel() as peer:
            self.assertEqual(self.exchange(PING)[0]["id"], "alive")
            peer.key(125)
            peer.text_frame()
            peer.result()
            peer.keys(36, 36)
            peer.text_frame()
            peer.result()
            answer = value(self, self.exchange()[0], 5)
            self.assertEqual(
                (answer["status"], answer["itemId"], answer["source"]),
                ("confirmed", "b", "user"),
            )
            self.closed(peer)
        self.assertEqual(self.tool("ask", ui=VIEW, timeoutMs=0)["status"], "invalid")
        self.shutdown()
        self.finish()

    def test_cancel(self):
        self.begin()
        self.exchange(call("ask", 8, ui=VIEW, requestId="await"), read=0)
        with self.panel() as peer:
            raw = json.dumps(
                dict(op="cancelAsk", requestId="await", version=1)
            ).encode()
            self.assertEqual(self.send({"raw": raw.hex()})["status"], "unknown")
            self.exchange(rpc("notifications/cancelled", requestId="8"), read=0)
            self.assertFalse(select.select([peer.reader], [], [], 0.1)[0])
            self.assertEqual(
                self.exchange(rpc("notifications/cancelled", requestId=8), PING)[0][
                    "id"
                ],
                "alive",
            )
            self.closed(peer)
        self.exchange(call("ask", 9, ui=VIEW), read=0)
        with self.panel() as peer:
            self.shutdown()
            self.closed(peer)
        self.finish()

    def test_invalid_operations(self):
        self.begin()
        cases = [
            (
                "show",
                dict(script="rzui 2; on draw() {}"),
                ("show", "--script", "-"),
                dict(input="rzui 2; on draw() {}"),
            ),
            ("status", dict(id="old"), ("status", "old"), {}),
            ("close", dict(id="old"), ("close", "old"), {}),
            (
                "update",
                dict(id="old", ifRevision=0, data={"x": 1}),
                ("update", "old", "--if-revision", "0", "--data", '{"x":1}'),
                {},
            ),
            (
                "events",
                dict(id="old", after=-1),
                ("events", "old", "--after", "-1"),
                {},
            ),
            (
                "ask",
                dict(ui=VIEW, timeoutMs=120001),
                ("ask", "--ui", "-", "--timeout-ms", "120001"),
                dict(view=VIEW),
            ),
        ]
        for index, (name, args, argv, opts) in enumerate(cases):
            token = f"comparison{index}"
            cli = command(*argv, "--request-id", token)
            cli.update(opts)
            first = self.reply(cli)
            self.assertEqual(self.tool(name, **args, requestId=token), first)
        self.assertFalse(select.select([self.listener], [], [], 0.02)[0])
        self.shutdown()
        self.finish()

    def test_delegation(self):
        self.finish()
        target = str(self.enterContext(registered_directory(query=True)) / "query")
        query = self.enterContext(socket.socket(socket.AF_UNIX))
        query.settimeout(3)
        query.bind(target)
        query.listen()
        self.start(allow="show,status,events", ttl=2800)
        self.begin()
        self.write({"rpc": [call("capabilities")]})
        with query.accept()[0] as conn:
            conn.settimeout(3)
            self.assertEqual(conn.recv(6), b"RZUQ\x01")
            conn.sendall(b"RZUQ\x01\x00\x0d")
        details = value(self, self.line()["replies"][0])
        self.assertTrue(details["available"])
        self.assertFalse(details["session"]["keep"])
        self.assertEqual(
            details["delegation"]["operations"], ["show", "status", "events"]
        )
        entry = self.tool("show", ui=VIEW)
        with self.panel() as peer:
            for name, args in [
                ("close", {"id": entry["id"]}),
                ("ask", {"ui": VIEW}),
                ("update", dict(id=entry["id"], ifRevision=1, data={"rows": []})),
            ]:
                self.assertEqual(self.tool(name, **args)["status"], "unavailable")
            self.assertEqual(self.tool("status", id=entry["id"])["revision"], 1)
            self.closed(peer)
            self.assertEqual(
                self.tool("status", id=entry["id"])["status"], "unavailable"
            )
            self.assertFalse(self.tool("capabilities")["available"])
        self.shutdown()
        self.finish()


if __name__ == "__main__":
    unittest.main()
