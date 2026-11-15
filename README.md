# Rinzu Terminal

Rinzu Terminal is a terminal emulator for macOS. It uses Rinzu for the
application and a native SDK for persistent PTY sessions. The current
AppKit entry point provides a window and a Metal smoke test.

## Setup

Install Rinzu v0.4.0 for Apple Silicon and select Xcode for native builds.
From the repository root, restore the pinned external macOS SDK and run the
desktop smoke test in a logged-in macOS session.

```sh
rinzu modules sync
rinzu check .
rinzu run . -- --phase0-smoke
```

## Headless tests

The PTY suite exercises an interactive zsh, job control, terminal resize,
backpressure and resource cleanup in both JIT and AOT.

```sh
sh tools/phase1.sh
```

See the [compatibility baseline](docs/phase0.md) and the
[PTY contract and test results](docs/phase1.md).
