# Rinzu Terminal

Rinzu Terminal is a macOS terminal built with Rinzu. Each pane runs its own
interactive login shell. Use native tabs and split panes to organize sessions
across windows.

## Requirements

- Apple Silicon Mac running macOS 14 or later, with Xcode.
- Rinzu 0.5.0 with `rinzu.bytes.readInt64LE` (runtime and codegen revision 191
  or later). From a Rinzu source checkout, run
  `cargo build --locked -p rinzu-driver --bin rinzu` and add that checkout's
  `target/debug` directory to your `PATH`.

## Run

From the repository root, sync the locked macOS SDK and start the app.
[rinzu.macos v0.4.0 release](https://github.com/remi0753/rinzu-macos/releases/tag/v0.4.0)

```sh
rinzu modules sync
rinzu run .
```

## Build a macOS app

```sh
rinzu modules sync
rinzu bundle . --output "build/Rinzu Terminal.app"
open "build/Rinzu Terminal.app"
```

Use a fresh output path for each bundle build.

## Documentation

- Windows, tabs, panes, and settings. [User guide](docs/user-guide.md)
- Shell sessions and rendering. [Architecture](docs/architecture.md)

## License

Rinzu Terminal is distributed under the MIT License. [MIT License](LICENSE)

[Unicode data license](LICENSES/Unicode-3.0.txt)
