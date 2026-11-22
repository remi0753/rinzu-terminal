"""Exercise Rinzu startup policy and four real interactive shells in owned PTYs.

Run the repository-wide formatters and checks first. Tool paths are explicit;
this runner installs nothing globally and removes its entire workspace on exit.
"""

import argparse
import hashlib
import errno
import json
import os
from pathlib import Path
import pty
import re
import select
import shlex
import shutil
import signal
import time

import test_desktop as runner


def interactive(spec, commands, until):
    child, fd = pty.fork()
    if child == 0:
        os.chdir(spec["cwd"])
        executable = spec["executable"]
        name = Path(executable).name
        os.execve(
            executable,
            [("-" if spec["login"] else "") + name, *spec["arguments"]],
            spec["environment"],
        )
    data = bytearray()
    response_offset = 0
    sent = False
    finished = False
    status = None
    deadline = time.monotonic() + 30
    try:
        while time.monotonic() < deadline:
            ready, _, _ = select.select([fd], [], [], 0.05)
            if ready:
                try:
                    chunk = os.read(fd, 65536)
                except OSError as error:
                    if error.errno != errno.EIO:
                        raise
                    chunk = b""
                if not chunk:
                    break
                data.extend(chunk)
                assert len(data) <= 1048576, "shell output exceeded test bound"
                # Startup line editors use standard cursor position queries.
                while (index := data.find(b"\x1b[6n", response_offset)) >= 0:
                    os.write(fd, b"\x1b[1;1R")
                    response_offset = index + 4
            if not sent and b"\x1b]133;B\x07" in data:
                time.sleep(0.15)
                os.write(fd, commands.encode() + b"\r")
                sent = True
            if sent and re.search(until, data):
                time.sleep(0.2)
                os.write(fd, b"exit 0\r")
                finished = True
                break
            found, status = os.waitpid(child, os.WNOHANG)
            if found:
                child = 0
                break
        assert finished, bytes(data[-6000:])
        limit = time.monotonic() + 5
        while child and time.monotonic() < limit:
            found, status = os.waitpid(child, os.WNOHANG)
            if found:
                child = 0
                break
            readable, _, _ = select.select([fd], [], [], 0.02)
            if readable:
                try:
                    data.extend(os.read(fd, 65536))
                except OSError as error:
                    if error.errno != errno.EIO:
                        raise
        assert not child, ("interactive shell did not exit", bytes(data[-3000:]))
        assert os.waitstatus_to_exitcode(status) == 0, status
        return bytes(data)
    finally:
        os.close(fd)
        if child:
            try:
                os.killpg(child, signal.SIGKILL)
            except ProcessLookupError:
                pass
            os.waitpid(child, 0)


