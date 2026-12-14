"""Build only the two checked-in simulations for comparison with the isolated VM."""

from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "build/examples"


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ("flock", "fluid"):
        subprocess.run(
            [
                "rinzu",
                "build",
                ROOT / f"examples/cell-ui/{name}",
                "--output",
                OUT / name,
            ],
            check=True,
        )


if __name__ == "__main__":
    build()
