"""Run after scripts/build-rzui.sh in a development checkout."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

from cell_broker import ROOT, command
from test_cell_tool import broker_directory

CLI = ROOT / "build/commands/rzui"
TOOL = ROOT / "commands/rzui/compat/tool.sh"


class Development(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.broker = broker_directory(self)
        self.env = dict(
            os.environ,
            TMPDIR=temp.name,
            RINZU_CELL_UI_TOOL=str(TOOL),
            RINZU_RZUI_TOOL=str(CLI),
            RINZU_RZUI_DEVELOPMENT="1",
        )

    def tearDown(self):
        self.assertEqual(list(self.directory.glob("rzui-*")), [])

    def invoke(self, *args, **options):
        return subprocess.run(
            [CLI, *args],
            env=self.env,
            cwd=self.directory,
            capture_output=True,
            timeout=120,
            **options
        )

    def test_missing_policy(self):
        # No parser profile is available in this empty directory.
        self.env["RINZU_CELL_UI_TOOL"] = str(self.directory / "tool.sh")
        original = (ROOT / "examples/rzui/hello.rzui").read_bytes()
        for verb in ("check", "run"):
            result = self.invoke(verb, "-", input=original)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"parse.sb", result.stderr)
        caps = self.invoke("capabilities", "--json")
        self.assertFalse(json.loads(caps.stdout)["script"]["run"])
        self.assertNotEqual(
            self.invoke(
                "show", "--script", "-", "--trusted", input=original
            ).returncode,
            0,
        )

    def test_static_and_targets(self):
        path = self.directory / "静止 例.rzui"
        path.write_text("""class State { value:String }
fn setup(ctx:rzui.Context) -> State {return State(value:"idle");}
fn onPointer(s:State, event:rzui.Pointer) {
    if event.kind==rzui.down {s.value=event.target;}
}
fn draw(s:State,canvas:rzui.Canvas) {
    canvas.text(0,0,s.value,0xffffff);
    canvas.target("A",0,0,4,2);
    canvas.target("B",1,0,3,2);
}
""")
        with command(
            self,
            [CLI, "run", path],
            env=self.env,
            directory=self.broker,
            cwd=self.directory,
            timeout=120,
        ) as peer:
            peer.open(panel=True)
            peer.frame(pixels=False)
            peer.result()
            peer.quiet()
            peer.send(7, peer.id, 8, 0, 0, 2, 0)
            self.assertTrue(peer.frame(pixels=False).endswith(b"B"))
            peer.result()
            peer.key(53)
            peer.finish()

    def test_unresponsive(self):
        path = self.directory / "waiting.rzui"
        path.write_text("fn draw(canvas:rzui.Canvas) {while true {}}")
        with command(
            self,
            [CLI, "run", path],
            env=self.env,
            directory=self.broker,
            cwd=self.directory,
            timeout=120,
        ) as peer:
            peer.open(panel=True)
            peer.quiet(0.2)
            start = time.monotonic()
            peer.key(53, frame=0)
            peer.finish()
            self.assertLess(time.monotonic() - start, 1.5)


if __name__ == "__main__":
    unittest.main()
