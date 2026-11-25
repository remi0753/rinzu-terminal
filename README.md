# Rinzu Terminal

Rinzu Terminal is a macOS terminal built with Rinzu. It runs a persistent
login shell in each pane and supports multiple windows, native tabs, and splits.

## Requirements

Use Apple Silicon macOS 14 or later, Xcode, and a Rinzu v0.4.0 toolchain
built from source with `rinzu.bytes.packInt64LE` and file test discovery.

This development checkout uses the adjacent `../../rinzuModules/rinzu-macos`
source checkout, based on SDK v0.3.0, with the window management, text key
bindings, and surface transparency APIs.

## Run

```sh
rinzu modules sync
rinzu run .
```

⌘N opens a window, ⌘T opens a tab, ⌘D splits right, and ⇧⌘D splits down.
Use ⌥⌘ with the arrow keys to focus a neighboring pane. ⇧⌘P opens the
command palette. The Pane and Tab menus provide zoom, equalize, detach, title,
and color controls. Closing an active foreground job prompts for confirmation.

Open Settings with ⌘, to edit `~/Library/Application Support/Rinzu Terminal/config`.
Use `i` or `a` to enter Insert mode, `Esc` to return to Normal, `h j k l` or
the arrow keys to move, and `/` to find text. Press ⌘S or use **Save and Apply**.
The editor keeps your comments and reports the file and line for invalid settings.

```ini
# Appearance and text
theme = dark
palette-background = #151719
palette-foreground = #e5e5e5
background-opacity = 0.88
font-family = Menlo
font-size = 15
font-ligatures = true
font-synthetic-style = allow

# Dimensions in points
window-width = 900
window-height = 580
window-padding-horizontal = 14
window-padding-vertical = 10
```

Color, theme, font, and background opacity changes apply to open panes. Window
dimensions set the size of new windows, and padding applies to new panes.
Use `palette-cursor` and `palette-0` through `palette-15` for cursor and ANSI
colors. Add a `light-` or `dark-` prefix to a palette key to target one appearance.
Use `include = "shared theme.conf"` to load a file relative to the current one.
The current file overrides its includes, and CLI overrides apply last. When the
default `config` is absent, Settings starts with an include for an existing
`settings.json`.

```sh
rinzu run . -- --config ./my-config --set 'theme = dark'
```

File → Save Workspace records layout and working directories. Relaunching starts
fresh shells in the saved panes. Use `--no-restore` to open a new window on this launch.

## Build a macOS app

```sh
rinzu modules sync
rinzu bundle . --output "build/Rinzu Terminal.app"
open "build/Rinzu Terminal.app"
```

Use a fresh output path for each bundle build.

## Test

Run the tests from the repository root with the Rinzu toolchain.

```sh
rinzu test ./tests --timeout-ms 600000
rinzu test ./tests --list
rinzu test ./tests/unit/vt/vt.test.rinzu --case 'terminal version uses product identity'
rinzu test ./packages/pty/tests/native/tests
```

See [Testing](docs/testing.md) for acceptance cases, optional checks, and snapshot captures.

## License notices

[Unicode data license](docs/unicode-license.txt)
