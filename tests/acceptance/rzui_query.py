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
    assert info["script"] == {"version": 2, "run": False}
    assert info["panel"]["modes"] == ["cells", "rgba", "layers"]
    assert not ({"id", "pid", "cwd", "fd", "peer", "path"} & info.keys())
    return info


def probes():
    query = os.environ["RINZU_CELL_UI_QUERY"]
    assert query != os.environ["RINZU_UI_SOCKET"]
    for message, expected in [
        (b"RZUQ\x01", b"RZUQ\x01\x00\x0d"),
        (b"RZUQ\x02", b""),
        (b"RZUI\x01", b""),
        (b"RZUQ\x01" * 2, b""),
    ]:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(2)
            client.connect(query)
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
    legacy = dict(os.environ)
    legacy.pop("RINZU_CELL_UI_QUERY")
    denied = call("capabilities", "--json", env=legacy)
    assert (
        not denied["available"]
        and "session" not in denied
        and denied["reason"] == "no-query"
    )
    other = call("capabilities", "--json", detach=True)
    assert (
        not other["available"]
        and other["reason"] == "denied"
        and "session" not in other
    )
    legacy["RINZU_CELL_UI_QUERY"] = os.environ["RINZU_UI_SOCKET"]
    assert not call("capabilities", "--json", env=legacy)["available"]


def mcp(busy, session=None, delegate=False):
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
    process = subprocess.run(command, input=data, capture_output=True, timeout=6)
    assert process.returncode == 0, process.stderr
    replies = [json.loads(row) for row in process.stdout.splitlines()]
    info = replies[1]["result"]["structuredContent"]
    assert info["available"] and info["session"]["busy"] is busy, info
    if delegate:
        assert info["delegation"]["operations"] == ["status"], info
        assert not info["session"]["keep"], info
    if session:
        state = replies[2]["result"]["structuredContent"]
        assert state["status"] == ("unknown" if delegate else "active"), state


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
    if sys.argv[1] == "first":
        first()
    else:
        second()
except Exception:
    publish("failure", traceback.format_exc())
    raise
