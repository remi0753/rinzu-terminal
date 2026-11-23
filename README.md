# Rinzu Terminal

Rinzu Terminal is an early macOS terminal built with Rinzu. It runs a
persistent login shell and displays the active terminal grid in one window.

## Requirements

Use Apple Silicon macOS 14 or later, Xcode, and a Rinzu v0.4.0 toolchain
built from source with `rinzu.bytes.packInt64LE` support.

The manifests resolve `rinzu.macos` from a local checkout at
`../../rinzuModules/rinzu-macos`, relative to this repository. The build uses
the locally available SDK revision `79ba171b246cdaee9159d8a938ff02f39deaf4a9`.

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
