# User guide

Open **Rinzu Terminal.app** from Finder or follow the source launch instructions.
[Run Rinzu Terminal](../README.md#run)

## Windows, tabs, and panes

| Shortcut       | Action                   |
| -------------- | ------------------------ |
| ⌘N             | New window               |
| ⌘T             | New tab                  |
| ⌘D             | Split right              |
| ⇧⌘D            | Split down               |
| ⌥⌘ + arrow key | Focus a neighboring pane |
| ⌘W             | Close the active pane    |
| ⇧⌘P            | Open the command palette |
| ⌘,             | Open Settings            |

Drag a divider to resize panes. The **Pane** menu can equalize splits or zoom
the active pane. The **Tab** menu can move a tab to a new window or change its
title and color. Closing a pane with an active foreground job asks for
confirmation.

Scroll to browse previous output. Drag to select text, then press ⌘C to copy
or ⌘V to paste into the active pane. Command-click a terminal hyperlink to open
it. Pastes containing line breaks or control characters may ask for confirmation.

## Search and scrollback

| Shortcut              | Action                                       |
| --------------------- | -------------------------------------------- |
| ⌘F / ⌘E               | Find in the active pane / find the selection |
| ⌘G / ⇧⌘G              | Next / previous match                        |
| ⇧⌘F                   | Close Find and return focus to the terminal  |
| ⌘Home / ⌘End          | Oldest retained row / live output            |
| ⌘Page Up / ⌘Page Down | Scroll by one screen                         |
| ⌘↑ / ⌘↓               | Previous / next prompt marked by OSC 133     |
| ⌘J                    | Reveal the selection                         |

Find starts at the most recent match. It searches literal, case-sensitive text
up to 1,024 UTF-8 bytes across soft wraps. The count includes older matches.
Use Next or Previous to cycle through them. Plain Page Up and Page Down
still go to the running program.

Double-click a word or triple-click a logical line, including wrapped rows.
Option-triple-click selects the command output at the pointer when the shell
marks its boundaries. Shift-click to extend a selection and use ⇧⌘ with the
arrow keys to adjust its end. Option-drag selects a rectangle. In programs
that handle mouse events, Shift normally makes a local selection. An application
can request Shift reports with `CSI > 1 s` and release them with `CSI > 0 s`.
Set `mouse-shift-capture = never` to reserve Shift or `always` to report it.
The `false` (default) and `true` settings allow application overrides.

The wheel sends arrows on the alternate screen when mouse reporting is off.
Programs can disable this with `CSI ? 1007 l` and restore it with `CSI ? 1007 h`.
The updated SDK fits up to 512 columns and 256 rows. `history-lines` defaults
to 10,000 and accepts 0–100,000. `scrollback-limit` sets the estimated byte
budget, from 0 to 268435456 (default 67108864). Both limits apply per pane.

⌘A selects the active screen and its retained history. **File → Save
Scrollback…** saves that text as UTF-8 (up to 48 MiB). Linear copies drop
trailing spaces at hard line breaks. To keep spaces printed by the program,
set `clipboard-trim-trailing-spaces = false`. Rectangular copies preserve
the selected columns and separate each row with a newline. New output on other rows keeps your
selection. Reflow, overwrites and eviction can discard it.

Command-click opens explicit OSC 8 links and plain HTTP, HTTPS or mailto
addresses. Shift-Command-click copies the address. Absolute local paths,
local `file:///` links and `vscode://file/` links require confirmation before
opening. The address of a local file must be visible in the terminal.
Other application schemes are ignored.

Press ⌘K (**Edit → Clear Screen**) to remove scrollback and other output
while keeping the current line, including wrapped text. This action sends
no keystrokes to the running program. It is inactive during input composition,
streaming paste, synchronized output and in alternate-screen applications.
Your shell's command history is unchanged.

### Copy and paste

**Edit → Paste Selection** inserts the current selection directly. When no text
is selected it can use the pane's primary selection. To copy a completed mouse
selection to the Mac clipboard, enable `copy-on-select = true`. The default
`copy-format = text` copies plain text. Use `vt` for ANSI escape sequences or
`html` for styled HTML alongside plain text with the updated SDK.

`right-click-action` and `middle-click-action` accept `ignore` (default), `copy`,
`paste`, `copy-or-paste` and `paste-selection`. They apply to local mouse events.
For example, `copy-or-paste` copies when a selection exists and pastes otherwise.

Pasting a newline sends Return outside bracketed paste. Bracketed paste keeps
the original line endings and rejects ESC and U+009B. The confirmation previews
long, multiline or control-containing input. Set
`clipboard-paste-bracketed-safe = true` to skip prompts in bracketed mode or
`clipboard-paste-protection = false` to skip them in both modes. Keep the
defaults when pasting untrusted text.

With SDK `6d76c27`, drop local files to insert quoted absolute paths without
pressing Return. ⌘V prefers text. For image-only content it inserts the quoted
path to a local PNG or TIFF. The pane holds up to 32 images totaling 32 MiB
and removes the files on close. Remote shells cannot open local paths.

Manual copy and paste support up to 8 MiB of UTF-8 with the updated local
macOS SDK. Builds using the published SDK 0.5.5 retain its 1 MiB limit.
OSC 52 uses the Mac clipboard for `c` or an empty selector and a pane-local
primary selection for `p`. Writing to `cp` updates both and reading it uses
the Mac clipboard. `clipboard-read` and `clipboard-write` each accept `ask`
(default), `deny` or `allow`. These settings also apply to OSC 5522. Reads
require a foreground process group and terminal echo. Long replies are split
into PTY frames with the same foreground check.

OSC 5522 supports explicit `read`, format lists, and chunked `write`/`wdata`
transactions for plain text, HTML, PNG, TIFF and opaque binary data. The
primary selection and older SDK builds support plain text only. Clipboard
protocol transfers are limited to 1 MiB of decoded data, including all formats
of a write. This is a subset of the protocol. MIME aliases, password grants,
paste-event notifications and negotiation for that mode are unavailable.

## Editing a shell command

| Shortcut | Input sent          | Typical action in zsh or bash (Emacs mode) |
| -------- | ------------------- | ------------------------------------------ |
| ⌥← / ⌥→  | Esc b / Esc f       | Move back or forward one word              |
| ⌘← / ⌘→  | Ctrl+A / Ctrl+E     | Move to the beginning or end of the line   |
| ⌘Delete  | Ctrl+U              | Delete back to the beginning of the line   |
| ⌥Delete  | Esc followed by DEL | Delete the previous word                   |

The shell decides the exact action. The arrow and ⌘Delete shortcuts apply
on the main screen with legacy keyboard input, including application cursor
mode. Alternate-screen programs and programs using extended keyboard input
keep their existing key handling. Option still types symbols and accents,
and the input method keeps control of movement during Japanese conversion.

In legacy mode, Control+Option adds an Esc prefix to a control character.
Programs that enable Kitty keyboard disambiguation can distinguish Shift+Return,
Shift+Tab and Shift+Delete from the unmodified keys. In legacy mode,
Shift+Return still sends a normal Return.

## CLI output and capabilities

The bundled `xterm-256color` entry advertises scrollback erasure (`E3`),
character repetition (`rep`), focus events, cursor color, styled underlines,
synchronized output and OSC 52 clipboard requests. Clipboard permissions
still apply. Check the local entry with `infocmp -x "$TERM"`. An SSH host
uses its own terminfo database.

- `CSI 3 J` clears only saved lines on the main screen. `CSI 2 J` clears
  visible cells. `ESC c` resets both screens, scrollback, modes, links and
  temporary colors, restoring the configured palette.
- `DCS + q` (XTGETTCAP) looks up hex-encoded capability names in the bundled
  entry. `kf13`–`kf20` describe Shift-F1 through Shift-F8. `DCS $ q`
  (DECRQSS) reports attributes, cursor shape and scroll margins.
- `CSI n b` repeats the preceding graphic character up to 65,535 times.
  `CSI n a` and `CSI n e` move right and down respectively.
- `CSI ? 996 n` queries the window theme. The response is `CSI ? 997 ; 1 n`
  for dark or `CSI ? 997 ; 2 n` for light. Enable live reports with
  `CSI ? 2031 h` and disable them with `CSI ? 2031 l`. Overriding the background
  color alone does not change the theme.

Here `CSI` means Escape followed by `[`. Spaces in these sequences are for
readability.

## Inline images

Use an explicit output format if your image viewer chooses text automatically.
For example, run one of these commands with [Chafa](https://hpjansson.org/chafa/).

```sh
chafa -f kitty sample.png
chafa -f iterm sample.png
chafa -f sixels sample.png
chafa -f symbols sample.png
```

The first three commands display static images. The last uses colored text.
Its characters can be copied and work through connections that filter image
sequences. The terminal keeps its existing `TERM` and device attributes.
Programs can probe Kitty graphics with `a=q`.

To try a small red rectangle without installing a viewer, run the first
command below. The second removes that image by its Kitty ID.

```sh
printf '\033_Ga=T,i=8135,f=24,s=1,v=1,c=4,r=2,q=2;/wAA\033\\\r\n'
printf '\033_Ga=d,d=I,i=8135,q=2\033\\'
```

Images scroll with the output. Their starting cells follow wrapped lines when
you resize the pane. Full-screen programs using the alternate screen have
separate images. Use ⌘K on the main screen to clear the display and history.
Search, selection, copy and Save Scrollback operate on the underlying text.

### Supported image sequences

- **Kitty graphics** supports direct RGB, RGBA and PNG transfers, including
  chunks, queries, quiet replies, image IDs and numbers, repeated placements,
  cropping, cell sizes, pixel offsets, layers and deletion. Use `C=1` to
  leave the cursor in place. The extra `o=z` compression layer requires the
  [local SDK build](../README.md#requirements) with `6d76c27` or `6eb9184`. PNG works
  with the published SDK too. File and shared-memory transfers, animations,
  Unicode placeholders and relative placements are unsupported.
- **iTerm2** accepts a single OSC 1337 `File` message with `inline=1` for
  PNG, JPEG, GIF and TIFF. Width and height accept `auto`, cells, pixels
  (`px`) or percentages. Aspect ratio is preserved unless
  `preserveAspectRatio=0` is set. Only the first frame is shown. File names
  are ignored. Multipart transfers and downloads are unsupported.
- **Sixel** accepts DCS images with palette colors (RGB or HLS), repeats,
  transparency and raster dimensions. Text continues below the image.
  Automatic Sixel detection through device attributes is unavailable.

Each screen retains up to 128 images (32 MiB of decoded pixels in total)
and 96 placements. Older entries expire as new previews arrive. A single
image may contain up to 16 MiB of RGBA pixels. Each side is limited to
8,192 pixels for Kitty and iTerm2 or 4,096 for Sixel. The Kitty transfer
limit is 16 MiB after Base64 decoding, with up to 8,192 chunks of 4,096
Base64 bytes each. The encoded limits are 8 MiB for OSC 1337 and 2 MiB for
Sixel.

## Settings

Open **Rinzu Terminal → Settings** to edit
`~/Library/Application Support/Rinzu Terminal/config`. Press `i` or `a` to edit,
`Esc` to return to Normal mode, and `/` to find text in the editor. Press ⌘S or
click **Save and Apply** to validate and apply changes. Choose **Reload Settings**
from the app menu after editing the file externally.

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

Theme, colors, font, and opacity apply to open panes. Window dimensions apply to
new windows, padding applies to new panes, and `shell`, `history-lines` and `scrollback-limit` apply
to new sessions. By default the app uses the shell in `$SHELL` and falls back to
`/bin/zsh` when it is unset.

### Starting a session

Use `--working-directory DIR` and `-e PROGRAM [ARGS...]` for a one-off
launch. Relative directories resolve against the invoking directory. `-e`
preserves each argument literally, including empty arguments, and takes the
rest of the command line. These launches leave the saved workspace alone.

- `command` runs a shell command string via `/bin/sh -c` for new panes.
  `initial-command` applies to the first pane only. `-e` takes precedence.
- `working-directory` accepts `home`, `inherit`, an absolute path or a path
  starting with `~/`. `inherit-working-directory` accepts `true` (default),
  `false` or a comma-separated list such as `tab,split` or `window,tab,split`.
- `wait-after-command = false` closes an exited pane automatically. By default
  it remains available for scrolling and copying.
- `shell-integration = none` disables automatic integration. The default is
  `detect`. `shell-integration-features` accepts `title`, `cwd`, `title,cwd`
  or `none` for optional reports. Command markers remain active. To enable
  Elvish hooks, add `use rinzu` to your Elvish rc.elv.

### Environment

The app sets `TERM_PROGRAM` to `Rinzu Terminal` and uses the app manifest
for `TERM_PROGRAM_VERSION`. Add `inherit-env = NAME` to pass an extra
variable from the parent. Use `shell-env` for tools that select their configuration through an environment
variable. Each new shell and its children receive these values. Existing
shells keep their environment.

```ini
shell-env = TOOL_HOME=~/.my-tool
shell-env = "TOOL_LABEL=Work #2"
```

Use one `NAME=value` per line. A later assignment to the same name wins.
Only a leading `~/` expands to the user's home directory. Other characters,
including dollar signs and additional equals signs, remain literal. Shell
startup files can still change a variable. The terminal reserves `HOME`,
`SHELL`, `ZDOTDIR`, `ENV`, `BASH_ENV` and names starting with `RINZU_`.
For `shell-env = PATH=~/bin:/usr/bin:/bin`, each entry must resolve to an
absolute directory. Verified bundled commands keep precedence.
Use up to 32 variables, 4096 bytes per assignment and 16 KiB in total.

Use `palette-cursor` and `palette-0` through `palette-15` for cursor and ANSI
colors. Prefix a palette setting with `light-` or `dark-` to target a specific
appearance. Use `include = "shared theme.conf"` to load a file relative to the
current config. The current file takes precedence over included settings.
When `config` is absent, Settings can load an existing `settings.json` through
an include.

To choose a different config for one launch, use `--config`. Add `--set` to
override one setting for that launch. Command-line overrides apply last.

```sh
rinzu run . -- --config ./my-config --set 'theme = dark'
```

### Using Option as Alt

Set `macos-option-as-alt = left` to use the left Option key for Meta shortcuts
such as ⌥B, ⌥F and ⌥D while keeping the right Option key for typing symbols.
Use `right` for the opposite arrangement, `true` for both keys or `false` (the
default) for normal macOS text input. Changes apply to open panes.

In legacy keyboard mode the selected key prefixes an ASCII letter or unshifted
printable ASCII character with Esc. This applies to direct input from macOS
keyboard layouts. Japanese input, composed accents, Unicode Hex Input and
shifted punctuation keep their text. The arrow shortcuts above work with
either Option key regardless of this setting.

### Zsh startup

To customize the interactive zsh login shells opened by Rinzu Terminal,
create `~/Library/Application Support/Rinzu Terminal/init.zsh`. The startup
script uses the shell's absolute `$HOME` for this path, even with a custom
`ZDOTDIR`, working directory or `--config` file.

Each new zsh pane with shell integration reads the file once after your usual
`.zlogin`, provided that zsh startup files are enabled (`RCS`). The file must
be a readable regular file you own. Only put trusted shell commands in it.
Open a new pane to pick up changes. Nested shells and other shell types skip it.

The terminal supplies the path to `rzui` in `RINZU_RZUI_TOOL` when available.
Use it in this file to [enable panel tools for an agent](../README.md#example-setup-for-codex-cli).

## Workspace restoration

**File → Save Workspace** saves windows, tabs, splits, and pane directories. A
normal quit also saves the workspace. Relaunching starts fresh shells in the
saved panes. Set `restore = false` in your config to disable startup restoration,
or use `rinzu run . -- --no-restore` for one launch.
