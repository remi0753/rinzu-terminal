# フェーズ1の PTY SDK と検証結果

2026-11-15、macOS 26.6.2 arm64、Xcode 27.2、公開版 Rinzu v0.4.0 で検証。`rinzu_terminal.pty` を独立した macOS ネイティブ SDK とし、headless の実行パッケージから `path` で依存する。 [PTY SDK](../packages/pty/rinzu.toml) · [headless パッケージ](../probes/pty/rinzu.toml) · [フェーズ0](phase0.md)

## 起動とバイト列

- `LaunchSpec` は絶対パスの実行ファイルと cwd、引数、完全な環境、login フラグ、初期行・列を受け取る。実行ファイルの basename から `argv[0]` を作り、login 時は `-` を付ける。引数／環境は各 128 件、初期サイズは各 1〜65,535、起動時の文字列を NUL 区切りで最大 64 KiB に制限する。
- `Session.create` が設定をコピーし、`start` が reactor を一度だけ予約する。親で PTY と CLOEXEC のエラー用 pipe を用意する。fork 後の子は `setsid`、制御端末・foreground group・標準 FD の設定、cwd、シグナルの初期化を済ませて `execve` する。セットアップ／exec の失敗は stage と errno で返す。成功時は pipe が閉じ、`Started(pid)` から同じ子にコマンドを送れる。 [起動処理](../packages/pty/native/pty_spawn.c)
- byte stream はフェーズ0と同じ owned `ByteArray` と completion v2 を使う。1 セッションにつき read と write に各 4 スロット、各 64 KiB を予約する。reactor は nonblocking の master、起動報告 pipe、Owner の wake pipe を `poll` で監視する。read が満杯の間は通常の読み取りを止め、write は受理済みのデータがあるときに readiness を待つ。 [C ABI](../packages/pty/native/pty.h) · [reactor](../packages/pty/native/pty.c)

| 操作 | 契約 |
| --- | --- |
| `nextEvent` | Owner の reader は一つ。出力の C span を Rinzu がコピーする。受け取った `ReadChunk` の session ID と sequence の組を `acknowledge` してから次を読み取る。重複・古い ACK の返値は `false`。 |
| `submit` | キー、paste、VT reply を同じ FIFO に入れる。受理時に sequence を返し、対象バイトをコピーする。満杯時は `Full`。 |
| `WriteSettled` | 受理順で requested／written／errno を返す。短い write は同じ要求を続け、`EINTR` と `EAGAIN` は再試行する。未消費の receipt も credit に数える。write 完了はカーネルへの引き渡しを示す。 |
| `resize` と `signalForeground` | resize は `TIOCSWINSZ` を使い、OS が foreground group に SIGWINCH を送る。明示 signal は同じ session の foreground group を確認して配送する。制御キー自体は通常の write FIFO に送る。 |
| `snapshot` | controlling shell の PID・cwd、検証できた foreground group、termios の ECHO を返す。cwd は所有するバイト列で、取得できないときは errno を返す。 |

[型付き API](../packages/pty/src/pty.rinzu)

## 終了と資源所有

- reactor が子の唯一の reaper。通常終了時は `waitid(WNOWAIT)` で終了を観測し、master の最後の readable data と EOF を処理してから `waitpid` する。Owner は `Output` を ACK し、`ReadEof`、`Exited`、`End` の順に受け取る。外部 reap の `ECHILD` は `ChildLost` として報告し、その子の PID／group の signal 対象を失効させる。
- `requestClose` は新規 write の受理を止め、最初の要求が猶予を固定する。未完了 write をそれまでの送信バイト数とともに settle する。reactor は controlling shell と確認済みの foreground job に HUP／CONT を送り、期限に残った対象へ KILL を送る。group leader が終了している場合は同じ session に属するメンバーを照合する。起動中の取消も同じ close 経路で処理する。
- close 中に read credit が尽きた場合は排出を続けて単一の連続した prefix を保ち、欠落を `outputTruncated` に記録する。KILL 後に EOF が届かない場合の最終 drain は 150 ms。明示 close の途中経過を受け取りたい場合は `requestClose` 後にイベントを読み進める。
- `close` はアクティブな reader の settle 後に呼び出し、残りのイベントを放棄できる。物理 completion を待って reactor を join し、FD・handle を解放する。解放後の再呼び出しは同じ report を返す。phase 2 では `ReadChunk` を parser に渡した後に ACK し、そこから返る応答を `submit` に入れる。 [reactor と回収](../packages/pty/native/pty.c) · [typed session](../packages/pty/src/pty.rinzu)

## Headless の受け入れ

| 検証 | 結果 |
| --- | --- |
| 対話 zsh | login shell 一回で複数コマンド。 `tty` が slave を返し、行列は `24 80` から `38 124` へ変化。cwd／export 済み環境変数が次のコマンドに引き継がれ、snapshot の PID・cwd・ECHO と一致。SIGWINCH を zsh の trap で観測。 |
| ジョブ制御 | Ctrl-Z で停止し、`bg`／`fg` で同じ group を再開。Ctrl-C と明示 foreground signal で 130、Ctrl-\ で 131、Ctrl-D で自然 EOF と exit 0。 |
| 起動失敗と最後の出力 | 存在しない実行ファイルは Exec、存在しない cwd は ChildCwd と errno 2。別ケースで最後のバイトを受信してから EOF・exit 23 を受け取った。 |
| 読み取り待機中の close | 出力を待つ reader が登録された状態で close を要求し、自然 EOF と HUP による子の終了を確認。 |
| 100 MiB 出力中の close | HUP を無視する producer を出力中に close。読取 credit を保留した状態でも KILL で回収し、切り詰めを報告。 |
| fake と資源 | 同じ C reactor に短い write、`EINTR`／`EAGAIN`、部分 write の取消、read/write backpressure、重複／旧 session の ACK、FD 再利用、起動直後の取消、signal 失敗、`ECHILD` を再現。実子では終了後に `waitpid` が `ECHILD`、master と wake FD が `EBADF`。各試験の終了時に SDK の session・FD・child・reactor・wait は 0。 |

同じ受け入れシナリオの JIT／AOT が終了コード 0 で、結果行が一致した。native fixture は ASan／UBSan でも通過し、フェーズ0の headless `verify-aot` と fixture index の再生成チェックも通った。

[zsh シナリオ](../probes/pty/src/main.rinzu) · [native fixtures](../packages/pty/tests/pty_test.c)

公開版を PATH に置いて、プロジェクトのルートで実行する。C fixture、型チェック、実シェルの JIT 実行と AOT バイナリの直接実行を行い、両方の受け入れ結果を照合する。リアル PTY の出力分割と readiness は実行タイミングで変わり、v0.4.0 の `verify-aot` では Future の admission tree の相違が出た。一時 HOME、ソースコピー、キャッシュと成果物は試験終了時に削除する。

```sh
sh tools/phase1.sh
```
