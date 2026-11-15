# Rinzu Terminal

Rinzu Terminal is an early macOS terminal built with Rinzu. It runs a
persistent login shell and displays the active terminal grid in one window.

## Run

Install Rinzu v0.4.0 for Apple Silicon and select Xcode for native builds.

```sh
rinzu modules sync
rinzu run .
```

Type a command in the field below the output and press Return. Use
**Interrupt** to send Ctrl-C to the shell's foreground process. Closing
the window ends the session.

See the [application guide](docs/application.md) for bundling and the
application structure.
