# Phase 5 compatibility evidence

All 32 capture checkpoints match grid, cursor, input modes, metadata, replies
and parser counters. Each uses seven delivery plans, including bytewise input
and the original resize offsets. The phase 2 regression also passes all 46
cases against the same independent oracle.

| Capture | Version                 | Known unsupported sequences |
| ------- | ----------------------- | --------------------------: |
| Emacs   | 31.1                    |                           3 |
| fzf     | 0.74.3                  |                          28 |
| lazygit | 0.65.0                  |                          42 |
| mosh    | 1.4.0                   |                           7 |
| ncurses | 6.6.20251230            |                         297 |
| Neovim  | 0.12.2                  |                         124 |
| SSH     | 10.3p1 / LibreSSL 3.3.6 |                           0 |
| tmux    | 3.6b                    |                          25 |

No new replay differences were accepted. The newer real Neovim run exposed
an extra difference: Rinzu accepted `OSC 9;4;0;0`, while the reference rejected
a progress reset containing a percent. Validation now rejects it before queuing
a desktop request, and a public VT regression covers that case. In particular, existing unsupported
mouse modes such as mosh hilite reporting remain part of the recorded reference
limits. The manifest preserves all parser counters rather than hiding them.

The real PTY suite uses Rinzu's production VT/session and input encoders:

- Neovim 0.12.6 edits and saves a controlled file, handles Escape and resizes.
- ncurses reads an encoded Up key, resizes to 27×87 and renders CJK.
- tmux 3.8 uses a private socket/configuration and propagates resize and input.
- `/usr/bin/ssh` connects only to a controlled local Paramiko 5.1 fixture. It
  checks common TERM, no forwarded local TERMINFO, DA/DSR, resize and input.

The final runs match the reference parser counters at the actual resize byte
offsets: Neovim has one unsupported sequence (the progress reset above), tmux
has one (`CSI 14 t`, window pixel-size query), and ncurses/SSH have zero. An
initial tmux comparison omitted resize events and incorrectly counted two valid
27-row margins as unsupported; the fixture now records every live resize before
replay.

Each application exits successfully, restores the primary screen and releases
PTY/runtime resources. Parser controls, cancellation, limit, malformed and
incomplete counters must remain zero. Unsupported sequences are printed and
compared separately with the pinned reference; newer application versions are
distinct from the older captures above.

After repository-wide formatting and format checks:


Paramiko must be available to the runner's Python. Tools are explicit paths;
the runner does not modify user application configuration, SSH keys or agent.
Every run removes staged sources, edited files, sockets, terminfo databases,
captures, reports and caches, including failed runs.
