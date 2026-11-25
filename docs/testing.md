# Testing

The Rinzu file test runner discovers `*.test.rinzu` under this repository's
`tests/` directory. Each test file defines `main` and registers named cases
with `rinzu.testing.runCase` or `rinzu.testing.runAsyncCase`. Imports of
production files resolve against the root `rinzu.toml`. Use ordinary
`.rinzu` files for shared test fixtures. Keep case-specific setup and
cleanup inside the case so the runner can select it independently.

Run these commands from the repository root on an unlocked macOS session
with Metal, Xcode, and a Rinzu toolchain with file test discovery.

```sh
rinzu test ./tests --timeout-ms 600000
rinzu test ./tests --list
rinzu test ./tests/unit/vt/vt.test.rinzu --case 'terminal version uses product identity'
rinzu test ./tests/acceptance/workspace.test.rinzu --timeout-ms 600000
rinzu test ./packages/pty/tests/native/tests
```

The runner gives each test file its own process and scratch directory.
Use `--format json` for the per-file and named case results.
`rinzu test ./tests` selects the same files with the default 60-second
deadline per file, including compilation. Cold GUI and rendering tests
can take longer, so the suite command above extends the deadline.

The application uses the same source files as the tests. The AppKit
event fixture is a local native SDK declared in the root manifest so
file tests can import it. The current toolchain also builds this SDK for
the application. The PTY reactor fault injection has its own
native fixture package. Its C source includes the production reactor.

| Area                  | Behavior checked                                                                                                                     |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------ |
| VT, PTY and input     | Real zsh, terminal replies, resize, EOF, input delivery and teardown                                                                 |
| Shell startup         | zsh hooks and history, cwd, terminfo and damaged resource fallback                                                                   |
| Rendering             | 434 cell masks across sizes, Metal pixels, text shaping, overlays and P3 color                                                       |
| Frame scheduling      | Admission, completion errors, bounded retry and resource retirement                                                                  |
| Desktop and workspace | Native keys and pointer events, clipboard permissions, focus, close and quit, save and restore, settings reload and missing displays |
| TUI                   | Terminfo via the system `tput`, Vim writes and loopback SSH with resize and reply forwarding                                         |

The focus case starts a small helper test file in a child process. With `rinzu`
on `PATH` the ordinary suite command supplies everything it needs.
`RINZU_TERMINAL_TEST_RINZU` can specify an absolute executable path. The SSH
case creates temporary keys and uses a private OpenSSH server on loopback.

## Optional cases

Set `RINZU_TERMINAL_TEST_BASH`, `RINZU_TERMINAL_TEST_FISH`, or
`RINZU_TERMINAL_TEST_NU` to the absolute executable path to add a shell
integration case. Set `RINZU_TERMINAL_TEST_NEOVIM` or
`RINZU_TERMINAL_TEST_TMUX` to add the corresponding TUI case.

```sh
RINZU_TERMINAL_TEST_IME=1 rinzu test ./tests/acceptance/desktop.test.rinzu --case 'compose Japanese with injected AppKit keys'
RINZU_TERMINAL_TEST_MANUAL_INPUT=1 rinzu test ./tests/acceptance/manual-input.test.rinzu --timeout-ms 600000
RINZU_TERMINAL_TEST_PROFILE=1 rinzu test ./tests/acceptance/profiles.test.rinzu
```

The automated IME case needs Japanese Romaji input enabled. The manual
case uses physical input for IME, Full Keyboard Access, and VoiceOver.

## Snapshots

Set `RINZU_TERMINAL_TEST_SNAPSHOT_DIR` to an existing absolute directory
to save exact mask or pixel captures from the cell-mask, cell-render, and
GPU-color tests. The runner executes file tests via JIT. To compare two
previously captured files byte for byte, use the standalone Rinzu comparator.

```sh
rinzu run ./tests/compare.rinzu -- /path/to/first.capture /path/to/second.capture
```
