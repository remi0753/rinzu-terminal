# Rinzu Terminal

Rinzu Terminal is a macOS terminal built with Rinzu. It runs a persistent
login shell in each pane and supports multiple windows, native tabs, and splits.

## Requirements

Use Apple Silicon macOS 14 or later, Xcode, and a Rinzu v0.4.0 toolchain
built from source with `rinzu.bytes.packInt64LE` support.

This development checkout uses the Phase 6 APIs in the adjacent
`../../rinzuModules/rinzu-macos` source checkout, based on SDK v0.3.0.

## Run

```sh
rinzu modules sync
rinzu run .
```

⌘N opens a window, ⌘T opens a tab, ⌘D splits right, and ⇧⌘D splits down.
Use ⌥⌘ with the arrow keys to focus a neighboring pane. ⇧⌘P opens the
command palette. The Pane and Tab menus provide zoom, equalize, detach, title,
and color controls. Closing an active foreground job prompts for confirmation.

Open Settings with ⌘, to edit `settings.json` in
`~/Library/Application Support/Rinzu Terminal`. File → Save Workspace records
the layout and working directories. Relaunching starts fresh shells in the saved panes.

```sh
rinzu run . -- --config ./settings.json --set '{"appearance":"dark"}'
```

Use `--no-restore` to open a new window on this launch.

## Build a macOS app

```sh
rinzu modules sync
rinzu bundle . --output "build/Rinzu Terminal.app"
open "build/Rinzu Terminal.app"
```

Use a fresh output path for each bundle build.

## License notices

[Unicode data license](docs/unicode-license.txt)
