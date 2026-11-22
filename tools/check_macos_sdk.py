"""Verify public SDK pins and any installed source against the qualified release."""

import argparse
import hashlib
import json
from pathlib import Path
import tomllib

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED = {".git", ".rinzu", "modules", "build", "__pycache__"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-installed", action="store_true")
    args = parser.parse_args()
    release = json.loads((ROOT / "tests/macos-sdk.json").read_text())
    expected = release["archive"]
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
        assert dependency["archive"] == expected["locator"], manifest
        assert "path" not in dependency, manifest
        if config["package"].get("kind") == "sdk":
            assert dependency["integrity"] == "sha256:" + expected["sha256"], manifest
        lock = json.loads((manifest.parent / "rinzu.modules.lock").read_text())
        nodes = [node for node in lock["packages"] if node["name"] == "rinzu.macos"]
        assert len(nodes) == 1 and nodes[0]["source"]["archive"] == expected, manifest
        source = (
            manifest.parent / "modules/store/sha256" / expected["sha256"] / "package"
        )
        if not source.exists():
            assert (
                not args.require_installed
            ), f"run rinzu modules sync in {manifest.parent}"
            continue
        actual = {
            str(path.relative_to(source)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in source.rglob("*")
            if path.is_file()
        }
        assert actual == release["files"], source
        installed += 1
    assert declared == set(release["consumers"]), declared
    assert not (ROOT / "vendor/rinzu-macos").exists()
    print(
        f"PASS: {len(declared)} public SDK 0.2.0 pins; {installed} installed eight-file inventories match"
    )


if __name__ == "__main__":
    main()
