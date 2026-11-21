"""Verify the immutable generic macOS SDK source used before public release."""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "vendor/rinzu-macos"


def main():
    inventory = json.loads((SDK / "source.json").read_text())
    actual = {
        str(path.relative_to(SDK)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in SDK.rglob("*")
        if path.is_file()
        and path.name not in {"README.md", "source.json", ".clang-format"}
    }
    assert (
        hashlib.sha256((SDK / ".clang-format").read_bytes()).hexdigest()
        == inventory["formattingSha256"]
    )
    assert (
        actual == inventory["files"]
    ), "fixed SDK source changed or acquired an extra file"
    assert (
        inventory["sourceArchiveSha256"]
        == "938ba4adea3770e7f9374f07cdc9a09f6ab2b168e207ac3b3aaf30dcb77c51e0"
    )
    print("PASS: exact eight-file generic macOS SDK 0.2.0 source inventory")


if __name__ == "__main__":
    main()