def startup(home, kind):
    config = home / ".config"
    config.mkdir(parents=True)
    if kind == "zsh":
        (home / ".zshenv").write_text(
            "export USER_ENV_COUNT=$(( ${USER_ENV_COUNT:-0} + 1 ))\n"
        )
        (home / ".zprofile").write_text(
            "export USER_PROFILE_COUNT=$(( ${USER_PROFILE_COUNT:-0} + 1 ))\n"
        )
        (home / ".zshrc").write_text(
            'export USER_DEFAULT_HISTFILE="$HISTFILE"\n'
            'typeset USER_TYPED=kept\ntypeset -U path\npath=("$HOME/custom-bin" $path)\n'
            "function user_pre() { printf 'USER:PRE;' ; }\n"
            "function user_exec() { printf 'USER:EXEC;' ; }\n"
            "precmd_functions=(user_pre)\npreexec_functions=(user_exec)\nPS1='SHELL> '\n"
        )
    if kind == "bash":
        (home / ".bash_profile").write_text(
            "export USER_PROFILE_COUNT=$(( ${USER_PROFILE_COUNT:-0} + 1 ))\n"
            'PROMPT_COMMAND=\'printf "USER:PRE:%s;" "$?"\'\n'
            "trap 'USER_DEBUG_COUNT=$(( ${USER_DEBUG_COUNT:-0} + 1 ))' DEBUG\n"
            "PS1='SHELL> '\n"
        )
    if kind == "fish":
        fish = config / "fish"
        fish.mkdir()
        (fish / "config.fish").write_text(
            "set -gx USER_PROFILE_COUNT 1\n"
            "function fish_prompt; printf 'USER:PRE;SHELL> '; end\n"
            "function user_exec --on-event fish_preexec; printf 'USER:EXEC;'; end\n"
        )
    if kind == "nu":
        nu = config / "nushell"
        nu.mkdir()
        (nu / "env.nu").write_text('$env.USER_ENV_COUNT = "1"\n')
        (nu / "config.nu").write_text(
            '$env.USER_PROFILE_COUNT = "1"\n'
            '$env.config = {show_banner: false, hooks: {pre_prompt: [{|| print --no-newline "USER:PRE;"}], '
            'pre_execution: [{|| print --no-newline "USER:EXEC;"}]}}\n'
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rinzu", type=Path, required=True)
    parser.add_argument("--sdk", type=Path, required=True)
    parser.add_argument("--bash", type=Path, required=True)
    parser.add_argument("--fish", type=Path, required=True)
    parser.add_argument("--nushell", type=Path, required=True)
    args = parser.parse_args()
    with runner.workspace() as work:
        project, _ = runner.stage(work, args.sdk)
        resources = work / "resources space'quote"
        shutil.copytree(project / "assets", resources / "assets")

        def resource_tree():
            return {
                str(path.relative_to(resources)): hashlib.sha256(
                    path.read_bytes()
                ).hexdigest()
                for path in resources.rglob("*")
                if path.is_file()
            }

        original_resources = resource_tree()
        env = os.environ | {
            "HOME": str(work),
            "TMPDIR": str(work),
            "RINZU_CACHE_DIR": str(work / "cache"),
            "CLANG_MODULE_CACHE_PATH": str(work / "clang"),
            "XDG_CACHE_HOME": str(work / "xdg"),
        }
        executable = work / "shell-probe"
        runner.run(
            [
                args.rinzu,
                "build",
                project / "tests/shell-integration",
                "--output",
                executable,
            ],
            project,
            env,
        )
        cases = [
            ("zsh", Path("/bin/zsh")),
            ("bash", args.bash),
            ("fish", args.fish),
            ("nu", args.nushell),
        ]
        for kind, shell in cases:
            home = work / f"home-{kind}"
            home.mkdir()
            startup(home, kind)
            childenv = env | {
                "HOME": str(home),
                "ZDOTDIR": str(home),
                "SHELL": str(shell),
                "ENV": "original-env",
                "XDG_CONFIG_HOME": str(home / ".config"),
                "XDG_DATA_DIRS": "/original/data:/usr/share",
                "XDG_CACHE_HOME": str(home / ".cache"),
                "RINZU_TERMINAL_RESOURCE_ROOT": str(resources),
            }
            output, _ = runner.run([executable], work, childenv)
            spec = json.loads(output)
            assert spec["integrated"] and spec["resources"] == 0, spec
            assert spec["cwd"] == str(home), spec
            assert spec["environment"]["TERM"] == "xterm-256color", spec
            database = spec["environment"]["TERMINFO"]
            assert not list(
                Path(database).glob("compile-*")
            ), "terminfo compilation was not cleaned"
            info, _ = runner.run(
                ["/usr/bin/infocmp", "-x", "-1", "-A", database, "xterm-256color"],
                work,
                env,
            )
            for capability in (
                "Tc,",
                "BE=",
                "BD=",
                "setrgbf=",
                "kmous=\\E[<,",
                "u8=\\E[?62;22c,",
            ):
                assert capability in info, (capability, info)
            for capability in ("Ms=", "mc0=", "mc4=", "mc5=", "sgr=", "rep="):
                assert not re.search(
                    r"^\s*" + re.escape(capability), info, re.MULTILINE
                ), capability
            if kind in ("zsh", "bash"):
                command = 'printf \'\\nSHELL:%s:%s:%s:%s:%s\\n\' "$RINZU_TERMINAL_SHELL_INTEGRATION_VERSION" "$RINZU_TERMINAL_SHELL_INTEGRATION_SHELL" "$USER_PROFILE_COUNT" "${USER_ENV_COUNT:-0}" "${ENV-}"; false'
                expected = f"SHELL:2:{kind}:1:{1 if kind == 'zsh' else 0}:original-env".encode()
                until = rb"SHELL:2:" + kind.encode() + rb":1:.*?\x1b\]133;D;1\x07"
                if kind == "zsh":
                    command = (
                        'printf \'\\nZSH:%s:%s:%s\\n\' "$USER_TYPED" "$USER_DEFAULT_HISTFILE" "${path[1]}"; '
                        + command
                    )
            elif kind == "fish":
                command = "printf '\\nSHELL:%s:%s:%s:%s\\n' $RINZU_TERMINAL_SHELL_INTEGRATION_VERSION $RINZU_TERMINAL_SHELL_INTEGRATION_SHELL $USER_PROFILE_COUNT $XDG_DATA_DIRS; false"
                expected = b"SHELL:2:fish:1:/original/data:/usr/share"
                until = rb"SHELL:2:fish:1:.*?\x1b\]133;D;1\x07"
            else:
                command = 'print $"SHELL:($env.RINZU_TERMINAL_SHELL_INTEGRATION_VERSION):($env.RINZU_TERMINAL_SHELL_INTEGRATION_SHELL):($env.USER_PROFILE_COUNT):($env.USER_ENV_COUNT)"'
                expected = b"SHELL:2:nushell:1:1"
                until = rb"SHELL:2:nushell:1:1.*?\x1b\]133;B\x07"
            transcript = interactive(spec, command, re.compile(until, re.DOTALL))
            assert expected in transcript, transcript
            assert b"USER:PRE;" in transcript or b"USER:PRE:" in transcript, transcript
            assert b"\x1b]133;C\x07" in transcript, transcript
            if kind == "zsh":
                assert (
                    f"ZSH:kept:{home}/.zsh_history:{home}/custom-bin".encode()
                    in transcript
                ), transcript
                for custom_history in (False, True):
                    if custom_history:
                        with (home / ".zshrc").open("a") as file:
                            file.write('HISTFILE="$HOME/custom-history"\n')
                    settings = dict(childenv)
                    settings.pop("ZDOTDIR", None)
                    output, _ = runner.run([executable], work, settings)
                    variant = json.loads(output)
                    history = home / (
                        "custom-history" if custom_history else ".zsh_history"
                    )
                    check = 'printf \'\\nHISTORY:%s:%s\\n\' "$HISTFILE" "$USER_TYPED"'
                    expected_history = f"HISTORY:{history}:kept".encode()
                    observed = interactive(
                        variant, check, re.compile(re.escape(expected_history))
                    )
                    assert expected_history in observed, observed
            print(
                f"phase5 {kind}: real startup, user hooks, command markers/status and resource cleanup passed",
                flush=True,
            )
            inherited = home / "child cwd"
            inherited.mkdir()
            output, _ = runner.run(
                [executable], work, childenv | {"RINZU_SHELL_TEST_CWD": str(inherited)}
            )
            assert json.loads(output)["cwd"] == str(inherited)
            output, _ = runner.run(
                [executable],
                work,
                childenv | {"RINZU_SHELL_TEST_CWD": str(home / "absent")},
            )
            assert json.loads(output)["cwd"] == str(home)
        for original in (None, ""):
            fishenv = childenv | {"SHELL": str(args.fish)}
            if original is None:
                fishenv.pop("XDG_DATA_DIRS", None)
            else:
                fishenv["XDG_DATA_DIRS"] = original
            output, _ = runner.run([executable], work, fishenv)
            spec = json.loads(output)
            command = "if set -q XDG_DATA_DIRS; printf '\\nXDG:SET:[%s]\\n' \"$XDG_DATA_DIRS\"; else; printf '\\nXDG:UNSET\\n'; end"
            expected = b"XDG:UNSET" if original is None else b"XDG:SET:[]"
            transcript = interactive(
                spec, command, re.compile(rb"\r\n" + re.escape(expected) + rb"\r\n")
            )
            assert expected in transcript
        output, _ = runner.run([executable], work, childenv | {"SHELL": "/bin/bash"})
        apple = json.loads(output)
        assert (
            not apple["integrated"] and apple["environment"]["ENV"] == "original-env"
        ), apple
        assert not any(
            key.startswith("RINZU_TERMINAL_BASH_") for key in apple["environment"]
        ), apple
        source = resources / "assets/shell-integration/zsh/.zshenv"
        assert (
            resource_tree() == original_resources
        ), "shell startup wrote into immutable resources"
        source.write_text(source.read_text() + "echo TAMPERED\n")
        output, _ = runner.run([executable], work, childenv | {"SHELL": "/bin/zsh"})
        fallback = json.loads(output)
        assert not fallback["integrated"] and fallback["environment"].get(
            "ZDOTDIR"
        ) == childenv.get("ZDOTDIR"), fallback
        assert "TERMINFO" not in fallback["environment"], fallback
        print(
            "phase5 cwd validation, terminfo/infocmp and tampered resource fallback passed",
            flush=True,
        )


if __name__ == "__main__":
    main()
