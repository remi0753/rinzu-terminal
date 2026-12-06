# Rinzu Terminal

Rinzu Terminal is a macOS terminal built with Rinzu. Each pane runs its own
interactive login shell. Use native tabs and split panes to organize sessions
across windows.

## Requirements

- Apple Silicon Mac running macOS 14 or later, with Xcode.
- Rinzu v0.6.2. Install the release bundle or build from the `v0.6.2` tag with
  `cargo build --locked -p rinzu-driver --bin rinzu` and add its `target/debug`
  directory to your `PATH`. [Rinzu v0.6.2 release](https://github.com/remi0753/rinzu/releases/tag/v0.6.2)

## Run

From the repository root, sync the locked macOS SDK and start the app.
[rinzu.macos v0.5.3 release](https://github.com/remi0753/rinzu-macos/releases/tag/v0.5.3)

```sh
rinzu modules sync
rinzu run .
```

When upgrading a checkout with an existing `rinzu.lock`, run `rinzu lock .`
after syncing the SDK.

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
