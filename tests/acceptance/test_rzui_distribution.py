"""Audit the sealed macOS app, its native examples and installed VM assets."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import tarfile
import tempfile
import unittest

from cell_broker import ROOT
from profile_rzui_resources import dependencies, files, inventory, mach_images, totals
from test_cell_tool import broker_directory

APP = Path(os.environ.get("RZUI_APP_VM", ROOT / "build/Rinzu Terminal.app")).resolve()
ASSETS = APP / "Contents/Resources/app/assets"
SDK = ASSETS / "cell-ui"
SAMPLES = ("hello", "orbit", "flock", "fluid", "layers")
CLIENTS = ("hello", "table", "motion", "panel", "ripples", "flock", "fluid")
TOOLS = ("rzui", "rzui-vm")
PROHIBITED = re.compile(
    rb"rinzu-(?:declarations|script)|__script-host|jit-(?:runtime\.dylib|functions\.bin|entry)|toolchain\.tar|trusted-v1"
)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def contents(root):
    return {path.relative_to(root).as_posix(): digest(path) for path, _ in files(root)}


def entries(root):
    return {x.name for x in root.iterdir()}


def version(value):
    parts = tuple(map(int, value.split(".")))
    return parts + (0,) * (3 - len(parts))


@unittest.skipUnless(APP.is_dir(), "set RZUI_APP_VM to a signed app")
class Distribution(unittest.TestCase):
    def runtime(self, folder, frameworks=None):
        # The SDK hashes its generated ABI contracts and tables on load.
        # Permit no other source files or images in a runtime directory.
        manifest = json.loads((folder / "manifest.json").read_text())
        self.assertEqual(manifest["schema"], "rinzu.source-package-bundle")
        self.assertEqual(manifest["version"], 2)
        deployed = contents(folder)
        del deployed["manifest.json"]
        images = {}
        for package in manifest["packages"]:
            for name, value in package["files"].items():
                self.assertRegex(
                    name,
                    r"^sdk-[a-f0-9]+/(?:native-contract\.h|source-(?:package\.h|table\.c|wrappers\.c|input-receipt\.json|package-v2\.json)|(?:native|source)-[a-f0-9]+\.dylib)$",
                )
                if frameworks and name.endswith(".dylib"):
                    images[Path(name).name] = value
                else:
                    self.assertEqual(deployed.pop(name), value, name)
        self.assertFalse(deployed)
        if frameworks:
            self.assertEqual(contents(frameworks), images)

    def inspect(self, root):
        inventory = list(files(root))
        info = totals(inventory)
        links = {
            p.relative_to(root).as_posix(): os.readlink(p)
            for p, _ in inventory
            if p.is_symlink()
        }
        self.assertEqual(
            links,
            {"Contents/MacOS/rinzu_terminal.resources": "../Resources/Runtime"}
            if root == APP
            else {},
        )
        for path, _ in inventory:
            if path.is_symlink():
                self.assertTrue(path.resolve(strict=True).is_relative_to(root))
                continue
            self.assertNotRegex(bytes(path.relative_to(root)), PROHIBITED)
            self.assertNotIn(
                path.suffix,
                (".rinzu", ".rs", ".toml", ".gz", ".zip", ".o", ".a", ".bin", ".py"),
            )
            if path.suffix == ".tar":
                self.assertEqual(path.parent, SDK / "examples")
            elif path.suffix in (".c", ".h") and path != SDK / "include/rzui.h":
                self.assertTrue(
                    path.parent.parent.name.endswith(
                        (".source-packages", "SourcePackages")
                    )
                )
            else:
                self.assertIsNone(PROHIBITED.search(path.read_bytes()), str(path))
        # The bundle's Info.plist alone cannot lower a Mach-O deployment target.
        minimum = json.loads((ASSETS.parent / "macos-app.json").read_text())[
            "minimumSystemVersion"
        ]
        images = mach_images(inventory)
        self.assertTrue(images)
        commands = subprocess.check_output(
            ["/usr/bin/otool", "-arch", "arm64", "-l", *images], text=True
        )
        targets = re.findall(r"^\s*minos ([0-9.]+)$", commands, re.MULTILINE)
        self.assertEqual(len(targets), len(images))
        for image, target in zip(images, targets):
            self.assertLessEqual(version(target), version(minimum), str(image))
        linkage = dependencies(inventory)
        for name in linkage["loads"]:
            self.assertTrue(
                name.startswith(("@", "/System/Library/", "/usr/lib/")), name
            )
            self.assertNotRegex(name.encode(), PROHIBITED)
        return dict(info, images=linkage["images"])

    def hosts(self, folder, names):
        required = {
            name + suffix
            for name in names
            for suffix in ("", ".resources", ".source-packages")
        }
        if names == TOOLS:
            required.update(("vm.sb", "spec", "skills"))
            self.assertEqual(
                contents(folder / "skills"), contents(ROOT / "commands/rzui/skills")
            )
            self.assertEqual(
                contents(folder / "spec"), contents(ROOT / "commands/rzui/spec")
            )
        self.assertEqual(entries(folder), required)
        for name in names:
            self.assertTrue(os.access(folder / name, os.X_OK))
            self.assertEqual(contents(folder / (name + ".resources")), {})
            self.runtime(folder / (name + ".source-packages"))

    def seal(self, tree, path):
        actual = sorted(f"{value}  {name}" for name, value in contents(tree).items())
        self.assertEqual(actual, sorted(path.read_text().splitlines()))

    def test_receipt(self):
        subprocess.run(["rinzu", "bundle-verify", APP], check=True)
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", APP], check=True)
        resources = ASSETS.parent.parent
        config = json.loads((ASSETS.parent / "macos-app.json").read_text())
        receipt = json.loads((resources / "BundleReceipt.json").read_text())
        for value in (config, receipt["config"]):
            self.assertEqual(value["resources"], ["macos-app.json", "assets"])
            self.assertCountEqual(
                value["executableResources"],
                ["assets/cell-ui/rzui-tools/" + n for n in TOOLS],
            )
        self.assertEqual(
            entries(APP / "Contents/MacOS"),
            {"rinzu_terminal", "rinzu_terminal.resources"},
        )
        self.assertEqual(
            entries(resources),
            {"app", "SourcePackages", "Runtime", "AOT.json", "BundleReceipt.json"},
        )
        self.assertEqual(entries(ASSETS.parent), {"macos-app.json", "assets"})
        self.assertEqual(
            entries(ASSETS),
            {"cell-ui", "rzui", "shell-integration", "terminfo", "title.txt"},
        )
        self.assertEqual(
            entries(SDK),
            {
                "rzui-tools",
                "rzui.sha256",
                "tool.sh",
                "include",
                "examples",
                "librzui.1.dylib",
            },
        )
        self.assertEqual(
            contents(ASSETS / "rzui"),
            {f"{n}.rzui": digest(ROOT / f"examples/rzui-vm/{n}.rzui") for n in SAMPLES},
        )
        self.assertEqual(
            contents(SDK / "include"),
            {"rzui.h": digest(ROOT / "packages/cell-ui/include/rzui.h")},
        )
        self.assertEqual(
            digest(SDK / "rzui-tools/vm.sb"),
            digest(ROOT / "commands/rzui/compat/vm.sb"),
        )
        self.seal(SDK / "rzui-tools", SDK / "rzui.sha256")
        self.hosts(SDK / "rzui-tools", TOOLS)
        self.runtime(resources / "SourcePackages", APP / "Contents/Frameworks")
        print("application", self.inspect(APP), flush=True)

    def test_archives(self):
        examples = SDK / "examples"
        self.assertEqual(
            entries(examples),
            {
                n + suffix
                for n in CLIENTS
                for suffix in (".tar", ".sha256", ".tar.sha256")
            },
        )
        for name in CLIENTS:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as work:
                archive = examples / f"{name}.tar"
                self.assertEqual(
                    digest(archive),
                    (examples / f"{name}.tar.sha256").read_text().strip(),
                )
                folder = Path(work)
                with tarfile.open(archive, "r:") as package:
                    seen = set()
                    for member in package:
                        path = Path(member.name)
                        self.assertTrue(member.isfile() or member.isdir())
                        self.assertFalse(
                            path.is_absolute() or ".." in path.parts or path in seen
                        )
                        seen.add(path)
                    package.extractall(folder, filter="data")
                self.seal(folder, examples / f"{name}.sha256")
                self.hosts(folder, [name])
                print(name, self.inspect(folder), flush=True)

    def test_installation(self):
        result = inventory(APP)
        self.assertEqual(result["archive"], 0)
        self.assertEqual(result["compiler"]["files"], 0)
        self.assertEqual(result["tools"], result["shared"]["expanded"])
        print(
            "installed",
            json.dumps({k: v for k, v in result.items() if k != "dependencies"}),
            flush=True,
        )
        with (
            tempfile.TemporaryDirectory() as home,
            socket.socket(socket.AF_UNIX) as listener,
        ):
            broker = broker_directory(self)
            listener.bind(str(broker / "attach"))
            subprocess.run(
                ["/bin/sh", SDK / "tool.sh", "install-rzui", broker / "attach"],
                env={"HOME": home, "PATH": "/usr/bin:/bin"},
                check=True,
            )
            self.assertEqual(contents(broker / "bin"), contents(SDK / "rzui-tools"))
            print("private", self.inspect(broker / "bin"), flush=True)


if __name__ == "__main__":
    unittest.main()
