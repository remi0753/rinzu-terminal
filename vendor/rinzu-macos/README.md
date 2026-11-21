# Fixed local macOS SDK source

This is the exact eight-file source inventory of `rinzu.macos` 0.2.0 at
`remi0753/rinzu-macos` commit `27a4466`. `source.json` records every source hash
and the qualified deterministic source-archive hash. No generated binaries,
cache or terminal behavior is included.

The upstream repository owns this generic SDK. Its 0.2.0 publication currently
awaits explicit approval; this source dependency lets a clean checkout build
and test offline without depending on a temporary worktree or an unpublished URL.
Replace the path dependencies with the verified public archive after publication.
Make SDK changes in the upstream repository and refresh this fixed snapshot as a
separate dependency update. Do not add application policy here.

`python3 -B tools/check_macos_sdk.py` verifies the source inventory byte for byte.
