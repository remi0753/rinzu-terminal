# Rinzu Terminal

Rinzu Terminal is an early macOS terminal built with Rinzu. It runs a
persistent login shell and displays the active terminal grid in one window.

## Requirements

Use Apple Silicon macOS 14 or later, Xcode, and a Rinzu v0.4.0 toolchain
built from source with `rinzu.bytes.packInt64LE` support.

The project uses `rinzu.macos` v0.3.0. `rinzu modules sync` installs the
archive pinned by `rinzu.modules.lock`. [SDK release](https://github.com/remi0753/rinzu-macos/releases/tag/v0.3.0)

## Run

```sh
rinzu modules sync
rinzu run .
```

Type directly in the terminal and press Return. Backspace, arrow keys and
Ctrl-C go to the persistent shell. Closing the window ends the session.

## Build a macOS app

```sh
rinzu modules sync
rinzu bundle . --output "build/Rinzu Terminal.app"
open "build/Rinzu Terminal.app"
```

Use a fresh output path for each bundle build.

## License notices

[Unicode data license](docs/unicode-license.txt)
