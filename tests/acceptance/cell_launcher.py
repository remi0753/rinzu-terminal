"""Start a timed UI command in the foreground group of a simulated agent."""

import os
from pathlib import Path
import select
import signal
import sys
import time

directory = Path(os.environ["RINZU_UI_FPS_CAPTURE_DIR"])
with (directory / "stderr").open("wb") as log:
    os.dup2(log.fileno(), 2)


def launch():
    os.environ["RINZU_UI_EXEC_NS"] = str(time.clock_gettime_ns(time.CLOCK_UPTIME_RAW))
    os.execv(sys.argv[1], sys.argv[1:])


if sys.argv[1] in ("--example", "--rzui"):
    script = sys.argv[1] == "--rzui"
    bench = os.environ.get("RINZU_RZUI_BENCH") == "rzui"
    if bench:
        os.environ["RINZU_RZUI_DEVELOPMENT"] = "1"
        os.environ["RINZU_RZUI_METRICS"] = str(directory / "metrics")
        os.environ["RINZU_EVIDENCE_OUTPUT"] = "/dev/null"
    if script:
        os.environ["RINZU_RZUI_TRACE"] = str(directory / "build")
        if bench and sys.argv[-2] == "--field-samples":
            count = int(sys.argv[-1])
            if count not in (60, 1800):
                raise ValueError("unexpected field sample count")
            source = Path(__file__).with_name("field.rzui").read_text()
            path = directory / "field.rzui"
            path.write_text(
                source.replace("let samples = 60;", f"let samples = {count};")
            )
            sys.argv[-2:] = [str(path)]
    # Pass the timestamp to the parent via a pipe, keeping disk I/O off the
    # executable's startup path. Include the cost of the small pipe write.
    read_fd, write_fd = os.pipe()
    child = os.fork()
    if not child:
        os.close(read_fd)
        os.write(write_fd, str(time.clock_gettime_ns(time.CLOCK_UPTIME_RAW)).encode())
        os.execv(sys.argv[2], sys.argv[2:])
    os.close(write_fd)
    stamp = int(os.read(read_fd, 32))
    os.close(read_fd)
    (directory / "startup").write_text('{"exec":%d}' % stamp)
    # A failed focus/escape assertion must not leave the test waiting on a
    # quit-confirmation sheet. Only signal this launcher's own foreground job.
    deadline = time.monotonic() + (160 if script or bench else 12)
    while True:
        done, status = os.waitpid(child, os.WNOHANG)
        if done:
            sys.exit(os.waitstatus_to_exitcode(status))
        if time.monotonic() >= deadline:
            if os.getpgrp() == os.getpid():
                signal.signal(signal.SIGINT, signal.SIG_IGN)
                os.killpg(os.getpgrp(), signal.SIGINT)
            else:
                os.kill(child, signal.SIGINT)
            os.waitpid(child, 0)
            sys.exit(1)
        time.sleep(0.01)

if "--panel" not in sys.argv:
    launch()

# Keep the agent on the original controlling terminal while the child renders.
child = os.fork()
if not child:
    launch()

if select.select([0], [], [], 7)[0] and os.read(0, 80) == b"k\n":
    (directory / "key").touch()

if os.environ.get("RINZU_TERMINAL_CELL_HANDOFF") != "1":
    _, status = os.waitpid(child, 0)
    sys.exit(os.waitstatus_to_exitcode(status))

# The test can switch this dedicated PTY back to the waiting shell while
# the UI peer is still alive. Return the foreground to our group on teardown.
old_group = os.getpgrp()
switched = False
try:
    while True:
        done, status = os.waitpid(child, os.WNOHANG)
        if done:
            sys.exit(os.waitstatus_to_exitcode(status))
        if not switched and (directory / "handoff").exists():
            signal.signal(signal.SIGTTOU, signal.SIG_IGN)
            os.tcsetpgrp(0, os.getsid(0))
            switched = True
            (directory / "switched").touch()
        time.sleep(0.01)
finally:
    if switched:
        os.tcsetpgrp(0, old_group)
        (directory / "reclaimed").touch()
