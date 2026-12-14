"""Check a live upgrade between two separately sealed VM installations."""

import argparse
from pathlib import Path
import shutil
import subprocess

from test_cell_tool import broker_directory
from test_rzui_distribution import APP, contents
from test_rzui_install import Installed


def verify(previous):
    for app in (previous, APP):
        subprocess.run(["rinzu", "bundle-verify", app], check=True)
    case = Installed()
    try:
        case.setUp()
        case.stage.chmod(0o720)
        update = case.app.rename(case.work / "update.app")
        shutil.copytree(previous, case.app, symlinks=True)
        scene = case.sdk.parent / "rzui/hello.rzui"
        installed = case.install(case.broker)
        expected = contents(case.sdk / "rzui-tools")
        case.assertEqual(contents(installed.parent), expected)
        case.assertTrue(installed.is_relative_to(case.home))
        case.call(case.cli, "check", scene)
        case.app.rename(case.work / "retired.app")
        update.rename(case.app)
        second = broker_directory(case)
        replacement = case.install(second)
        case.assertNotEqual(replacement.parent, installed.parent)
        case.assertTrue(replacement.is_relative_to(case.home))
        case.assertEqual(
            contents(replacement.parent), contents(case.sdk / "rzui-tools")
        )
        case.assertEqual(installed, case.cli.resolve(strict=True))
        case.assertEqual(contents(installed.parent), expected)
        case.assertEqual(replacement, case.install(broker_directory(case)))
        # The pre-existing broker must keep working after the app at the
        # original path has changed, including its VM's own sandbox policy.
        for broker in (case.broker, second):
            case.cli = broker / "bin/rzui"
            case.env["RINZU_RZUI_TOOL"] = str(case.cli)
            case.call(case.cli, "check", scene)
        print("distinct manifests, both sessions verified")
    finally:
        case.doCleanups()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "previous",
        type=Path,
        help="a different signed VM app. Set RZUI_APP_VM to the newer build",
    )
    verify(parser.parse_args().previous.resolve(strict=True))
