"""Add observation hooks to a temporary copy of the real VM example."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def instrument(name):
    if name not in ("flock", "fluid"):
        raise ValueError("unknown live simulation")
    source = (ROOT / f"examples/rzui-vm/{name}.rzui").read_text()

    def insert(anchor, addition):
        nonlocal source
        if source.count(anchor) != 1:
            raise ValueError(f"missing or ambiguous simulation hook {anchor}")
        source = source.replace(anchor, anchor + addition)

    insert(
        "rzui 2;",
        """
state probeFrames = 0;
state probeSteps = 0;
state probeEvent = 0;
state probePhase = 0;
state probeLeft = true;
""",
    )
    # Mark gesture delivery only when it hits the intended half of the image.
    # In particular, a plain motion cannot stand in for a tracked drag.
    insert(
        "on pointer(kind, x, y, inside, id) {",
        """
    if probeFrames == 8 && kind == move { fps(60); }
    if 8 < probeFrames && probeFrames < 1808 {
        if kind == down || kind == up || kind == cancel || (kind == move && 0 < probePhase) {
            if !(probeEvent == 0) || !inside {
                probeEvent = 4;
            } else {
                if kind == down && probePhase == 0 && (x < 90.0) == probeLeft {
                    probeEvent = 1;
                    probePhase = 1;
                } else {
                    if kind == move && probePhase == 1 && !((x < 90.0) == probeLeft) {
                        probeEvent = 2;
                        probePhase = 2;
                    } else {
                        if kind == up && probePhase == 2 && !((x < 90.0) == probeLeft) {
                            probeEvent = 3;
                            probeLeft = !probeLeft;
                            probePhase = 0;
                        } else { probeEvent = 4; }
                    }
                }
            }
        }
    }
""",
    )
    insert("if 0 < pending {", "\n                probeSteps = probeSteps + 1;")
    # Additional targets are not drawn. Wire sizes identify which update
    # produced the visible response, even if the host drops another frame.
    insert(
        "on draw() {",
        """
    if probeSteps == 0 { target("z", 0, 0, 1, 1); }
    if probeSteps == 2 { target("zz", 0, 0, 1, 1); }
    if probeSteps == 3 { target("zzz", 0, 0, 1, 1); }
    if probeEvent == 1 { target("press", 0, 0, 1, 1); }
    if probeEvent == 2 { target("drag-moved", 0, 0, 1, 1); }
    if probeEvent == 3 { target("stroke-released", 0, 0, 1, 1); }
    if probeEvent == 4 { target("invalid-input", 0, 0, 1, 1); }
    probeSteps = 0;
    probeEvent = 0;
    probeFrames = probeFrames + 1;
    if probeFrames == 8 || probeFrames == 1808 { fps(0); }
""",
    )
    return source
