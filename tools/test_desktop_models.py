"""Test the exact pure desktop model sources without loading the GUI entry.

The disposable package contains byte-for-byte production files. Its dependency
graph excludes AppKit, Metal and the window controller; no algorithm is copied
into a test implementation. Format/check the repository before running.
"""

import argparse
import hashlib
import os
from pathlib import Path
import shutil

import test_desktop as runner

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rinzu", type=Path, required=True)
    parser.add_argument("--filter")
    args = parser.parse_args()
    with runner.workspace() as work:
        project = work / "project"
        for package in ("vt", "input-protocols", "text-input", "render-color"):
            shutil.copytree(
                ROOT / "packages" / package,
                project / "packages" / package,
                ignore=runner.IGNORE,
            )
        models = project / "packages/models"
        (models / "src").mkdir(parents=True)
        for name in (
            "geometry.rinzu",
            "preedit.rinzu",
            "text-document.rinzu",
            "pointer.rinzu",
        ):
            source = ROOT / "packages/desktop/src" / name
            target = models / "src" / name
            shutil.copyfile(source, target)
            assert (
                hashlib.sha256(source.read_bytes()).digest()
                == hashlib.sha256(target.read_bytes()).digest()
            )
        (models / "src/models.rinzu").write_text(
            'import "pointer.rinzu" as pointer;\nimport "text-document.rinzu" as document;\n'
        )
        (models / "rinzu.toml").write_text(
            '[package]\nname = "rinzu_terminal.desktop_models"\nkind = "sdk"\nlanguage = "0.5"\nentry = "src/models.rinzu"\n\n[dependencies]\n"rinzu_terminal.vt" = { path = "../vt" }\n"rinzu_terminal.input_protocols" = { path = "../input-protocols" }\n"rinzu_terminal.text_input" = { path = "../text-input" }\n"rinzu_terminal.render_color" = { path = "../render-color" }\n'
        )
        env = os.environ | {
            "HOME": str(work),
            "TMPDIR": str(work),
            "RINZU_CACHE_DIR": str(work / "cache"),
            "CLANG_MODULE_CACHE_PATH": str(work / "clang"),
            "XDG_CACHE_HOME": str(work / "xdg"),
        }
        output, errors = runner.run(
            [args.rinzu, "test", models, "--unit", "--timeout-ms", "180000"]
            + (["--filter", args.filter] if args.filter else []),
            work,
            env,
            timeout=1800,
        )
        print(output, errors, flush=True)


if __name__ == "__main__":
    main()
