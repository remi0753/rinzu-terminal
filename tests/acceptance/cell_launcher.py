"""Start a timed UI command in the foreground group of a simulated agent."""

import json
import os
import select
import signal
import subprocess
import sys
import time
from pathlib import Path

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
        if bench and sys.argv[4:5] == ["--compare"]:
            from rzui_trials import prepare

            root, sample, condition, number = sys.argv[5:]
            if sample in ("control-cli", "control-mcp"):
                from profile_rzui_control import launch_owner

                launch_owner(Path(sys.argv[2]), Path(root), sample, condition, number)
            sys.argv[4:] = [
                prepare(
                    directory,
                    Path(sys.argv[2]),
                    Path(root),
                    sample,
                    condition,
                    number,
                )
            ]
        if bench and sys.argv[-2] == "--startup":
            mode = sys.argv[-1]
            path = directory.parent / f"{mode}.rzui"
            label = time.monotonic_ns() if mode == "edited" else "identical"
            if mode == "edited" or not path.exists():
                path.write_text(
                    f'rzui 2; on draw() {{ text(1,1,"{label}",#75dbce); }}\n'
                )
            sys.argv[-2:] = [str(path)]
            if mode == "checked":
                started = time.clock_gettime_ns(time.CLOCK_UPTIME_RAW)
                subprocess.run([sys.argv[2], "check", path], check=True)
                (directory / "check").write_text(str(started))
        if bench and sys.argv[-2] == "--realtime":
            from rzui_simulation import instrument

            os.environ["RINZU_RZUI_FRAME_DETAIL"] = "1"
            probe = directory / "simulation.rzui"
            probe.write_text(instrument(sys.argv[-1]))
            sys.argv[-2:] = [str(probe)]
        if bench and sys.argv[-2] == "--field-samples":
            count = int(sys.argv[-1])
            if count not in (60, 1800):
                raise ValueError("unexpected field sample count")
            orbit = os.environ.get("RINZU_RZUI_ORBIT_INPUT", "")
            if orbit:
                if orbit != "1" or count != 1800:
                    raise ValueError("unexpected Orbit input trial")
                source = (
                    Path(__file__).with_name("rzui-input") / "orbit-vm.rzui"
                ).read_text()
            else:
                capabilities = json.loads(
                    subprocess.check_output(
                        [sys.argv[2], "capabilities", "--json"], timeout=5
                    )
                )
                if capabilities["script"]["version"] != 2:
                    raise ValueError("expected RZUI 2")
                source = (
                    Path(__file__).parent / "rzui-input/field-vm.rzui"
                ).read_text()
            path = directory / "field.rzui"
            path.write_text(source.replace("samples = 60;", f"samples = {count};"))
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
    usage = os.environ.get("RINZU_RZUI_TEST_USAGE", "")
    if usage:
        usage = Path(usage)
        with (usage / "children").open("a") as stream:
            print(os.getpid(), child, stamp, file=stream)
    (directory / "startup").write_text(f'{{"exec":{stamp}}}')
    # A failed focus/escape assertion must not leave the test waiting on a
    # quit-confirmation sheet. Only signal this launcher's own foreground job.
    deadline = time.monotonic() + (160 if script or bench else 12)
    keys = 0
    while True:
        if usage:
            done, status, cost = os.wait4(child, os.WNOHANG)
        else:
            done, status = os.waitpid(child, os.WNOHANG)
        if done:
            if usage:
                with (usage / "exits").open("a") as stream:
                    print(
                        done,
                        status,
                        cost.ru_utime,
                        cost.ru_stime,
                        cost.ru_maxrss,
                        file=stream,
                    )
            sys.exit(os.waitstatus_to_exitcode(status))
        if time.monotonic() >= deadline:
            if os.getpgrp() == os.getpid():
                signal.signal(signal.SIGINT, signal.SIG_IGN)
                os.killpg(os.getpgrp(), signal.SIGINT)
            else:
                os.kill(child, signal.SIGINT)
            os.waitpid(child, 0)
            sys.exit(1)
        if bench and os.environ.get("RINZU_RZUI_TEST_INPUT") == "1":
            if select.select([0], [], [], 0.01)[0]:
                line = os.read(0, 80)
                received = time.clock_gettime_ns(time.CLOCK_UPTIME_RAW)
                if line != b"k\n":
                    raise ValueError(f"unexpected PTY input {line!r}")
                keys += 1
                pending = directory / "key.pending"
                pending.write_text(str(received))
                pending.replace(directory / f"key{keys}")
        else:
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
