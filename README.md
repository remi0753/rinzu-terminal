# Rinzu Terminal

Rinzu Terminal is an early macOS terminal built with Rinzu. It runs a
persistent login shell and displays the active terminal grid in one window.

## Run

Install Rinzu v0.4.0 for Apple Silicon and select Xcode for native builds.

```sh
rinzu modules sync
python3 -B tools/check_macos_sdk.py
rinzu run .
```

The module locks select the published generic macOS SDK v0.2.0 archive. The first
sync downloads it; subsequent restores can use `rinzu modules sync --offline`.
The command above verifies all consumer pins and any installed source inventory.
Rinzu checks and compiles the application before opening the window. To see
compiler timings with the local debug toolchain, run this from the repository:

```sh
RINZU_COMPILE_TIMINGS=1 ../../rinzu/target/debug/rinzu run .
```

Type directly in the terminal and press Return. Backspace, arrow keys and
Ctrl-C go to the persistent shell. Closing the window ends the session.

The [application guide](docs/application.md) shows how to build a macOS
app bundle that launches directly from Finder.
