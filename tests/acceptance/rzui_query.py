"""Drive the signed CLI from two actual foreground jobs in a test workspace."""

import array
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import traceback

from cell_broker import terminal_stream

ROOT = Path(sys.argv[2])
CLI = os.environ["RINZU_RZUI_TOOL"]
VIEW = {"version": 1, "type": "text", "text": "query fixture"}


def publish(key, text="ok"):
    temporary = ROOT / (key + ".new")
    temporary.write_text(text)
    temporary.rename(ROOT / key)


def wait(key):
    end = time.monotonic() + 24
    while time.monotonic() < end:
        if (ROOT / key).exists():
            return
        time.sleep(0.01)
    raise TimeoutError(key)


def call(*args, env=None, status=0, data=None, detach=False):
    process = subprocess.run(
        [CLI, *args],
        input=data,
        capture_output=True,
        env=env,
        timeout=4,
        start_new_session=detach,
    )
    if process.returncode != status:
        raise AssertionError((args, process.returncode, process.stdout, process.stderr))
    return json.loads(process.stdout)


def capabilities(busy):
    info = call("capabilities", "--json")
    assert info["available"] and info["session"]["busy"] is busy, info
    assert info["session"]["slots"] == 1 and info["session"]["keep"] is True
    assert info["script"] == {"version": 2, "run": "RINZU_RZUI_OWNER" not in os.environ}
    assert info["panel"]["modes"] == ["cells", "rgba", "layers"]
    assert not ({"id", "pid", "cwd", "fd", "peer", "path"} & info.keys())
    return info


def probes():
    assert "RINZU_CELL_UI_QUERY" not in os.environ
    assert "RINZU_UI_SOCKET" not in os.environ
    for message, expected in [
        (b"RZUQ\x01", b"RZUQ\x01\x00\x2d"),
        (b"RZUQ\x02", b""),
        (b"RZUI\x01", b""),
        (b"RZUQ\x01" * 2, b""),
    ]:
        with terminal_stream(query=True) as client:
            client.settimeout(2)
            client.sendall(message)
            client.shutdown(socket.SHUT_WR)
            try:
                response, rights, flags, _ = client.recvmsg(
                    32, socket.CMSG_SPACE(array.array("i").itemsize * 2)
                )
            except ConnectionResetError:
                response, rights, flags = b"", [], 0
            assert (
                not rights and not flags & socket.MSG_CTRUNC and response == expected
            ), (response, rights, flags)
    for _ in range(12):
        capabilities(False)
    other = call("capabilities", "--json", detach=True)
    assert (
        not other["available"]
        and other["reason"] == "denied"
        and "session" not in other
    )
    stale = dict(
        os.environ,
        RINZU_CELL_UI_QUERY="/missing/query",
        RINZU_UI_SOCKET="/missing/attach",
    )
    assert call("capabilities", "--json", env=stale)["available"]


def mcp(busy, session=None, delegate=False, isolated=False):
    # One server in the foreground group and one with no controlling tty.
    # The latter gets only the explicitly requested subject and operations.
    command = [CLI, "mcp"]
    if delegate:
        command = [
            CLI,
            "delegate",
            "--allow",
            "status",
            "--ttl-ms",
            "5000",
            "--",
            *command,
        ]
    messages = [
        {
            "id": 1,
            "method": "initialize",
            "params": {
                "clientInfo": {"name": "query", "version": "1"},
                "protocolVersion": "2025-11-25",
                "capabilities": {},
            },
        },
        {"method": "notifications/initialized"},
        {
            "id": 2,
            "method": "tools/call",
            "params": {"name": "ui_capabilities", "arguments": {}},
        },
    ]
    if session:
        messages.append(
            {
                "id": 3,
                "method": "tools/call",
                "params": {"name": "ui_status", "arguments": {"id": session}},
            }
        )
    data = b"".join(
        json.dumps(dict(jsonrpc="2.0", **packet)).encode() + b"\n"
        for packet in messages
    )
    process = subprocess.run(
        command,
        input=data,
        capture_output=True,
        timeout=6,
        preexec_fn=os.setpgrp if isolated else None,
        env={} if isolated else None,
    )
    assert process.returncode == 0, process.stderr
    replies = [json.loads(row) for row in process.stdout.splitlines()]
    info = replies[1]["result"]["structuredContent"]
    assert info["available"] and info["session"]["busy"] is busy, info
    if isolated:
        assert info["session"]["application"] and not info["session"]["keep"], info
    if delegate:
        assert info["delegation"]["operations"] == ["status"], info
        assert not info["script"]["run"], info
        assert not info["session"]["keep"], info
    if session:
        state = replies[2]["result"]["structuredContent"]
        assert state["status"] == ("unknown" if delegate else "active"), state


