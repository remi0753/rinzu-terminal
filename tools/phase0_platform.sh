#!/bin/sh
set -eu

project=$(CDPATH='' cd "$(dirname "$0")/.." && pwd)
probe="$project/probes/macos/platform"
rinzu=$(command -v "${1:-rinzu}")
test "$("$rinzu" --version)" = "rinzu 0.4.0"
test "$(uname -sm)" = "Darwin arm64"
work=$(mktemp -d "${TMPDIR:-/tmp}/rinzu-phase0-platform.XXXXXXXX")
trap 'rm -rf -- "$work" && test ! -e "$work"' EXIT
export RINZU_CACHE_DIR="$work/rinzu-cache"
export TMPDIR="$work"

xcrun clang -arch arm64 -Wall -Wextra -Werror -c "$probe/abi.c" -o "$work/abi.arm64.o"
"$rinzu" verify-aot "$probe/abi.rinzu" --native-object "$work/abi.arm64.o" --native-header "$probe/abi.h" > "$work/abi.arm64.log"
cat "$work/abi.arm64.log"
grep -q 'outcome=success' "$work/abi.arm64.log"
xcrun clang -arch x86_64 -mmacosx-version-min=14.0 -Wall -Wextra -Werror \
  -DRINZU_C_PROBE "$probe/abi.c" -o "$work/abi.x86_64"
/usr/bin/arch -x86_64 "$work/abi.x86_64"
xcrun clang -arch x86_64 -mmacosx-version-min=14.0 -c "$probe/abi.c" -o "$work/abi.x86_64.o"
for command in check run build; do
  if "$rinzu" "$command" "$probe/abi.rinzu" --target x86_64-apple-darwin \
      --native-object "$work/abi.x86_64.o" --native-header "$probe/abi.h" > "$work/cross.log" 2>&1; then
    echo "expected $command to reject x86_64-apple-darwin" >&2
    exit 1
  fi
  grep -q 'cross target is unsupported' "$work/cross.log"
  printf 'Rinzu %s x86_64-apple-darwin: cross target is unsupported\n' "$command"
done

swiftc=$(xcrun --find swiftc)
toolchain=$(dirname "$(dirname "$(dirname "$swiftc")")")
sdk=$(xcrun --sdk macosx --show-sdk-path)
xcode_build=$(xcodebuild -version | sed -n 's/^Build version //p')
target=arm64-apple-macos14.0
app_source="$work/intent-source"
mkdir -p "$app_source/src" "$work/swift-cache"
printf '["AppIntent"]\n' > "$work/protocols.json"
printf '%s\n' "$probe/Intent.swift" > "$work/sources.list"
printf '%s\n' "$work/Intent.swiftconstvalues" > "$work/const-values.list"
"$swiftc" -c -parse-as-library -swift-version 6 -warnings-as-errors \
  -target "$target" -sdk "$sdk" -module-cache-path "$work/swift-cache" \
  -module-name RinzuPhase0Probe -emit-const-values -emit-const-values-path "$work/Intent.swiftconstvalues" \
  -Xfrontend -const-gather-protocols-file -Xfrontend "$work/protocols.json" \
  -o "$work/Intent.o" "$probe/Intent.swift"
"$swiftc" -emit-library -target "$target" -sdk "$sdk" -o "$work/Intent.dylib" "$work/Intent.o"
xcrun appintentsmetadataprocessor --output "$app_source" --toolchain-dir "$toolchain" \
  --module-name RinzuPhase0Probe --sdk-root "$sdk" --xcode-version "$xcode_build" \
  --platform-family macOS --deployment-target 14.0 --target-triple "$target" \
  --source-file-list "$work/sources.list" --swift-const-vals-list "$work/const-values.list" \
  --no-app-shortcuts-localization --force
metadata="$app_source/Metadata.appintents"
python3 - "$metadata/extract.actionsdata" <<'PY'
import json
import sys
from pathlib import Path

