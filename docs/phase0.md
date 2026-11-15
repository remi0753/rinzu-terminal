# フェーズ0の互換契約と検証結果

2026-11-15、macOS 26.6.2（25G83）arm64、Xcode 27.2（27B52）で実施。

公開ツールチェーンを SHA-256 で照合し、`modules add` で SDK を登録した。`rinzu.modules.lock` がアーカイブとソースツリーの digest を固定する。別ディレクトリで `modules sync --offline` による復元も確認した。検証用の一時インストール先まで記録する `rinzu.lock` は検証時に生成し、移植用の固定にはモジュールロックと `[toolchain]` を使う。 [Rinzu v0.4.0](https://github.com/remi0753/rinzu/releases/tag/v0.4.0) · [rinzu.macos v0.1.0](https://github.com/remi0753/rinzu-macos/releases/tag/v0.1.0) · [モジュールロック](../rinzu.modules.lock)

## 観測と照合

| 観測 | 照合する値 |
| --- | --- |
| terminal bytes | 受け入れ順の生バイトと resize の byte offset。NUL・不正 UTF-8 を含め、分割位置を変えて再生する。 |
| canonical grid | 行・列は 0 始まり。active screen、primary／alternate、セルの grapheme・幅／継続・属性・保護・リンク、カーソル・wrap、モード、パレット、履歴・論理行アンカーを比較する。同じ論理行を指す内部 ID は相対順へ正規化する。 |
| reply | parser の応答とその順序、accepted／rejected、unsupported・malformed・limit・cancel・incomplete の差分を比較する。応答の byte exact と、外部製品固有の表記を許容する比較は fixture の契約に従う。 |
| 入力結果 | raw key、IME、マウス、paste の入力と当時の mode から、処理した所有者、PTY へのバイトと順序、消費／拒否を比較する。 |
| 画面 | 1x／2x のデバイスピクセルと layer 順を比較する。CPU golden は RGBA8 sRGB byte exact。参照の GPU テストと同じ範囲では各 channel 1 の丸め差を許容する。 |
| 操作 | job、window／tab／pane の対象、生存世代、focus／resize／close と操作後の状態を比較する。 |
| 権限 | allow／deny／確認の判断と、PTY、pasteboard、通知等に生じた副作用を確認する。OS の許可結果は実サービスを使う試験で取得する。 |
| 資源 | admission／完了／回収の時点で handle、FD、子、キュー、GPU、window 等を数え、終了時の残量と上限を比較する。 |

## Headless transport

fake と native は同じ Owner-local `Transport` の `submit`、`receive`、`close` を使う。試験入力は固定の合成バイト列で、連番に応じて内容が変わる。0〜65,536 byte の要求を FIFO で受け入れ、最大 4 件を予約する。`receive` の `Some(empty)` は 0 byte のペイロード、`None` は受け入れ済みの要求が空の状態。`Full` の要求は FIFO の順序、長さ、データに影響しない。 [typed API](../packages/terminal-transport/src/transport.rinzu)

- native の opaque queue は Owner が持ち、pthread は C 側のスロットだけを操作する。1 キューの C ペイロード領域は最大 256 KiB。物理 publish は producer による最後のスロットアクセスで、completion v2 の通知先だけが publish 後に残る。 [C ABI](../packages/terminal-transport/native/transport.h) · [実装](../packages/terminal-transport/native/transport.c)
- Owner は完了を await してから、C 所有の span を `ByteArray` にコピーする。copy の後に ACK してスロットを再利用する。Rinzu 側で保持するコピーの生存期間は呼び出し側の責務となる。
- receiver は一件ずつ実行する。呼び出し側が receiver を settle し、`close` が新規 admission を止め、受け入れ済みの完了を drain／ACK して producer を join する。受理済みの未着手スロットはデータを捨てて完了を publish する。同じ handle の `close` は再呼び出しできる。
- JIT／AOT は 0、1、4,096、65,535、65,536 byte で fake と一致した。満杯、ACK による再受付、native 領域を異なる内容で再利用した後の managed copy、実際の v2 通知、未受領 4 件を残した close、再 close を確認した。終了時に live queue、pthread、pending read はいずれも 0。 [headless 検証](../probes/headless/src/main.rinzu)

測定は `CLOCK_MONOTONIC` で、4 件ずつの enqueue・合成データ生成・v2 待機・`ByteArray` コピー・ACK を含む。サイズごとに 1 MiB の warmup 後、16 MiB を 5 回測り、`total_bytes / 2^20 / (elapsed_ns / 10^9)` を算出する。表はこの Mac での中央値（MiB/s）。PTY の syscall、VT・Unicode 処理、描画は各フェーズの workload で測る。

| 1 read | JIT | AOT |
| --- | ---: | ---: |
| 4 KiB | 465 | 486 |
| 16 KiB | 1,179 | 1,181 |
| 64 KiB | 1,725 | 1,748 |

フェーズ1は real PTY、short read／write、EOF と子 exit の突合、read credit、FD／reap を検証する。製品の read credit は consumer ACK まで保持する。フェーズ2は同じ順序で byte stream を parser に渡し、全分割で grid と reply が一致することを照合する。

## デスクトップと配布の境界

| 検証 | 結果と次の変更先 |
| --- | --- |
| AppKit と Metal | 実デスクトップで物理 Main と `NSApplication` の run loop を確認。4 byte の Metal upload／compute／wait／readback に成功し、SDK の live window・view・GPU・queue 等は終了後 0。JIT と AOT が一致し、別ディレクトリに移設した ad-hoc 署名済み `.app` を LaunchServices で起動して UTF-8 資源を読み込めた。 |
| キーと IME | フォーカスした Metal surface の responder にアプリ内で合成した Shift+A down/up を渡した。view ID、keyCode、modifier が届き、文字列と repeat は空／0。responder の `NSTextInputClient` 適合は 0。raw text／repeat と marked text・commit・候補位置は `rinzu-macos` の担当。キーと IME／メニューの製品ルーティングは端末側。物理キーボードと日本語 IME の実操作は後続の受け入れで確認する。 |
| Swift／App Intents | Swift 6 の object／dylib と実 `Metadata.appintents` を生成できた。`rinzu bundle` は `Contents/Resources/app` に配置する。OS 向けの直下 `Contents/Resources/Metadata.appintents` に移して再署名すると、OS の署名検証は通り、`bundle-verify` は inventory 不一致を検出する。Swift ビルドと action ingress は製品側、署名・receipt 生成前の配置を指定する汎用インターフェースは Rinzu 本体。Shortcuts の実登録は未検証。 |
| AOT provider の再署名 | headless の provider を別 identifier で ad-hoc 再署名すると署名検証に通り、provider の SHA-256 が変わり、Rinzu の AOT startup は `invalid source package artifact` で終了した。最終署名済みの provider を startup の整合性検証に取り込む処理は Rinzu 本体と配布工程の境界。Developer ID と公証の受け入れは後続。 |
| macOS x86_64 | 同じ C caller／callback は Rosetta で 42 を返した。Rinzu の caller／capturing callback／timer 後の continuation は arm64 の JIT／AOT で成功。公開版に `--target x86_64-apple-darwin` を指定すると `check`／`run`／`build` は target 選択で拒否する。macOS x86_64 の Rinzu 実行と Intel 実機の確認には本体の対象・ABI・continuation 対応が必要。 |

[AppKit probe](../probes/macos/responder.m) · [Swift／署名／ABI 再現](../tools/phase0_platform.sh) · [Rinzu のサポート範囲](https://github.com/remi0753/rinzu/blob/v0.4.0/docs/reference/support.md)

## 再現手順

リポジトリのルートから、公開版 Rinzu v0.4.0 を PATH に置いて実行する。`verify-aot` は一致した失敗も報告できるため、どちらも `outcome=success` を確認する。GUI の試験はログイン済みの macOS デスクトップで実行する。


ベンチと bundle の生成・起動は一時領域で実行する。`open` の標準出力には `metal=readback resource=utf8` と `appkit_resources=0` が出る。

```sh
(
  set -eu
  phase0_work=$(mktemp -d "${TMPDIR:-/tmp}/rinzu-phase0.XXXXXXXX")
  trap 'rm -rf -- "$phase0_work"' EXIT
  export RINZU_CACHE_DIR="$phase0_work/cache"
  rinzu run probes/headless -- --bench
  rinzu build probes/headless --output "$phase0_work/headless-aot"
  "$phase0_work/headless-aot" --bench
  rinzu bundle . --output "$phase0_work/Rinzu Terminal.app"
  rinzu bundle-verify "$phase0_work/Rinzu Terminal.app"
  mkdir "$phase0_work/relocated"
  mv "$phase0_work/Rinzu Terminal.app" "$phase0_work/relocated/"
  open -n -W -a "$phase0_work/relocated/Rinzu Terminal.app" \
    --stdout "$phase0_work/app.stdout" --stderr "$phase0_work/app.stderr" --args --phase0-smoke
  cat "$phase0_work/app.stdout"
)
```
