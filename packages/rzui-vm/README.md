# RZUI 2 の言語仕様

[Hello](../../examples/rzui-vm/hello.rzui) はセル、[Orbit](../../examples/rzui-vm/orbit.rzui) は RGBA の完全なプログラム。格子を使う [群れ](../../examples/rzui-vm/flock.rzui) と [流体](../../examples/rzui-vm/fluid.rzui) は [再生試験](../../docs/rzui-plan.md#vm3-の検証) で比較する。
移行中は試作版で読む。VM4-04 で旧実装をすべて削除した後は、開発、配布、試験のすべてでこの VM を使う。ファイルと標準入力の規則は同じ。
[試験入力](../../tests/acceptance/rzui_language.py) は正常例、拒否例、診断を出す位置を含む。

## 版と字句

先頭の宣言は `rzui 2;`。UTF-8、BOM なし。行・列は 1 起点、列は Unicode スカラー数で、タブも 1。
LF と CRLF をそれぞれ改行 1 個と数える。空白、タブ、改行、`//` から行末まではトークン間で無視する。
先頭行の旧マーカー `// rzui: 1`、版省略（旧 `class State`、`fn draw` を含む）は RZV01。
空入力も同じ。旧マーカーの他の版、`rzui 3;` など未知の版は RZV02。互換実行への自動移行はない。

識別子は `[A-Za-z_][A-Za-z0-9_]*` で大文字と小文字を区別する。
予約語は `rzui state fn on let if else repeat as grid Grid true false`、型名、ポインター定数と組み込み関数名。
`import native file socket process thread async await while for class return` は未対応の予約語。
フック名は `on` の直後だけ特別扱いする。文の末尾のセミコロンは必須。

## 文法

```ebnf
program = "rzui" "2" ";" { state } { function } { hook }
state = "state" name "=" ( literal | "grid" "(" integer "," integer ")" ) ";"
function = "fn" name "(" name ":" type ")" "->" type "=" expr ";"
hook = "on" name "(" [ name { "," name } ] ")" block
block = "{" { statement } "}"
statement = "let" name "=" expr ";" | name "=" expr ";" | call ";"
          | "if" expr block [ "else" block ] | "repeat" integer [ "as" name ] block
call = name "(" [ expr { "," expr } ] ")"
primary = literal | name | call | "(" expr ")"
expr = primary | expr "[" expr "]" | ( "!" | "-" ) expr | expr binary expr
binary = "*" | "/" | "+" | "-" | "<" | "==" | "&&" | "||"
type = "Int" | "Float" | "Bool" | "String" | "Color" | "Point"
literal = integer | decimal | "true" | "false" | string | color
```

- 整数は十進数字 1 個以上。Int は符号付き 32 ビット、正のリテラルは 2147483647 まで。小数は整数部・小数点・小数部が必須で計 15 桁まで。十進整数を 10 の小数桁乗で割った Float（有限の倍精度、絶対値 1e100 以下）とする。負号は単項演算。文字列は二重引用符で囲み、生の制御文字は禁止。エスケープは `\n`、`\t`、`\"`、`\\`。Color は `#` と 16 進 6 桁の RGB。Point は Float 2 個、添字 0 が x、1 が y。
- 優先順位は強い順に添字、単項、`* /`、`+ -`、`<`、`==`、`&&`、`||`。二項は左結合、左から評価。算術・比較は同じ数値型、整数除算は 0 方向に切り捨てる。等値は同じ型、論理は Bool で短絡評価。暗黙変換なし。添字は Int。桁あふれ、非有限値、ゼロ除算、範囲外添字は停止する。
- state の型はリテラルか格子宣言から決める。各シーンに別々に確保し、代入先は state のみ。let は宣言以後の同一ブロック内で有効。引数と let は不変、可視名の再宣言は禁止。関数は 1 引数の純粋な式で、引数、定数、純粋な組み込み、先に定義した関数のみを参照する。再帰と前方参照は禁止。if は Bool、repeat は 0〜1024 の十進リテラル。ブロック内でも上限を共有する。
- 例として `state n = 0;` と `on draw() { repeat 2 { n = n + 1; } }` が使える。`repeat n {}`、`let n = 0;` に続く `n = 1;` は拒否する。

## フックと組み込み

引数名は任意。各フックは最大 1 回宣言し、draw は必須。すべて戻り値なし。
[既存のフック順](../../docs/rzui-script.md#フックと状態) に従い、初回と再表示時の dt は 0 秒。
フックの失敗時は当該画面を提出せず、そのシーンを終了する。

| フック                            | 順序と引数                                                                                                                |
| --------------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| setup()                           | 初期値を設定して 1 回                                                                                                     |
| data()                            | setup の後とデータ更新時。value で検証済みの値を取得                                                                      |
| resize(columns, rows, generation) | 3 個とも Int、初回の可視寸法と世代変更時                                                                                  |
| pointer(kind, x, y, inside, id)   | Int、Float、Float、Bool、String。down=8、up=9、move=10、cancel=11。画像内の座標は画素、セル時はセル座標。対象なしは空文字 |
| key(code, modifiers, chars)       | Int、Int、String。終了用 Esc は管理側が処理                                                                               |
| update(dt)                        | Float。描画直前。停止時も再描画なら 0                                                                                     |
| draw()                            | 最新状態を描画                                                                                                            |
| dispose()                         | 通常終了時に 1 回                                                                                                         |

| 呼出し                              | 場所と結果                                                    |
| ----------------------------------- | ------------------------------------------------------------- |
| number(String, Float, Float, Float) | setup。名前、初期値、最小、最大。重複不可                     |
| image(Int, Int)                     | setup。幅、高さ。最大 8192、積は 262140 まで。1 回だけ        |
| fps(Int)                            | フック内。0〜60。0 は変更時のみ（既定）                       |
| value(String)                       | data 専用。宣言した値を Float で返す                          |
| text(Int, Int, String, Color)       | draw。セル x、y、文字列、前景色。右端の不完全な文字は描かない |
| target(String, Int, Int, Int, Int)  | draw。空でない ID、セル x、y、幅、高さ。画面内、重複不可      |
| clear(Color)                        | draw。画像を指定色で塗る                                      |
| circle(Point, Float, Color)         | draw。中心、半径、色。画像外は切り取る                        |
| point(Float, Float)                 | 純粋。Point を返す                                            |
| float(Int)                          | 純粋。Float に変換する                                        |
| sin(Float), cos(Float)              | 純粋。ラジアンを受け取り Float を返す。絶対値 1e9 まで        |

文として呼べるのは戻り値なしの組み込みだけ。画像モードの text、セルモードの clear / circle は実行時に拒否する。

### 数値配列と画素

`state a = grid(w,h);` はシーンが開始するときに 0 で初期化する行優先の Int 配列。w と h は整数リテラル。各辺 1〜8192、全宣言の合計 262144 要素。検査時に配列は確保しない。型 Grid は参照であり、宣言された配列と let の別名だけを使える。配列そのものの代入、整数からの変換、関数の引数・戻り値への指定はできない。組み込みによる要素の変更と、同じ寸法の配列の中身の交換ができる。

`repeat 4 as i { put(a,i,i*2); }` の i はそのブロック内だけで使える読み取り専用の Int で、0 から 3 までを取る。回数 0 なら実行しない。添字は 0 から w×h−1 まで。読み書きの範囲外、ゼロ除算、結果の Int 範囲外、不正な寸法の組み合わせは実行を停止する。点描は画像外をクリップする。

以下の表で g、dst、src、a、b、u、v、xs、ys、matrix、bias、pa、pb は Grid、中心 p と傾き q は成分が −8192〜8192 の整数である Point。引数はほかに指定しなければ Int。結果のない操作は文として書く。配列演算は各フックで使える。配列演算以外の純粋な数値処理は関数内でも使える。数式中の除算は 0 方向に切り捨てる。

| 組み込み | 動作 |
| --- | --- |
| integer(x) | Int 範囲内の Float を 0 方向へ切り捨てる |
| min(x,y)、max(x,y)、clamp(x,low,high)、mod(x,y) | 小さい値、大きい値、両端を含む制限、切り捨て除算の剰余。low ≤ high、剰余の y は 0 以外 |
| nextSeed(seed) | 1〜2147483646 の種を 48271 倍し、2147483647 で割った余りを返す。状態に保存するのは呼出側 |
| rgb(n)、pixel(x,y,color) | 0〜16777215 を Color に変換。pixel は draw で指定した Color の 1 点を描く |
| get(g,i)、put(g,i,n) | i 番目の Int の取得、設定。各 1 要素 |
| swap(a,b) | 同じ寸法の配列の内容を参照交換。要素のコピーは 0 |
| ramp(dst,dx,dy,k,d) | 各座標 (x,y) に (k + dx×x + dy×y) / d を格納。出力 N 要素で N 回 |
| distances(dst,xs,ys,n) | 正方行列に先頭 n 点の全組のユークリッド距離の二乗を設定。n は 0 以上で、各入力の長さと行数以下。残りは 0。5N 回 |
| rowCounts(dst,matrix,low,high) | low 以上 high 未満の要素数を各行で数える。出力の長さは行数と同じ。行列の要素数 M + N 回 |
| rowDeltas(dst,matrix,src,low,high,k,b,s) | 上と同じ区間で、行 i、列 j、値 z ごとの (src[j] − src[i]) × k / (b + s×z) の和を出力。正方行列の一辺が両配列の長さ。3M + N 回 |
| splat(dst,p,r,k) | 距離の二乗を z とし、半径 r の内側で現在値と k×(r²−z)/r² の大きい方を格納 |
| impulse(dst,p,q,k,r,h,d,limit) | 格子間隔 h、中心からの差が (a,b) なら z = a²+b²。半径内で (k + q.x×a + q.y×b)×(r²−z)/d を加算し ±limit に制限。d は正、limit は非負 |
| stencil(dst,src,bias,k,d) | 同寸法の格子に (中心×k + 上下左右の合計 + bias の同一位置の値) / d を格納。外周は 0。7N 回 |
| warp(dst,src,u,v,unit,gain) | 同寸法の入力の (x−u/unit, y−v/unit) を四辺に制限し双一次補間。整数化後に gain/256 を掛け再度整数化。u、v は同寸法で両辺が出力を割り切る格子。各区画で同じ変位を使う。unit は 1〜8192、gain は 0〜256。7N 回 |
| combine(dst,a,b,k,l,base,d,n) | 先頭 n 個について (a[i]×k+b[i]×l+base)/d、d は 0 以外。各積と各加算も Int で検査。3n 回 |
| quotient(dst,a,b,k,n) | a[i]/(b[i]+k)。分母は 0 以外。3n 回 |
| peak(dst,a,b,k,n) | k と a[i]、b[i] の絶対値の最大値。3n 回 |
| bound(dst,src,lo,hi,n) | src[i] を閉区間 [lo,hi] に制限して格納。2n 回 |
| reflect(a,b,lo,hi,n) | a[i] が閉区間 [lo,hi] の外なら、a[i] をその範囲に制限し b[i] の符号を反転。異なる 2 配列を使う。4n 回 |
| stamp(g,x,y,u,v,ink) | draw で 7 列の各行 (dx,dy,k,d,l,s,c) から、(x+dx+u×k/d+v×l/s, y+dy+v×k/d−u×l/s) に点を描く。d と s は正。各商と座標は Int 範囲。c は RGB 整数または −1 で Color の ink を使用。1 行 7 読出しと 1 画素 |
| freeze(g,pa) | setup で g の各要素 i に pa[i] を適用し、不透明な RGBA の画像を g に 1 回だけ記録。元の格子の変更・交換は記録済み画像に影響しない。5N 回を予約 |
| roll(g,y) | draw で記録済み画像の y 行目を先頭にし、末尾から先頭に折り返して描く。y は 0 以上で高さ未満。宣言した画像と同寸法。最大 4N 回と N 画素 |
| palette(a,b,pa,pb,base) | draw で同寸法の a、b の全要素について Color の base の RGB 整数値と pa[a[i]]、pb[b[i]] の和を不透明な RGB として描く。5N 回に加えて N 画素 |

combine、quotient、peak、bound、reflect は各配列の先頭 n 個を処理し、残りは変えない。n は 0 以上、各配列の長さ以下。reflect 以外の 4 操作は添字ごとに読み終えてから書き込むため、入力と出力に同じ配列を指定できる。

stamp は 64 行以下の格子 1 個に限り、検査済みの 7 列を再利用できる。get と stamp 以外の格子操作では、swap や reflect の第 2 引数の変更も含めて再利用を停止する。再利用時も 1 行あたり 7 読出しと 1 画素の消費は変わらない。

[検証器](src/verify.rinzu)が合流点の型とスタック位置を検査し、各命令の読み書き先を結び付ける。反復時も命令の予算を毎回消費する。各シーンは連続した i32 の領域を所有する。範囲と演算の検査は [Rinzu](src/grid.rinzu) と [配列演算](src/plane.c) で行う。1 MiB の数値領域に加え、色変換用の作業領域と保存画像はそれぞれ全格子合計で最大 1 MiB。作業用の画素はシーン内で使い回し、確定後の配列は独立したバイト列にする。初期化中の失敗、フックの失敗、正常終了のいずれも領域を解放する。

splat と impulse の半径と間隔は 1〜8192。中心付近の走査範囲を各辺の長さと 2r+1 の小さい方で見積もり、その積の 2 倍を予約する。出力専用の dst は、同じ操作で読むほかの配列と異なること。各要素は 4 バイトとして、1 フックで計 2097152 回（8 MiB）まで。各操作の前に上限を確認し、実際に読まなかった分も予約を戻さない。10 万命令、描画量、RSS、実時間の上限も維持する。

## 診断と移行

`入力名:行:列: コード: メッセージ`。標準入力名は `-`。不正 UTF-8 は先頭の不正な列、EOF は末尾の次。
字句検査後、宣言・文を順に検査する。演算の型違いは演算子、呼出しの引数・場所違いは呼出し名、フック違いはその名前を指す。

| コード | 対処                                                                                                                                                |
| ------ | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| RZV01  | 旧形式や版なし。State を state、setup の初期値をリテラルに、フックを on に、canvas のメソッドを draw 内の組み込みに移す。版を付けるだけでは動かない |
| RZV02  | 未知の版。対応する処理系を明示的に選ぶか、この仕様に移植する                                                                                        |
| RZV03  | 字句、文字コード、リテラルの誤りを直す                                                                                                              |
| RZV04  | 構文・宣言順・欠けた区切りを直す                                                                                                                    |
| RZV05  | 未宣言名や不変名への代入。宣言位置、綴り、state を確認する                                                                                          |
| RZV06  | 重複名・予約名を変更する                                                                                                                            |
| RZV07  | 型、引数、式と文の使い分けを修正する                                                                                                                |
| RZV08  | フックの名前・引数・必須宣言・呼出し場所を確認する                                                                                                  |
| RZV09  | 未対応機能。外部処理は呼出し元に移し、反復は上限を明示する。再帰は禁止                                                                              |
| RZV10  | 入力、命令、描画などの上限を減らす                                                                                                                  |
| RZV11  | 実行中の数値、添字、描画条件を修正する                                                                                                              |
| RZV12  | 内部命令の検証失敗。実行を止め、処理系を確認する                                                                                                    |

## 試作版の実行と上限

macOS でリポジトリのルートから `scripts/build-rzui-vm.sh` を実行すると、`build/vm` に管理側と実行器を作る。通常のビルドと出力先を分け、実行方式はビルド時に固定する。開発時に確認済みの例だけを単発で起動する。公開する `script.run` は false のまま。

```sh
export RZUI_VM="$PWD/build/vm/rzui-vm"
python3 tests/acceptance/test_rzui_vm.py -v
python3 tests/acceptance/test_rzui_vm_limits.py -v
python3 tests/acceptance/test_rzui_vm_manager.py -v
python3 tests/acceptance/rzui-isolation/test_profiles.py -v
export RINZU_RZUI_TEST_ROOT="$PWD"
(cd tests/acceptance/rzui-vm && rinzu test tests --timeout-ms 600000)
(cd tests/acceptance/rzui-state && rinzu test tests --timeout-ms 600000)
```

| 適用範囲     | 上限                                                                                                                              |
| ------------ | --------------------------------------------------------------------------------------------------------------------------------- |
| ソース       | 256 KiB、8192 トークン、識別子 128 バイト、文字列 4096 バイト、式とブロック各 32 段、式 4096、命令 8192                           |
| 状態と呼出し | 状態 128、関数 64、局所変数と引数の合計 128 / 関数、引数 8、呼出し 16 段、評価スタック 128 / 関数、フックごとに 10 万命令         |
| 画像         | 各辺 8192、面積 262140 画素、clear とクリップ後の円の外接矩形の累計 1048576 画素 / 枚                                             |
| セル         | 上書き込みで 8192 区間、描画する文字列の累計 1 MiB、重なり処理の走査 1048576 区間 / 枚                                            |
| 入出力       | 操作対象 256、入力 64 件 / 要求、待機 256 件、本文 1 MiB、子の返信 1114112 バイト                                                 |
| 監視         | 読込、検査・起動はそれぞれ 5 秒、描画要求 2 秒、取消から回収 250 ms。管理側が観測した子の RSS が 256 MiB を超えた場合にも停止する |

`check` は入力を静的に検査し、隔離された子で命令の検証までを行う。実行時の上限超過で作りかけの画面を公開しない。OS の RSS は標本値であり、検査間隔内の瞬間的な最大値を保証するものではない。

## 直接配置版との比較

以下の 2 方式の手順は VM4-03 までの測定用。VM4-04 以降は固定した A の数値・入力列・基準ハッシュを比較に使う。A の実装、起動分岐や試験用の実行入口は残さない。配布を保留した場合も新 VM で修正・検証する。

A は Terminal `be04c10`、B はこの比較試験を含む版。両方で Rinzu `ca4e2ee7` のリリースビルド、同じロック済み SDK を使う。各版を別の作業コピーに展開し、ビルド出力、`RINZU_CACHE_DIR` と一時領域を分ける。[配布準備](../../docs/rzui-plan.md#5a-移行前の配布確認) に従い、各コピーで `rinzu modules sync` まで済ませる。配布先は新規パスを使う。

```sh
# A のルート
mkdir -p build
scripts/bundle-app.sh "$PWD/build/Rinzu Terminal.app"
export RZUI_APP_JIT="$PWD/build/Rinzu Terminal.app"

# B のルート
mkdir -p build
RINZU_RZUI_BUILD_ENGINE=vm scripts/bundle-app.sh "$PWD/build/Rinzu Terminal.app"
export RZUI_APP_VM="$PWD/build/Rinzu Terminal.app"
for app in "$RZUI_APP_JIT" "$RZUI_APP_VM"; do
  rinzu bundle-verify "$app"
  (cd "$app/Contents/Resources/app/assets/cell-ui/rzui-tools" && shasum -a 256 -c ../rzui.sha256)
done
python3 tests/acceptance/test_cell_metrics.py -v
python3 tests/acceptance/test_rzui_pair.py -v
```

各アプリ内の `Contents/Resources/app/assets/cell-ui/rzui.sha256` が実行環境の全ファイルとハッシュの一覧。A は rzui、rinzu-script、rinzu-declarations、B は rzui と rzui-vm を持つ。両版とも互換機能の toolchain.tar.gz は比較用に残す。B の子にこの資材を読む権限はない。

実画面が利用できるときに B のルートで同じ表示試験を実行する。試行中は並行ビルドを止める。次のコマンドは比較に使う実行ファイルを 1 回だけ作る。`RINZU_RZUI_DISPLAY_RUNNER` を省略すると、各セッションで `rinzu test tests/acceptance/cell-ui-fps.test.rinzu --timeout-ms 600000` を使用する。

```sh
scripts/build-rzui-display.sh
export RINZU_RZUI_DISPLAY_RUNNER="$PWD/build/rzui-display"
python3 tests/acceptance/compare_rzui.py --a "$RZUI_APP_JIT" --b "$RZUI_APP_VM" --logs build/paired --trials 3
python3 tests/acceptance/analyze_rzui_startup.py --compare build/paired/*.log
```

`--samples hello orbit --conditions initial shared same reopen checked` が既定。initial は同じペインでの再実行と編集後も測る。shared は専用の一時ディレクトリ内で、アプリの親だけにグループ書込権限を付ける。same はアプリのみ、reopen はアプリと HOME を維持する。reopen の準備セッションは .setup に分離する。checked は空の HOME で先に同一入力を検査する。各条件の両版を続けて実行して順を交替し、各試行に別の番号を付ける。動作確認だけなら `--trials 1` で起動できる。3 試行未満の結果は比較の集計に使えない。記録を転記したらログ、複製、バイナリ、キャッシュを含む作業用コピーを削除する。

集計時に `--csv build/measurements.csv` を追加すると、実表示の早い順に 1 起動 1 行を出力する。各行で exec から実表示までの区間の和が総時間と 1 ns 以内で一致することを確認する。アニメーションで初表示より前に提出された枚数は superseded に記録し、初表示の ID と一致する時刻を使う。

子の処理内訳は上記の比較終了後、同じ環境変数のまま `python3 tests/acceptance/profile_rzui_startup.py` で別に測る。A は一時コピーしたエントリに時計を追加し、Rinzu のコンパイラ計測も有効にする。B は検査・命令生成・検証・初期化に時計を追加した試験専用の実行器を一時ビルドする。どちらも各 3 回、隔離下で同一の初回要求を与え、出力を照合する。補足試験の時間は実表示試験の区間に加算しない。

### 配布資材、プロセス、入力の測定

同じ AOT 表示試験と 2 つの配布物を使う。macOS の画面と試験用 PTY が必要になる。

```sh
python3 tests/acceptance/profile_rzui_resources.py --a "$RZUI_APP_JIT" --b "$RZUI_APP_VM" --measure input
python3 tests/acceptance/profile_rzui_resources.py --a "$RZUI_APP_JIT" --b "$RZUI_APP_VM" --measure inventory reopen playback
```

input は tests/acceptance/rzui-input の Orbit を使い、8 枚で一時停止した後、再生開始の押下に続いて 10 回ずつ PTY 行入力とパネル押下を交互に送る。押下で色を切り替え、変更後の最初の画面にだけ press を付ける。1 組 30 秒、3 組の実表示と行受信を照合する。CPU や RSS の採取は行わない。

inventory は通常ファイルの論理容量とリンク数、Mach-O の依存、直接設置と共有親のキャッシュを調べる。reopen は同じ右パネルを閉じて 3 回起動し、playback は input と同じ 1 組を別途再生する。ps はそれぞれ 10 ms、50 ms 間隔を目安に対象 PID のみを採取する。プロセスごとの CPU は proc_pid_rusage の最後の標本、RSS は観測した最大値。wait4 は回収済みの子孫を含むため、プロセスごとの値に加算しない。

### 方式ごとの隔離と停止の確認

A の開発用 CLI は A で `scripts/build-rzui.sh` を実行して準備する。配布版は前節の両アプリを使う。以下は専用の作業コピーで実行する。

```sh
# A のルート
python3 tests/acceptance/test_rzui_dev.py Development.test_input_interrupt Development.test_script_input \
  Development.test_missing_policy Development.test_unresponsive Development.test_frame_limits \
  Development.test_static_and_targets Development.test_press_sequence -v
python3 tests/acceptance/test_rzui.py Packaged -v

# B のルート。開発版は「試作版の実行と上限」の手順を実施する
jit="$RZUI_APP_JIT/Contents/Resources/app/assets/cell-ui"
vm="$RZUI_APP_VM/Contents/Resources/app/assets/cell-ui"
RZUI_TEST_PROFILE_ROOT="$jit" RZUI_TEST_PROFILE_VARIANT=jit python3 tests/acceptance/rzui-isolation/test_profiles.py -v
RZUI_TEST_PROFILE_ROOT="$vm" RZUI_TEST_PROFILE_VARIANT=vm python3 tests/acceptance/rzui-isolation/test_profiles.py -v
python3 tests/acceptance/test_rzui_pair.py -v
(
  export RZUI_VM_TOOLS="$vm/rzui-tools" RZUI_VM_TOOL="$vm/tool.sh" RZUI_VM="$vm/rzui-tools/rzui-vm"
  python3 tests/acceptance/test_rzui_vm.py -v
  python3 tests/acceptance/test_rzui_vm_limits.py -v
  python3 tests/acceptance/test_rzui_vm_manager.py -v
)
```

プロファイルの試験は、隔離外で対照操作が成功してから拒否を数える。読み取りには配布物の実ファイルも含め、書き込み先は試験用ディレクトリに限定する。プロファイル欠損や異常な子の模擬は一時コピーに限定し、配布物を変更しない。test_vm_only は CLI、VM とそれぞれのランタイムだけを新しい場所に配置して、従来例への移行診断と新しい両例の描画を確認する。

### 表示試験の起動場所を比較する

アプリ内で最初に起動する実行ファイルの影響は、配布物と別に署名した試験アプリで調べる。引数 2 個の build-rzui-display.sh は、元の配布物の実行資材に触れず、同じ CLI、子、実行時資材を持つ新しいアプリを作る。その入口は表示試験なので配布には使わない。

```sh
a="$PWD/build/display-jit/Rinzu Terminal.app"
b="$PWD/build/display-vm/Rinzu Terminal.app"
scripts/build-rzui-display.sh "$a" "$RZUI_APP_JIT"
scripts/build-rzui-display.sh "$b" "$RZUI_APP_VM"
for app in "$a" "$b"; do
  (cd "$app/Contents/Resources/app/assets/cell-ui/rzui-tools" && shasum -a 256 -c ../rzui.sha256)
done
scripts/build-rzui-display.sh
export RINZU_RZUI_DISPLAY_RUNNER="$PWD/build/rzui-display"
python3 tests/acceptance/compare_rzui.py --a "$a" --b "$b" --trials 5 --conditions initial --logs build/separate
python3 tests/acceptance/compare_rzui.py --a "$a" --b "$b" --trials 5 --conditions initial --logs build/inside --embedded
python3 tests/acceptance/profile_rzui_resources.py --a "$a" --b "$b" --measure input --embedded
python3 tests/acceptance/profile_rzui_resources.py --a "$a" --b "$b" --measure reopen playback --embedded
for mode in separate inside; do
  python3 tests/acceptance/analyze_rzui_startup.py --compare --trials 5 --conditions initial \
    --csv "build/$mode.csv" "build/$mode/"*.log
done
```

1 組目はアプリ外の単体の AOT 計測器から新しいアプリ内の CLI を起動する。2 組目は --embedded により新しいアプリ自身を起動する。外部計測器に別の .app の実行ファイルを指定すると、そのアプリの資材が優先されるので使用しない。両方とも同じアプリの複製を試行ごとに用意し、最初の CLI は対象例の run とする。process は親からのプロセス生成直前、session はワークスペース開始。process → shown にはシェルの準備や試験用ランチャーも含まれる。主指標は両方とも exec → shown。異なる計測器の結果は混ぜず、計測器変更前のログは従来分だけで集計する。

入力と CPU・RSS の試験も `--embedded` で各版の表示試験用アプリを起動できる。署名と試験用の印を確認し、環境変数で指定した外部計測器は使用しない。配布容量を調べる inventory には元の配布アプリを指定する。

再試行の観測は --embedded で環境変数 `RINZU_TERMINAL_CELL_DETAIL=1` を設定し、別ディレクトリに出力する。集計も別に行う。CSV の detail は詳細記録の有無、frame1Surfaces は提出 ID 1 の surface-done の件数、frame1FirstRetryMs は最初の再試行要求とその直前の surface-done の時刻差。OS の GPU 完了通知と同時刻とは限らない。初表示 ID が 2 以上でもこれらの列は ID 1 に関する記録。表示時刻は実際に表示された ID のものを使う。

詳細記録の `CELL-HOST` は ID ごとの端末内の時刻、`CELL-DRAWABLE` は Metal の取得順（0 始まり）、取得開始、取得完了、実表示の時刻を ns で示す。CSV の firstShownIndex は最初に実表示された drawable の取得順。これより前に取得した分のうち、表示通知の時刻が 0 だった件数を priorDropped、観測時点で通知がまだない件数を priorPending とする。未通知の最終状態は推定しない。acquireToShownMs は最初に表示された drawable 自身の取得完了から実表示までの ms。
