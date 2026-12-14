# ペインのセル描画インターフェース

ここでは現在の C ABI、Rinzu SDK、端末との転送を扱う。
`.rzui` の構文例と Agent 用の操作は [RZUI Script の設計案](rzui-script.md)、
実装済みの範囲と検証予定は[実装計画](rzui-plan.md#現在の到達点と次の作業)を参照。

コマンドがペイン内のレイアウトと TUI のセルを作り、`rinzu_terminal` が
シェルと合わせて描画する。元の PTY にパネルを併設する場合は `OpenPanel` を使う。
全画面を使う場合や別のシェルを配置する場合は `Open` を使う。
ペインごとに同時に接続できる UI コマンドは一つ。
性能目標は、60 Hz のディスプレイで、完成済みの画面が毎周期届く
場合に約 60 fps で表示すること。

通常起動では、ペインの全領域で元のシェルの入出力を表示する。接続や起動要求の
受理は描画を切り替えない。現在の寸法に合い、内容と配置の検証を通過した最初の
完成フレームを適用する時点で、指定されたセルとシェル領域を有効にする。検証に
失敗した場合は現在の表示を使い、接続が終わると元のシェルを全領域に戻す。

描画側は、その時点で準備できている画面を使う。コマンドが計算中なら、端末は
前回の UI を表示しながら、シェルの出力とユーザー入力を処理する。たとえば
コマンドが 200 ms に一度画面を送る場合、UI の内容は最大で毎秒 5 回変わる。
シェルと端末側のカーソルや選択表示は端末の描画周期で更新できる。

状態から `view` で画面を作る API と、行ごとの比較は vercel-labs/tui を参考に
する。ここではセルを端末側で受け取り、既存の Metal 描画に合成する。
[view の実装](https://github.com/vercel-labs/tui/blob/f470e90151876afb4612c0177875188d25986b2b/packages/tui/src/app/app.ts#L440-L461) ·
[行比較の実装](https://github.com/vercel-labs/tui/blob/f470e90151876afb4612c0177875188d25986b2b/packages/tui/src/cells/renderer.ts#L353-L411)

## API へのアクセス

現行の入口は、Rinzu Terminal 内のシェルから接続するローカルのバイト列 API。
配布用アプリでは[同梱例](#インストール済みアプリのシェルから始める)を使える。
以下の Python 3 の検証用コマンドはこのリポジトリのルートで実行する。ライブシェルと時計付きのダッシュボードが同じペインに
表示される。終了するには、内側のシェルで `exit` を実行する。
[デモコマンド](../examples/ui-support)

```sh
./examples/ui-support --shell=/bin/zsh
```

### 前景のアプリと並べて表示する

```sh
./examples/ui-support --panel right
./examples/ui-support --panel bottom
```

それぞれ Ctrl-C で終了する。アプリに同梱する Rinzu 版の[短い例](../examples/cell-ui/panel/src/main.rinzu)は
`await ui.launchPanel(ui.right, 24, scene)` で右側に 24 列を希望する。
下側は `ui.bottom` で行数を指定する。C の場合は
`rzui_open_panel(RZUI_RIGHT, 24, &session)` の後、`rzui_next` で `RZUI_VIEWPORT` を待つ。
旧版ホストが接続を閉じた場合は、呼び出し元で通常のテキスト表示などに戻す。

このモードでは元の PTY とフォーカスを保つ。前景の親プロセスが対話を継続するには、
同じ前景プロセスグループの子で接続を維持する。単独で起動したコマンドは終了すると表示も消える。
パネルをクリックすると入力がパネルに移り、元の PTY をクリックすると元に戻る。
シェル矩形は必ずゼロにする。ホストは最小 16 列 × 4 行と 48 × 64 pt を元の PTY に残し、
残りの空間に収まるよう希望寸法を縮める。1 セル分も残らないときとタブの非表示中は
仮の 1 × 1 を通知する。`rzui_panel_flags(session) & RZUI_PANEL_HIDDEN` なら提出を止め、
次の寸法通知を待つ。復帰時は新しい世代で画面を作り直す。

### インストール済みアプリのシェルから始める

配布用 `.app` のシェルでは、同梱の Cell UI ツールの場所を `RINZU_CELL_UI_TOOL` に設定する。
任意の作業ディレクトリからサンプルを実行したり、自作のプロジェクトを作ったりできる。

```sh
/bin/sh "$RINZU_CELL_UI_TOOL" example panel
/bin/sh "$RINZU_CELL_UI_TOOL" init ./my-pane
cd ./my-pane
/bin/sh "$RINZU_CELL_UI_TOOL" run .
```

`example` は `hello`、`table`、`motion`、`panel`、`ripples`、`flock`、`fluid` を選べる。最初の起動時に、選んだ例と実行に必要なファイルだけを接続窓口の専用ディレクトリへ展開する。
同じセッション内の次回起動時にはアプリ同梱の SHA-256 一覧で照合する。展開途中や不一致の場合は
別の一時領域で実行し、コマンド終了時に削除する。再利用分は端末が接続窓口を閉じるときに削除する。
`init` は同じ `Client`、`Canvas`、描画ループと
共有ライブラリを新しいプロジェクトにコピーする。`src/main.rinzu` の `draw` を編集し、
再度 `run .` を呼べば確認できる。配布用ビルドは Rinzu 処理系も同梱する。
現行の `run` は処理系を一時展開して通常の `rinzu run` に引数を渡す。
単体ソースは `rzui run --trusted main.rinzu` で同梱 SDK を解決できる。
[制限付き Script](rzui-script.md#書いて動かす) は管理された開発用の入力だけを対象とし、外部生成コードの自動実行は保留している。

同梱例の起動時と、Rinzu SDK の `launch` 系の入口は、未指定の場合だけ
`RINZU_EVIDENCE_OUTPUT` を `/dev/null` に設定する。AOT 実行時の内部レポートを記録する場合は
起動前にこの変数へ出力パスを指定する。接続エラーなどの診断は引き続き標準エラーへ出す。

`hello`、`table`、`motion` はシェル矩形をゼロにしてペイン全域に描画し、Esc で元のシェルに戻る。それぞれ個別の
アプリケーションパッケージとしてビルドできる。`Client` がビューポートと入力を受け取り、
各例が `Canvas` に行順でセル区間を追加する。Rinzu SDK はビルド時に
`librzui.1.dylib` をリンクし、公開 C ABI に区間を直接渡す。入力イベントのバイト列から
フィールドを読み取る処理と UTF-8 のデコードも Rinzu が行う。端末とクライアントは、文字の分割と
表示幅の計算に Rinzu の標準 SDK `rinzu.unicode` を使う。
[個別のビルドと実行方法](../examples/cell-ui/README.md) ·
[Rinzu Client](../packages/cell-ui/src/client.rinzu) ·
[Canvas](../packages/cell-ui/src/canvas.rinzu)

### 提出した画面と項目を照合する

`Canvas.presentId(client)`、`Client.presentId(runs, textBytes)`、
`Client.presentPixelsId(width, height, rgba)` は提出できたときに `Some(frameId)` を返す。
準備中・非表示・提出待ちなら `None`。検証エラーや通信エラーは例外で返す。
`Client.pollFrame()` はイベントがあれば `Some(FrameEvent)` を返す。
`packet.event` は従来の `Event`、`packet.frameId` は `Result` では受理・拒否した提出の ID、
`Input` では入力に付いた ID、`Resized` と `Closed` では 0。受理後にも実表示までの待ちがある。
既存の `present`、`presentPixels`、`poll` と `Program` も使用できる。両方の poll は同じキューを消費する。

[表の例](../examples/cell-ui/table/src/main.rinzu)では `ui.launchTracked(build)` が接続ごとに
`ui.TargetHistory` を作り、`build(history)` に渡す。各画面の `frame.targets` にデータの版
`revision`、選択中の ID `selection` を設定し、描いた順に `add(id, x, y, width, height)` で
半開のセル矩形を登録する。重なりは最後の項目が優先。1 枚 256 件、ID は重複なしで UTF-8 の 1〜128 バイト。
ID は行の位置に依存させず、データの削除や置換時は版を進める。

`history.resolve(input, screen.generation, revision, selection)` は `Press`、`Drag`、`Confirm`、
`Cancel`、`None` のいずれかを返す。押下と解放で項目の ID と版が一致した場合だけ確定する。
Enter は入力先の画面と現在の選択 ID・版・寸法世代を照合する。
矢印キーで移動するときは、移動前後の ID を
`history.selectByKey(input, screen.generation, revision, previousId, nextId)` に渡す。
受理済みの画面上で移動元と移動先を確認できれば、次の画面が表示される前の Enter でも
移動先を 1 回だけ確定できる。連続移動では直前の移動先が次の移動元になる。
拒否、対象の消失、版・世代の変更、ポインターの押下、切断で移動の記録を破棄する。

表は Enter の入力を次の描画まで保持する。送信中の画面の結果が決まってから元の
`frameId` で解決し、古い世代や移動先が画面外だった場合など、照合できないときは
`Enter again` と対象名を表示する。選択が変わった場合に保留中の Enter を新しい項目へ転用しない。

独自ループでは提出成功時に `history.offer(frame.targets, client.screen, id)`、
応答時に `history.result(packet.frameId, accepted)`、寸法世代変更と切断時に `history.reset()` を呼ぶ。
保留 1 枚と直近 64 枚の受理済み履歴を分け、記録外の ID を新しい画面に読み替えない。
同じセルを再提出しても、別の項目を指す場合がある。端末は受理だけでは入力先を変えない。
同じ世代で、実表示を確認した最新の提出から数えて 64 枚が受理済みになると、
端末は次の `Offer` を許可する前に実表示の進行を確認する。表示中の ID がこの履歴から
外れる場合は `Offer` を 1 件だけ保留し、実表示が進んだら `Grant` を返す。
待機中も入力と切断を処理し、世代が変われば旧世代の提出を拒否する。拒否された ID は件数に含めない。

パネルでは `await ui.launchPanelTracked(edge, cells, build)` を使う。
`launchPanel` と同じ配置指定で、描画ループが管理する履歴を `build` に渡す。
次の例は先頭行を押して同じ行で離したときだけ表示を変える。下に置くには末尾を
`ui.launchPanelTracked(ui.bottom, 6, scene)` に変える。

```rinzu
import rinzu_terminal.cell_ui as ui;

class Label {
    text: String
}

fn scene(history: ui.TargetHistory) -> ui.Program {
    let label = Label(text: " Drag here");
    let view = ui.view(
        fn (frame: ui.Canvas) {
            frame.title(label.text);
            frame.targets.add("item", 0, 0, frame.columns, 1);
        }
    );
    return {
        ...view,
        input = fn (event: ui.Input, screen: ui.Viewport) -> Bool {
            let action = history.resolve(event, screen.generation, 0, "");
            if action == ui.Action.Confirm(id: "item") {
                label.text = " Confirmed";
                return true;
            }
            return false;
        }
    };
}

async fn main() {
    await ui.launchPanelTracked(ui.right, 24, scene);
}
```

パネルでは移動中も押下した ID で `Drag` を受け取れる。外側での解放や寸法変更時は
`Cancel` で操作を終える。切断時には履歴が破棄される。
[操作列を記録する例](../tests/acceptance/cell-client/src/tracked.rinzu)も参照。

### アニメーションをパネルに描く

```sh
/bin/sh "$RINZU_CELL_UI_TOOL" example ripples
/bin/sh "$RINZU_CELL_UI_TOOL" example flock
/bin/sh "$RINZU_CELL_UI_TOOL" example fluid
```

[波紋の例](../examples/cell-ui/ripples/src/main.rinzu)は、`animated = true` を指定し、
`ui.launchPanel` で表示を始める。`draw` が受け取る `frame.timeMillis` は描画開始時の単調時計、
`frame.deltaMillis` は連続描画中の前回提出した画面の描画開始からの経過時間（ms）。
初回、寸法変更直後、継続描画を停止した後の最初の描画では 0。
`frame.generation` で寸法世代の変更を区別できる。

各 `draw` の開始時に `frame.animated` は `Program.animated` の値に戻る。
例えば `frame.animated = !scene.paused` とすると、停止を反映した画面の提出後は
入力処理で `true` を返したときと寸法変更時にだけ描画する。待機中も Esc と切断を処理する。

- [群れと流体](../examples/cell-ui/simulations/src/scenes.rinzu)のように画素を繰り返し書く場合は、
  `ui.PixelBuffer.create(width, height)` を状態に保持する。初期値は透明な黒。
  `clear(rgb)`、`pixel(x, y, rgb)`、`set(x, y, rgb, alpha)`、`shade(colorAt)` で上書きし、
  `frame.image(buffer)` でその時点の内容を取り込む。領域外の点は無視し、色とアルファ（0〜255）を検査する。
  `buffer.snapshot()` が返す RGBA8 は、その後の変更の影響を受けない。
- 座標ごとの計算で描く場合は `frame.pixels(width, height, colorAt)` に
  `fn (x: Int, y: Int) -> Int` を渡す。左上が原点で、戻り値は不透明な `0xRRGGBB`。
- すでに画像がある場合は `frame.rgba(width, height, bytes)` で 1 枚を渡す。
  左上から行順、パディングなし、sRGB、アルファ乗算前の RGBA8。パネルのセル領域に合わせて
  最近傍補間で拡縮する。セルと画像はフレームごとに切り替えられる。同じ画面への混在は未対応。
- 低水準 API は `Client.supportsPixels()` と `Client.presentPixels(...)`。
  C では `rzui_panel_flags(session) & RZUI_PANEL_PIXELS` を確認してから
  `rzui_submit_pixels(session, generation, width, height, rgba, bytes, &frame_id)`。
  提出成功後は入力バッファを再利用できる。セルと同じく `rzui_next` で転送を進める。
- ポインターの `ui.Input.frameId` はイベント発生時刻以前に表示を確認した最新フレームの ID。
  座標はセル単位で左上が (0, 0)。押下（8）と解放（9）で ID が変わることがある。
  パネルは移動（10）も受け取る。最初の移動をすぐ送り、短時間の連続移動は最新位置にまとめる。
  `ui.mouseCancel`（11、C では `RZUI_POINTER_CANCEL`）は押下時の ID を返す。ドラッグ状態を解除し、
  座標を使った選択を確定しない。キーボード入力の ID は直近の GPU 描画完了時点のもの。

### C ABI で接続する

配布用 `.app` は Apple Silicon macOS 向けの `librzui.1.dylib` と `rzui.h` を同梱する。
ペイン内では `RINZU_CELL_UI_LIBRARY` にライブラリのパス、`RINZU_CELL_UI_INCLUDE` に
ヘッダーのディレクトリが入る。C からリンクでき、Python の `ctypes` など各言語の FFI
からも同じ固定幅整数と C の構造体で呼び出せる。ライブラリは公開済みの RZUI バイト列 API に接続する。
[C ヘッダー](../packages/cell-ui/include/rzui.h) ·
[C の実行例](../examples/cell-ui/hello.c) ·
[Python の実行例](../examples/cell-ui/hello.py) ·
[ビルドと起動方法](../README.md#use-the-cell-ui-api-from-other-languages)

`rinzu run .` で端末を開いた場合、上の環境変数はソースツリー内の `packages/cell-ui` を指す。
C・Python から直接使うときは、リポジトリのルートで先に [`./scripts/build-cell-ui.sh`](../scripts/build-cell-ui.sh)
を実行する。例のソースは `examples/cell-ui/hello.c` と `examples/cell-ui/hello.py` にある。
配布アプリと、開発時の `example`・`init` にはこの事前ビルドは不要。

- `rzui_open` がフォアグラウンドのペインに接続し、`Open` を送る。シェルのパスと引数を指定できる。
  `rzui_open_default` は端末の既定シェルで接続する。
- `rzui_next` が `RZUI_VIEWPORT`、`RZUI_FRAME_RESULT`、`RZUI_INPUT` を返す。
  待機時間をミリ秒で指定し、`0` ならポーリングする。タイムアウトは `RZUI_AGAIN`。
- 区間を個別に渡す場合は `rzui_frame_create` でビルダーを作る。`rzui_frame_begin` に区間数と
  UTF-8 の合計バイト数の上限を渡し、`rzui_frame_add` で行順に区間を追加する。追加時にテキストを
  コピーする。`rzui_frame_submit` に現在の世代とシェル矩形を渡して送信し、`rzui_frame_destroy`
  で解放する。ビルダーは次のフレームにも再利用できる。Rinzu、C、Python のサンプルがこの API を使う。
- 区間の配列をまとめて渡す場合は `rzui_submit` を使う。どちらの送信 API もテキストの占有列数を受け取り、
  同じ検証を経てフレームをコピーし `Offer` を送る。次の `rzui_next` で `Grant` と本文転送が進む。
  送信中の次フレームは `RZUI_PENDING` になり、リサイズ前の世代は `RZUI_STALE_VIEWPORT` になる。
- `rzui_close` がパイプを閉じる。セッションは一つのスレッドから操作する。ABI の版は
  `rzui_abi_version`、終了やエラーの説明は `rzui_status_string` で取得できる。

整数の最小・最大と範囲への制限には `rinzu.int` を使う。RZUI の固定幅フィールドは
`rinzu.bytes.endian` で読み書きする。メッセージ種別とレコード構造は端末側で定義する。
[RZUI の形式](../src/cell-ui/wire.rinzu)

### シェルから接続する

1. Rinzu Terminal はアプリのインスタンスごとに、所有者専用の一時ディレクトリ
   に Unix ドメインソケットを作る。通常のシェルには接続先を `RINZU_UI_SOCKET`
   で知らせる。クライアントはこのパスに接続して `RZUI` と 1 バイトの
   バージョン `01` を送る。パスは接続先を見つけるための情報として扱う。端末は接続
   ごとに、サイズと期限を制限した要求を一件だけ処理する。
2. 端末が `getpeereid` と `LOCAL_PEERPID` で OS のピア資格情報を取り、接続元のユーザーと
   プロセスを確認する。そのプロセスの制御端末とプロセスグループを、端末が
   所有する PTY と現在のフォアグラウンドグループに照合して起動元ペインを選ぶ。
   引き渡し直前にも照合し、接続をプロセスの寿命と PTY セッションの世代に
   結びつける。一つのペインに有効な接続は一つ。
3. 接続を受理したら、端末は 1 バイトの `00` とともに `SCM_RIGHTS` で二本の匿名
   パイプの片端を渡す。順序はコマンド側から見た読み取り端、書き込み端。
   クライアントは端の個数を確認し、`FD_CLOEXEC` を設定して引き取る。引き渡し後は
   起動用ソケットと端末側の受け渡し用の複製を閉じる。以降のフレームとイベントは
   パイプで直接やり取りする。

対象は Rinzu Terminal の PTY に直接つながるローカルのフォアグラウンド
ジョブ。起動元を照合できなければ `01`、使用中のペインなら `02` を返す。
不正なヘッダーや時間切れの場合は起動用ソケットの切断で失敗を通知する。
端末が前景ジョブの交代、PTY の終了、または接続の切断を検出した時点で描画
セッションを閉じる。
[Darwin のソケット資格情報](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/sys/un.h) ·
[ファイル記述子の受け渡し](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/sys/socket.h) ·
[現行の PTY 前景グループの取得](../packages/pty/native/pty.c#L274-L279)

### アプリから直接起動する場合の旧案

以下は未実装の検討記録。現行の dylib は `RINZU_UI_SOCKET` を使う。
Agent 連携では[前景の管理プロセス](rzui-script.md#発見とセッションの所有者)を経由する計画。

端末がコマンドを直接起動する場合は、起動時のペイン選択に基づいて同じ二本の
パイプを渡す。コマンド側の読み取り端は `RINZU_UI_READ_FD`、書き込み端は
`RINZU_UI_WRITE_FD` に番号を入れる。`connectPane()` はこの組を引き取り、
`FD_CLOEXEC` を設定する。SDK を使わない言語でも、継承したファイル記述子の
バイト列を読み書きすれば同じプロトコルを使える。

### 接続後に最初の画面を送る

クライアントは表示先に応じて最初のメッセージを選ぶ。

- `OpenPanel` では辺と希望寸法を送り、`PanelViewport` を待つ。元の PTY を維持し、
  パネルが可視で画像に対応していれば、画像か文字セルを送れる。
- `Open` では内側で起動するシェルの絶対パス・引数の配列を送り、`Viewport` を待つ。
  シェルの指定を省略した場合は端末の設定を使う。初回の空でない有効な
  `terminalRect` を適用するときに、その寸法で内側の PTY を開く。

完成画面を用意してから `Offer` を送り、`Grant` を受け取ったら `Frame` または
`Pixels` を送って `Result` を待つ。標準入力と標準出力は通常の入出力に使える。
接続の所有者は終了時に両端のファイル記述子を閉じる。

## コマンド向け SDK の初期案

以下の TypeScript 風の記述は初期の検討記録。`connectPane`、`runPane`、次のフレームの待機枠、
入力確定文字列は現行 SDK の仕様に含めない。実装済みの呼び出し方は[API へのアクセス](#api-へのアクセス)、
今後の上位 API は [RZUI Script](rzui-script.md) を参照。

座標はペインの左上を原点とする整数の列・行。矩形の右端と下端は範囲に含めない。
端末が現在の列数、行数、表示幅の規則、ビューポートの世代番号を通知する。
シェルと UI は同じセル境界を使う。ピクセル座標への変換とスケール係数は端末が
管理する。列数、行数、またはクライアントに通知した表示幅の規則が変わると、
端末は世代番号を進める。

| 操作                                   | 契約                                                                                                                                         |
| -------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| `connectPane({ shell })`               | 起動元のペインへ接続し、最初の `Viewport` を受信してハンドルを返す。`shell` は実行ファイルと引数の配列。                                     |
| `pane.beginFrame(viewport)`            | 通知された世代に対応する空のフレームを作る。省略されたセルはテーマ既定の空白になる。                                                         |
| `frame.setCell(x, y, grapheme, style)` | 指定位置に一つの書記素を置く。全角文字は隣の列も占有し、上書き時は重なった古い書記素全体を消去する。                                         |
| `frame.text(rect, x, y, text, style)`  | 矩形内の相対座標に 1 行の文字を置く。矩形に収まる書記素単位でクリップする。                                                                  |
| `frame.fill(rect, style)`              | 矩形を指定スタイルの空白で塗る。                                                                                                             |
| `frame.terminal(rect)`                 | 同じ PTY セッションの表示矩形を指定する。省略時はシェル領域を非表示にできる。                                                                |
| `pane.publish(frame)`                  | 完成フレームをクライアントの送信待ちスロットに引き渡す。送信前のフレームは新しい完成フレームで置き換えられる。結果はローカルでの受理を示す。 |
| `pane.events()`                        | サイズ、フォーカス、キー、入力確定文字列、ポインター、終了を受け取る。UI のポインターイベントには表示済みフレームの ID とセル座標が入る。    |
| `pane.close()`                         | 接続を閉じる。端末は内側の PTY と専用の表示を片付け、元のシェルに戻す。                                                                      |

`publish` はフレームを凍結するか所有権を引き取り、クライアント内で受理した
時点で返る。SDK はペインごとに送信手続き中の 1 件と、次に送れる最新の完成
フレーム 1 件を保持する。`runPane` は通知に合わせて `view` を呼び、`publish`
する補助 API。
アプリケーション状態の更新と、画面を組み立てるタイミングはコマンドが選べる。

```ts
// API の使用例を TypeScript 風に記述。jobs はコマンドが更新する状態。
const shellOption = process.argv.find((argument) =>
  argument.startsWith("--shell="),
);
const executable = shellOption?.slice("--shell=".length) ?? "/bin/zsh";
const pane = await connectPane({ shell: { executable, args: [] } });

try {
  await runPane(pane, {
    view(frame) {
      if (frame.rect.columns < 72) {
        frame.terminal(frame.rect);
        return;
      }
      const [shell, sidebar] = split(frame.rect, "columns", [-1, 28]);
      frame.terminal(shell);
      frame.text(sidebar, 0, 0, "ビルド状況", { bold: true });
      frame.text(sidebar, 0, 1, `完了 ${jobs.done} / ${jobs.total}`);
    },
  });
} finally {
  await pane.close();
}
```

## 受信するフレーム

`Pixels` はパネル専用の RGBA 画像で、寸法と形式は[転送レコード](#描画データの流量制御)を参照。
以下はセル用の `Frame` の検証規則。

セル画面は `viewportGeneration`、接続内で単調増加する `frameId`、任意の
`terminalRect`、各行の描画区間を持つ。`terminalRect` と UI のセルを
まとめて検証し、一つの候補として扱う。UI の描画区間は行と開始列の順で並び、
相互にもシェル矩形にも重ならない。

- 描画区間は行、開始列、占有列数、sRGB の前景色と背景色、属性、UTF-8 の
  テキストを持つ。長さゼロのテキストは空白での塗りつぶしを表す。
  区間のないセルにはペインの既定背景色を使う。
- 各区間を VT と同じ書記素・表示幅の規則で解釈し、描画セルに変換する。
  指定列数と表示幅が一致する必要がある。制御文字や範囲外の座標を含むフレームは
  拒否する。シェルの制御列は従来どおり PTY 側で扱う。
- 現行のグリッド上限に合わせて最大 255 列 × 128 行とし、初期の転送上限は
  1 フレームの本文あたり 1 MiB、1 書記素あたり 64 バイト。区間数はセル数を
  上限とする。実際の寸法と上限は接続時に通知する。

転送上は省略された空白を含む完全な画面として扱う。途中のフレームを飛ばしても、
次のフレームだけで画面が決まる。差分の基準は
端末が最後に採用した画面。将来、転送または検証が計測上のボトルネックになった
場合に、基準フレームを明示した行差分の転送を検討する。
[現行のグリッド境界](../src/desktop/geometry.rinzu#L3-L19) ·
[受信側の文字とセル幅の検証](../src/cell-ui/protocol.rinzu#L115-L190)

## 描画データの流量制御

パイプ上の各レコードは、4 バイトの `RZUI`、バージョン `u16`、種別 `u16`、
本文長 `u32` の順。整数はリトルエンディアンで、読み取り直後に上限を検査する。
以下の列は記載順に詰めて送る。

| 種別               | 方向            | 本文                                                                                                                                                    |
| ------------------ | --------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `1 Open`           | コマンド → 端末 | 実行ファイル名のバイト長 `u16`、引数数 `u16`、UTF-8 の絶対パス、各引数のバイト長 `u16` と UTF-8。パス長と引数数がともにゼロなら端末のシェル設定を使う。 |
| `2 Viewport`       | 端末 → コマンド | 世代・列数・行数・最大本文長をそれぞれ `u32`。                                                                                                          |
| `3 Offer`          | コマンド → 端末 | 世代・フレーム ID・予定の本文長をそれぞれ `u32`。                                                                                                       |
| `4 Grant`          | 端末 → コマンド | フレーム ID `u32`。                                                                                                                                     |
| `5 Frame`          | コマンド → 端末 | 世代・フレーム ID をそれぞれ `u32`。シェル矩形の列・行・幅・高さと区間数をそれぞれ `u16`。続けて下記の区間を送る。                                      |
| `6 Result`         | 端末 → コマンド | フレーム ID と状態をそれぞれ `u32`。`0` は受理、`1` は拒否。                                                                                            |
| `7 Input`          | 端末 → コマンド | フレーム ID・イベント種別・キーコード・修飾キー・列・行をそれぞれ `u32`。残りは UTF-8 の入力文字。                                                      |
| `8 Closed`         | 端末 → コマンド | 空。                                                                                                                                                    |
| `9 OpenPanel`      | コマンド → 端末 | 辺（1 右、2 下）と希望セル数（1〜255）をそれぞれ `u16`。追加の引数は禁止。                                                                              |
| `10 Pixels`        | コマンド → 端末 | 世代、ID、幅、高さをそれぞれ `u32`。続けて `4 × 幅 × 高さ` バイト。各辺は 1〜8192、ヘッダーを除いた本文は合計 1 MiB 以下。                              |
| `11 PanelViewport` | 端末 → コマンド | `Viewport` と同じ 4 項目にフラグ `u32` を追加。bit 0 は Pixels 対応、bit 1 は非表示。                                                                   |

区間は行・開始列・列数を `u16`、前景色・背景色を `u32` の `0xRRGGBB`、
属性を `u8`、UTF-8 のバイト長を `u16` として、本文を続ける。属性の下位 4
ビットは太字・薄字・斜体・下線。矩形をすべてゼロにすると UI が全領域を使う。
シェルを表示する矩形には、既存の PTY ビューが配置できる最小の幅 48 pt、高さ
64 pt が必要。必要な列数と行数はフォントのセル寸法に応じて変わる。

クライアントは `Offer` を送った時点で本文を固定し、`Result` までに送信手続き
中のフレームを 1 件に保つ。フレーム ID は 1 以上で、接続中は増加させる。
端末はペインごとに約 16.67 ms 間隔の発行予定を進め、`Grant` の遅れが後続の予定に
積み重ならないようにする。1 周期以上間隔が空いた場合は、その時点を新しい基準に
する。本文の転送には 1.5 秒の期限を設ける。旧世代の `Offer` には拒否の `Result` を
返す。すでに許可した
旧世代の本文は受信してから破棄する。本文の途中で EOF や期限切れになれば
接続を閉じる。内容の検証に失敗した場合は、それまでの画面を保持する。

接続とパイプの読み取りは、読み取り可能通知を使う。すぐ読める本文は 1 回の処理で最大 8 回、合計 128 KiB までまとめて読む。
短い期限を添えて待つことで、送信が止まった間もリサイズと接続元の状態を確認する。
本文の UTF-8 と
矩形の検証、行レコードへの変換は Rinzu の Worker Domain で行う。Worker との
バイト転送はコピーを伴うため、まとめたバッファの入出力に限定し、ハンドオフも
計測する。Main では完了した所有データを受け取り、通知をまとめて描画を要求する。
描画コールバックは準備済みデータを参照する。受信、検証、UI コマンドの計算は
各自の完了に合わせて進む。

可視のセル UI では、直前のフレームの GPU 描画が完了するまで次の検証済みフレーム
1 件を保留する。適用してから `Result` を返す。待機は最大 50 ms とし、非表示時は
保留を解く。保留中に寸法や接続状態が変わった場合は、適用前に再確認する。
ウィンドウ遷移などで、GPU が描画を完了した drawable が表示されない場合がある。
次の提出が途絶え、最後に受理した ID の実表示を確認できないときは、
50 ms、100 ms、200 ms の間隔で最大 3 回再描画する。
実表示を確認すると終了する。次のフレームを受理したら、その ID で待機を始める。

端末からの通知は非ブロッキングパイプへ書き込む。クライアントが読み出さず
パイプが満杯になった場合は接続を閉じる。UI 領域の `Input` はキー押下 `6`、
キー解放 `7`、マウス押下 `8`、マウス解放 `9`、パネルでは移動 `10` を扱う。
端末は入力の送信直前にも前景プロセスグループを確認する。移動の先頭はパイプの読み取り待ちを
経由しない。8 ms 以内の後続イベントは最新位置を保持し、キーやボタンより先に送る。

セル UI の drawable に ID を付け、Metal が通知した直近 64 件の実表示時刻と
AppKit のイベント発生時刻を同じ起動後秒数で比較する。履歴は時刻と ID だけを保持する。
未表示・通知未着の描画は候補に入らない。照合できる同一世代の履歴がなければ押下と移動は送らない。
押下後に解放を照合できない場合や、リサイズ・折りたたみで世代が変わる場合は、押下時の ID を
付けた取消（11）を一度送る。取消後に届いた解放は破棄する。切断時もクライアントは操作を終了する。
押したままセル領域の外で離したときも取消を送る。四辺の余白では端の項目を確定しない。
[ポインターの照合](../src/desktop/cell-panel.rinzu) · [入力の送信](../src/desktop/cell-session.rinzu)

`./examples/ui-support --shell=/bin/zsh` の場合、元のシェルは UI コマンドの終了を待つ。
端末は表示用の `/bin/zsh` を別の PTY で起動する。シェル領域のキー、貼り付け、
マウスはその PTY へ、UI 領域の対応操作は `Input` へ送る。シェルビューと
セル UI ビューの位置で入力を振り分ける。UI が終わると内側の PTY を回収して
元のプロンプトに戻す。
コマンド自身に PTY の出力購読や入力送信を公開する場合は、対象をその内側の
セッションに限定する。バイトの流れと流量制御は描画レコードから独立させる。
[セル UI の入力と表示履歴の照合](../src/desktop/cell-panel.rinzu)

## 描画経路

```mermaid
flowchart LR
    Command["描画クライアント"] -->|"Frame"| Decode["セル区間と矩形を検証"]
    Command -->|"Pixels"| Image["寸法とバイト長を検証"]
    Image --> Texture["RGBA テクスチャを一括更新"]
    Texture --> CellView
    Decode --> Pending["検証済みのセルと矩形"]
    Pending --> Prepare["変更行の描画準備"]
    Prepare --> CellView["セル UI の Metal ビュー"]
    Shell["シェルと PTY"] --> VT["VT の表示フレーム"]
    VT --> ShellView["シェルの Metal ビュー"]
    CellView --> Pane["ペイン内で合成"]
    ShellView --> Pane
```

1. **完成画面を受け取る。** 端末側で受信・検証するフレームはペインごとに
   1 件。検証完了時にもビューポートの世代と接続元を再確認してから採用する。
   描画は手元にある有効な画面で進む。
2. **同じ行の描画データを使い回す。** セルの文字・幅・色・属性が一致する行は
   前回と同じ行番号と更新番号を保つ。既存の `Renderer` は変更行の描画命令と
   更新領域を用意し、グリフアトラスと `RetainedFrame` を使う。
   全行が同じなら保持テクスチャを更新せず、新しい提出 ID で表示を要求する。
   RGBA の位置判定用に作る空行は再利用の対象から外す。画像とセルを切り替えるときは
   前の描画計画を破棄するので、区間が 0 件でもセル画面の背景に戻る。
3. **セル UI の更新要求で描画を始める。** Grant が既に 60 Hz に制限されるので、セル UI は
   更新時に `frameClock` を起こす。シェルは `displayClock` を維持する。両者はそれぞれ
   `PackedCanvas` を持ち、共有の描画スケジューラを使う。ペイン内では
   シェルのビューがセル UI の上に重なる。シェルの表示寸法は既存の
   `Session.resizeViewport` を通して PTY に伝わる。シェルが同期出力を使う間も、
   セル UI 側は更新できる。
4. **セルと画像で描画の回数を変える。** セルでは変更行に対応する帯を保持テクスチャに描く。
   全面更新の RGBA では元の画像を再描画にも使えるので、中間テクスチャへの描画とその完了待ちを省き、
   ビューへ直接描く。描画リソースは GPU の完了まで保持する。

ウィンドウのリサイズは先に端末が処理する。前回の UI を新しい範囲にクリップし、
シェル矩形も新しい範囲に収める。シェル矩形が範囲外になった場合は、シェルを
全幅・全高に配置して操作を継続できるようにする。コマンドから新しい世代の
完成フレームが届いたら、そのレイアウトへ切り替える。

GPU への発行は既存の表示クロックとビューの可視性に従う。保持テクスチャの更新と
画面表示の GPU 処理は既存経路の順序で完了させる。負荷試験では、Main での
変更行の準備を分割する必要性や、両パスを一つの Metal コマンドバッファにまとめる
効果も計測する。
[保持テクスチャと直接描画の選択](../src/desktop/packed-canvas.rinzu#L298-L348) ·
[行の再利用と変更領域](../src/desktop/renderer.rinzu#L1446-L1565) ·
[既存の PTY リサイズ](../src/terminal-session/session.rinzu#L266-L291)

## 確認項目と性能目標

### 実ディスプレイで60フレームを計測する

Rinzu Terminal 内で次のコマンドを実行すると、ウォームアップ後に番号が異なる
60 枚のセルフレームを毎秒 60 枚を目標に送る。終了後、送信と受理の件数と fps が
元のシェルに出る。

```sh
./examples/ui-support --shell=/bin/zsh --frames 60
```

実際の表示も計測するには、画面をロック解除した状態でリポジトリのルートから
受け入れテストを実行する。テストは専用のウィンドウを開き、同じコマンドを起動する。

```sh
rinzu test tests/acceptance/cell-ui-fps.test.rinzu --timeout-ms 600000
```

`CELL-FPS` はクライアントが観測した送信・受理、`CELL-DISPLAY` はセル UI の
Metal サーフェスが実ディスプレイに表示された回数と実測 fps を示す。表示 fps は
ウォームアップを除いた最初と最後の `MTLDrawable.presentedTime` の差から求める。
表示間隔の最大値とディスプレイの最大リフレッシュレートも出力する。
[Metal の表示完了コールバック](<https://developer.apple.com/documentation/metal/mtldrawable/addpresentedhandler(_:)>) ·
[実際の表示時刻](https://developer.apple.com/documentation/metal/mtldrawable/presentedtime)

### 送信から表示までの区間計測

詳細計測では、クライアントと端末で Darwin の同じアップタイム時計を使い、
フレーム ID ごとに送信・許可・受信・検証・適用・描画の時刻を取る。Metal の
サーフェス描画区間と drawable の取得時刻を照合し、実表示の時刻を結びつける。
再描画で同じフレーム ID が表示された場合は、最初の表示をその ID の表示として数える。

```sh
RINZU_TERMINAL_CELL_TRACE=1 RINZU_TERMINAL_CELL_REPEAT=1 \
  rinzu test tests/acceptance/cell-ui-fps.test.rinzu --timeout-ms 600000 \
  | python3 tests/acceptance/analyze_cell_fps.py -
```

初回のフレームが表示されてから連続計測の準備を進める。新しい計測値と判定条件は
[実装計画の検証記録](rzui-plan.md#検証記録)を参照。
`RINZU_TERMINAL_CELL_PANEL=right` または `bottom` を付けると併設表示も測定できる。
`RINZU_TERMINAL_CELL_FIELD=fixed` の併用で 180 × 180 の画像を直接送る。
作業用コピーに dylib がある場合、`RINZU_TERMINAL_CELL_FIELD=abi` で同じ画像の
`rzui_submit_pixels` 呼び出し開始、復帰、受理、実表示を測れる。

以下は初回表示の計測追加前に記録した値。60 Hz、1900 × 1120 描画画素のウィンドウで、zsh とダッシュボードを表示し、
ウォームアップ後に各 60 フレームを 3 回送信した。表の単位は ms。

| 区間                                  | 改善前 中央値 / P95 | 改善後 中央値 / P95 |
| ------------------------------------- | ------------------: | ------------------: |
| `Offer` 送信 → 端末受信               |         4.59 / 6.30 |         0.16 / 0.22 |
| 端末受信 → `Grant` 発行               |         5.46 / 8.97 |        7.68 / 12.17 |
| `Grant` 発行 → コマンド受信           |         0.07 / 0.10 |         0.07 / 0.10 |
| フレーム送信 → 本文受信               |         4.64 / 6.18 |         0.15 / 2.09 |
| 本文受信 → 検証結果の取得             |         2.13 / 4.65 |         2.14 / 4.13 |
| 検証完了 → フレーム適用               |         0.62 / 0.76 |        6.25 / 10.99 |
| フレーム適用 → 描画開始               |        6.50 / 14.71 |       10.66 / 14.46 |
| CPU の描画準備                        |         1.87 / 5.77 |         1.97 / 4.05 |
| 保持テクスチャのエンコードと GPU 完了 |         1.19 / 1.71 |         1.21 / 1.65 |
| drawable の取得                       |         0.04 / 0.06 |         0.04 / 0.06 |
| サーフェスのエンコードと GPU 完了     |         0.71 / 1.15 |         0.71 / 1.01 |
| サーフェスの GPU 完了 → 実表示        |       28.50 / 29.90 |       28.49 / 29.33 |
| フレーム送信 → 実表示                 |       46.20 / 54.67 |       51.89 / 56.02 |

従来の 3 ms 間隔の読み取りチェックでは、アプリのスケジュール待ちも加わり、
一件ずつのやり取りの両端で受信待ちが積み重なった。許可間隔の中央値は
17.82 ms から 16.67 ms に短縮した。改善後の `Offer` 受信から許可までには、
早く届いた要求を発行予定時刻まで保持した時間が含まれる。

改善前に表示されなかったフレームは、次のフレームに置き換わるまでに描画が開始
していなかった。改善後は手元の前フレームを GPU で描画するまで次の適用を保留
し、3 回とも 60 / 60 枚を表示した。実表示は 59.00、59.00、60.00 fps。
最初の 2 回は初回の表示間隔が 33.33 ms で、その後の間隔は約 16.67 ms だった。
詳細トレースを無効にした同条件の 3 回でも、各回 60 枚を表示し、59.00、60.00、
60.00 fps を記録した。このうち 1 回に、初回の 33.33 ms の表示間隔があった。

### 初版の評価条件

以下はセル表示の初期目標。現在のパネル、RGBA、Script の測定条件と判定には
[実装計画の計測基準](rzui-plan.md#計測と判断基準)を使用する。

60 Hz の実画面で、可視の選択ペイン、120 列 × 40 行、キャッシュが温まった
状態を最初の評価条件とする。毎周期完成済みの更新がある状態で、16.67 ms の
周期に向けて調整する。目安は描画準備・エンコードと GPU 完了を合わせた
ホスト側の P95 が 12 ms 以下。物理表示時刻を取得できる場合は、30 秒間の
表示数と周期を別に集計する。

| ケース                                                       | 確認すること                                                                                                                                                             |
| ------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| シェルからの直接起動                                         | `Open` に対して初回の `Viewport` を取得する。バックグラウンドジョブは描画セッションを開けない。                                                                          |
| UI の 1 行を連続更新                                         | 変更行だけを準備する。実際の表示間隔、GPU 完了、送信バイト数を測る。                                                                                                     |
| UI コマンドが 2 秒間計算する、または完了済み画面を過剰に送る | 同時にシェル出力とキー入力を流し、通常ペインに対する入力から表示までの遅延を比較する。保留枠数と、最後に受理されたフレームから実際に表示されたフレームまでの遅れを測る。 |
| 全行の変更、新規グリフ、最大グリッド                         | デコード、Worker 転送、整形、エンコード、GPU の P50/P95/P99 を分けて測る。準備を複数の実行区間に分けた場合も入力が進む。                                                 |
| `vim` を開いた状態で矩形とウィンドウをリサイズ               | 行・列数、マウス座標、全角文字、表示済みフレームとクリック判定が一致する。旧世代の候補が新しい配置に混ざらない。                                                         |
| 不正な矩形、途中で切れた転送、UI の終了                      | 不正なフレームの受信中は前回の表示を使う。接続の終了後は元のシェルへ戻れる。                                                                                             |

性能値は初版の評価目標。測定では、コマンド側の画面生成時間、端末の受信から
表示までの時間、実際の描画周期を分ける。端末側で区間を測る起点は、本文の
受信完了、検証完了、描画準備完了、コマンド発行、GPU 完了、取得可能な場合は
実際の表示時刻。コマンドが完成フレームを送る頻度と、共有 CPU・GPU の負荷は
描画周期と合わせて記録する。
[既存の GPU 完了と描画計測](../src/desktop/packed-canvas.rinzu#L395-L429) ·
[既存のフレーム間隔の測定コード](../tests/acceptance/frame-admission.rinzu#L119-L148)