def application():
    """An ordinary foreground program with no rzui launcher or owner."""
    assert "RINZU_RZUI_OWNER" not in os.environ
    assert "RINZU_UI_SOCKET" not in os.environ
    assert "RINZU_CELL_UI_QUERY" not in os.environ
    assert capabilities(False)["session"]["application"]
    # Even after the owner's socket has been withdrawn, a restricted
    # child cannot switch to its grandparent's implicit display channel.
    subprocess.run(
        [
            CLI,
            "delegate",
            "--allow",
            "status",
            "--ttl-ms",
            "300",
            "--",
            sys.executable,
            __file__,
            "expired",
            str(ROOT),
        ],
        check=True,
        timeout=6,
    )
    assert (ROOT / "expired").read_text() == "ok"
    info = call("capabilities", "--json", env={}, detach=True)
    assert info["available"] and info["session"]["application"], info
    assert not info["session"]["keep"] and info["script"]["run"]
    view = {
        "version": 1,
        "type": "table",
        "selection": "single",
        "columns": ["title"],
        "rows": [{"id": "a", "cells": ["ordinary application"]}],
    }
    data = json.dumps(view).encode()

    def start():
        shown = call("show", "--ui", "-", data=data, env={}, detach=True)
        assert shown["status"] == "starting", shown
        key = shown["id"]
        for _ in range(80):
            state = call("status", key, env={}, detach=True)
            if state["status"] == "active":
                assert state["acceptedFrame"] > 0, state
                return key
            time.sleep(0.03)
        raise AssertionError(state)

    def released():
        for _ in range(80):
            if not call("capabilities", "--json", detach=True)["session"]["busy"]:
                return
            time.sleep(0.03)
        raise AssertionError("application panel still reserved")

    key = start()
    assert (
        call("show", "--ui", "-", data=data, detach=True, status=4)["status"] == "busy"
    )
    assert call("status", "--keep", key, status=3)["status"] == "unavailable"
    stale = dict(os.environ, RINZU_RZUI_OWNER="/missing/attach.agent-1")
    assert call("close", key, env=stale, status=3)["status"] == "unavailable"
    mcp(True, key, isolated=True)
    change = {"rows": [{"id": "b", "cells": ["updated"]}]}
    applied = call(
        "update", key, "--if-revision", "1", "--data", json.dumps(change), detach=True
    )
    assert applied["status"] == "applied" and applied["revision"] == 2, applied
    assert "events" in call("events", key, "--after", "0", detach=True)
    assert call("close", key, detach=True)["status"] == "closed"
    released()
    # A generated drawing uses the same foreground control channel. Its
    # selection is for local navigation and never a reply to the caller.
    source = b"""rzui 2;
    on setup() { number("speed", 1.0, 0.0, 2.0); }
    on draw() {
        text(0,0,"drawing",#ffffff);
        target("local",0,0,3,1);
        selection("local",1);
    }
    """
    shown = call("show", "--script", "-", data=source, env={}, detach=True)
    assert shown["status"] == "starting"
    drawing = shown["id"]
    for _ in range(80):
        state = call("status", drawing, env={}, detach=True)
        if state["status"] != "starting":
            break
        time.sleep(0.03)
    assert state["status"] == "active" and state["acceptedRevision"] == 1, state
    assert not {"selection", "inputs", "schema", "acceptedFrame"} & state.keys()
    assert call("events", drawing, "--after", "0", detach=True)["events"] == []
    assert call("close", drawing, detach=True)["status"] == "closed"
    released()
    timed = call(
        "ask", "--ui", "-", "--timeout-ms", "650", data=data, detach=True, status=6
    )
    assert timed["status"] == "timeout", timed
    released()
    # Exit with an active panel. The next foreground program cannot
    # inherit the app's display, even when it knows the ID.
    publish("application-id", start())
    publish("application")


def expired():
    time.sleep(0.55)
    assert not Path(os.environ.pop("RINZU_RZUI_OWNER")).exists()
    os.environ.pop("RINZU_RZUI_DELEGATED")
    info = call("capabilities", "--json")
    assert not info["available"] and info["reason"] == "denied", info
    show = call("show", "--ui", "-", data=json.dumps(VIEW).encode(), status=3)
    assert show["status"] == "unavailable", show
    publish("expired")


def successor():
    available = False
    for _ in range(80):
        if not call("capabilities", "--json")["session"]["busy"]:
            available = True
            break
        time.sleep(0.03)
    assert available
    key = (ROOT / "application-id").read_text()
    assert call("status", key, detach=True, status=3)["status"] == "unavailable"
    publish("released")


def first():
    probes()
    mcp(False)
    mcp(False, delegate=True)
    publish("idle")
    wait("proceed")
    capabilities(False)
    show = call("show", "--ui", "-", data=json.dumps(VIEW).encode())
    ident = show["id"]
    for _ in range(30):
        report = call("status", ident)
        if report["status"] == "active":
            break
        time.sleep(0.03)
    assert report["status"] == "active", report
    for _ in range(6):
        capabilities(True)
    assert (
        call("show", "--ui", "-", data=json.dumps(VIEW).encode(), status=4)["status"]
        == "busy"
    )
    mcp(True, ident)
    mcp(True, ident, delegate=True)
    publish("busy")
    wait("release")
    status = call("close", ident)
    assert status["status"] == "closed", status
    for _ in range(50):
        if not call("capabilities", "--json")["session"]["busy"]:
            break
        time.sleep(0.02)
    capabilities(False)
    mcp(False)
    publish("done")


def second():
    for _ in range(6):
        capabilities(False)
    publish("other")


try:
    if sys.argv[1] == "application":
        application()
    elif sys.argv[1] == "expired":
        expired()
    elif sys.argv[1] == "successor":
        successor()
    elif sys.argv[1] == "first":
        first()
    else:
        second()
except Exception:
    publish("failure", traceback.format_exc())
    raise
