"""Verify public or explicitly held local SDK dependencies against qualified sources."""

import argparse
import hashlib
import json
from pathlib import Path
import tomllib
import subprocess

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED = {".git", ".rinzu", "modules", "build", "__pycache__"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-installed", action="store_true")
    args = parser.parse_args()
    release = json.loads((ROOT / "tests/macos-sdk.json").read_text())
    expected = release["archive"]
    development = release.get("development")
    local = (ROOT / development["path"]).resolve() if development else None
    if local:
        revision = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=local, text=True
        ).strip()
        assert (
            revision == release["revision"]
        ), "local SDK revision differs from qualification"
    declared = set()
    installed = 0
    for manifest in ROOT.rglob("rinzu.toml"):
        if any(part in EXCLUDED for part in manifest.relative_to(ROOT).parts):
            continue
        config = tomllib.loads(manifest.read_text())
        dependency = config.get("dependencies", {}).get("rinzu.macos")
        if dependency is None:
            continue
        relative = str(manifest.parent.relative_to(ROOT))
        declared.add(relative)
        lock = json.loads((manifest.parent / "rinzu.modules.lock").read_text())
        nodes = [node for node in lock["packages"] if node["name"] == "rinzu.macos"]
        assert len(nodes) == 1, manifest
        if local:
            assert set(dependency) == {"path"}, manifest
            assert (manifest.parent / dependency["path"]).resolve() == local, manifest
            assert (
                manifest.parent / nodes[0]["source"]["path"]
            ).resolve() == local, manifest
            source = local
        else:
            assert (
                dependency["archive"] == expected["locator"]
                and "path" not in dependency
            ), manifest
            if config["package"].get("kind") == "sdk":
                assert (
                    dependency["integrity"] == "sha256:" + expected["sha256"]
                ), manifest
            assert nodes[0]["source"]["archive"] == expected, manifest
            source = (
                manifest.parent
                / "modules/store/sha256"
                / expected["sha256"]
                / "package"
            )
        if not source.exists():
            assert (
                not args.require_installed
            ), f"run rinzu modules sync in {manifest.parent}"
            continue
        paths = (
            [source / name for name in release["files"]]
            if local
            else [p for p in source.rglob("*") if p.is_file()]
        )
        actual = {
            str(path.relative_to(source)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in paths
        }
        assert actual == release["files"], source
        installed += 1
    assert declared == set(release["consumers"]), declared
    assert not (ROOT / "vendor/rinzu-macos").exists()
    print(
        f"PASS: {len(declared)} SDK {release['version']} dependencies; {installed} qualified source inventories match"
    )


if __name__ == "__main__":
    main()
