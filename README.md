# Rinzu Terminal

Rinzu Terminal is an early macOS terminal built with Rinzu. It runs a
persistent login shell and displays the active terminal grid in one window.

## Run

Install Rinzu v0.4.0 for Apple Silicon and select Xcode for native builds.

```sh
rinzu modules sync
rinzu run .
```

Rinzu compiles the application before opening the window. Cold launches
with the local debug build took two to three minutes on the development
Mac. To see compiler timings with that build, run the following from
this directory.

```sh
RINZU_COMPILE_TIMINGS=1 ../../rinzu/target/debug/rinzu run .
```

Type a command in the field below the output and press Return. Use
**Interrupt** to send Ctrl-C to the shell's foreground process. Closing
the window ends the session.

The [application guide](docs/application.md) shows how to build a macOS
app bundle that launches directly from Finder.