actions = json.loads(Path(sys.argv[1]).read_bytes())["actions"]
assert set(actions) == {"Phase0ProbeIntent"}
assert not actions["Phase0ProbeIntent"]["parameters"]
PY
test -s "$metadata/version.json"
cat > "$app_source/rinzu.toml" <<'EOF'
[package]
name = "rinzu_phase0_intent"
language = "0.5"
EOF
printf 'fn main() {}\n' > "$app_source/src/main.rinzu"
cat > "$app_source/macos-app.json" <<'EOF'
{
  "schema": "rinzu.macos-app-v1",
  "identifier": "dev.rinzu.phase0.intent",
  "name": "Rinzu Phase 0 Intent",
  "minimumSystemVersion": "14.0",
  "resources": ["Metadata.appintents"]
}
EOF
"$rinzu" fmt "$app_source/src" --write
"$rinzu" fmt "$app_source/src" --check
app="$work/Intent.app"
"$rinzu" bundle "$app_source" --output "$app"
"$rinzu" bundle-verify "$app"
resources="$app/Contents/Resources"
cmp "$metadata/extract.actionsdata" "$resources/app/Metadata.appintents/extract.actionsdata"
test ! -e "$resources/Metadata.appintents"
mv "$resources/app/Metadata.appintents" "$resources/Metadata.appintents"
/usr/bin/codesign --force --sign - --timestamp=none "$app"
/usr/bin/codesign --verify --strict "$app"
if "$rinzu" bundle-verify "$app" > "$work/staging.log" 2>&1; then
  echo 'expected bundle receipt to reject the relocated metadata' >&2
  exit 1
fi
cat "$work/staging.log"
grep -Eq 'inventory|receipt|missing|unexpected' "$work/staging.log"
echo 'App Intents metadata: generated, generic staging verified, OS staging requires an updated receipt'

headless="$work/project/probes/headless"
transport="$work/project/packages/terminal-transport"
mkdir -p "$headless" "$transport"
cp -R "$project/probes/headless/rinzu.toml" "$project/probes/headless/src" "$headless/"
cp -R "$project/packages/terminal-transport/rinzu.toml" \
  "$project/packages/terminal-transport/src" "$project/packages/terminal-transport/native" "$transport/"
"$rinzu" build "$headless" --output "$work/headless"
"$work/headless" > "$work/headless.stdout" 2> "$work/headless.stderr"
grep -q 'registered_v2_wake=pass' "$work/headless.stdout"
provider=$(python3 - "$work/headless.source-packages" <<'PY'
import json
import sys
from pathlib import Path

directory = Path(sys.argv[1])
packages = json.loads((directory / "manifest.json").read_bytes())["packages"]
package, = [item for item in packages if item["package"] == "rinzu_terminal.transport"]
provider, = [path for path in package["files"] if Path(path).name.startswith("native-") and path.endswith(".dylib")]
print(directory / provider)
PY
)
before=$(/usr/bin/shasum -a 256 "$provider")
cp -p "$provider" "$work/original-provider"
/usr/bin/codesign --force --sign - --identifier dev.rinzu.phase0.provider --timestamp=none "$provider"
/usr/bin/codesign --verify --strict "$provider"
after=$(/usr/bin/shasum -a 256 "$provider")
test "$before" != "$after"
if "$work/headless" > "$work/resigned.stdout" 2> "$work/resigned.stderr"; then
  echo 'expected AOT startup to reject the re-signed provider' >&2
  exit 1
fi
cat "$work/resigned.stderr"
grep -Fxq 'rinzu: invalid source package artifact during AOT startup' "$work/resigned.stderr"
mv "$work/original-provider" "$provider"
"$work/headless" > "$work/restored.stdout" 2> "$work/restored.stderr"
cmp "$work/headless.stdout" "$work/restored.stdout"
echo 'AOT provider: valid new signature, changed digest, startup rejected'
