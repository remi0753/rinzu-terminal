"""Build only the two checked-in simulations for in-process comparison."""

from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "build/examples"

MANIFEST = """[package]
name = "rzui_local_fixture"
language = "0.5"

[dependencies]
"rinzu_terminal.rzui" = {path="../../packages/rzui"}
"rinzu_terminal.rzui_runtime" = {path="../../packages/rzui-runtime"}
"rinzu_terminal.rzui_drawing" = {path="../../packages/rzui-drawing"}
"""

IMPORTS = """import rinzu_terminal.rzui as manager;
import rinzu_terminal.rzui_runtime as runtime;
import rinzu_terminal.rzui_drawing as rzui;
import rinzu.int;
import rinzu.list;
import rinzu.number;
import rinzu.option;
import rinzu.process;
"""

ENTRY = """
fn createFixture(ctx:rzui.Context) -> runtime.Hooks {
    let model=setup(ctx);
    return runtime.hooks(
        fn(data:rzui.Data){},
        fn(view:rzui.Viewport){onResize(model,view);},
        fn(event:rzui.Pointer){onPointer(model,event);},
        fn(event:rzui.Key){onKey(model,event);},
        fn(dt:Float){update(model,dt);},
        fn(canvas:rzui.Canvas){draw(model,canvas);},
        fn(){}
    );
}
async fn main(){
    try {
        await manager.local(runtime.Scene.create(createFixture));
    } catch [problem:Error,...rest] {
        let status=rinzu.process.setExitStatus(1);
        try {let printed=rinzu.process.writeErrorLine(problem.message);} catch errors {}
    }
}
"""


def build_local(source, output):
    with TemporaryDirectory(dir=ROOT / "build") as work:
        path = Path(work)
        (path / "src").mkdir()
        (path / "rinzu.toml").write_text(MANIFEST)
        (path / "src/main.rinzu").write_text(IMPORTS + source + ENTRY)
        subprocess.run(["rinzu", "build", path, "--output", output], check=True)


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ("flock", "fluid"):
        source = (ROOT / f"examples/rzui/{name}.rzui").read_text()
        build_local(source, OUT / f"local-{name}")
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
