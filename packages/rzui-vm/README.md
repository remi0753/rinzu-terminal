# RZUI 2 の言語仕様

[Hello](../../examples/rzui-vm/hello.rzui) はセル、[Orbit](../../examples/rzui-vm/orbit.rzui) は RGBA の完全なプログラム。格子を使う [群れ](../../examples/rzui-vm/flock.rzui) と [流体](../../examples/rzui-vm/fluid.rzui) は [再生試験](../../tests/acceptance/test_rzui.py#L304) で比較する。
開発、配布、試験のすべてでこの VM を使う。ファイルと標準入力の規則は同じ。
[試験入力](../../tests/acceptance/rzui_language.py) は正常例、拒否例、診断を出す位置を含む。

## 描画専用の実行

`script.run` が true ならシェルから `rzui run` で単発の描画ができる。`session.application` も true の場合は `ui_check` と `ui_show` の `script` に同じ本文を渡す。CLI なら `rzui check - --json` と `rzui show --script -` を使う。
キーとポインターはパネル内の状態と描画にだけ使える。パネルをクリックしてフォーカスすると、左右キーは 123 と 124、空白は 49 として届く。Esc と Ctrl-C は管理側が処理する。
`signal` と `emit` 系の呼び出しは実行前に RZV09 で拒否する。動的な ID、選択、フレーム番号、実行時診断は呼び出し元に渡さない。
更新は宣言したデータに限る。回答が必要なときは描画を閉じ、独立した JSON の選択肢を `ui_ask` に渡す。端末が確定した ID だけを回答として使う。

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
初回と再表示時の `update(dt)` には 0 秒を渡す。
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

| 呼出し                              | 場所と結果                                                                                              |
| ----------------------------------- | ------------------------------------------------------------------------------------------------------- |
| number(String, Float, Float, Float) | setup。名前、初期値、最小、最大。重複不可                                                               |
| layers(Int, Int)                    | setup。画像とセルを一緒に描く。image と合わせて 1 回だけ                                                |
| image(Int, Int)                     | setup。幅、高さ。最大 8192、積は 262140 まで。1 回だけ                                                  |
| fps(Int)                            | フック内。0〜60。0 は変更時のみ（既定）                                                                 |
| value(String)                       | data 専用。宣言した値を Float で返す                                                                    |
| text(Int, Int, String, Color)       | draw。セル x、y、文字列、前景色。右端の不完全な文字は描かない                                           |
| target(String, Int, Int, Int, Int)  | draw。空でない ID、セル x、y、幅、高さ。画面内、重複不可                                                |
| selection(String, Int)              | draw。登録した対象の選択 ID・版を 1 回指定する                                                          |
| selectByKey(String, String, Int)    | key。矢印による移動前に元の ID、次の ID、版を渡す                                                       |
| confirm(String, Int)                | key。Enter の参照元と ID・版が一致し、未消費なら true。結果は Bool                                      |
| components(String)                  | setup。1 回だけ。[部品の定義](../../commands/rzui/spec/components.json)に沿った JSON リテラルを指定する |
| isSelected(String)                  | フック内。フォーカスがこの ID にあるかを Bool で返す                                                    |
| activated(String)                   | フック内。部品の直近の確定 ID と一致すれば true。描画完了で消える                                       |
| controlValue(String)                | フック内。スライダーまたは進捗の値を Int で返す                                                         |
| setControl(String, Int)             | フック内。スライダーまたは進捗に 0〜100 を設定する                                                      |
| clear(Color)                        | draw。画像を指定色で塗る                                                                                |
| circle(Point, Float, Color)         | draw。中心、半径、色。画像外は切り取る                                                                  |
| point(Float, Float)                 | 純粋。Point を返す                                                                                      |
| float(Int)                          | 純粋。Float に変換する                                                                                  |
| sin(Float), cos(Float)              | 純粋。ラジアンを受け取り Float を返す。絶対値 1e9 まで                                                  |

文として呼べるのは戻り値なしの組み込みだけ。image での text と部品、セルモードでの clear / circle は描画時に拒否する。
[混在表示](../../examples/rzui-vm/layers.rzui)の `layers` は画像の上にセル背景・文字・部品を重ねる。
対応パネルに限り、ポインターを拡大後の物理位置から論理画素に変換する。部品 ID はセル座標から照合する。
`scrollUp`（12）、`scrollDown`（13）は混在表示での上下スクロール。座標がないため `inside` は偽。表示中でフォーカスのあるスライダーを調整できる。押下・確定は発生しない。

部品は入力フックより先に入力を処理し、draw の最後に同じキャンバスへ描画する。選択と操作対象は自動登録する。
`activated` はシーン内で直近の操作に反応するための値。外部に利用者の承認を通知する権限は持たない。

```rzui
rzui 2;
on setup() {
    components("{\"version\":1,\"type\":\"column\",\"children\":[{\"type\":\"slider\",\"id\":\"speed\",\"value\":25},{\"type\":\"progress\",\"id\":\"done\",\"value\":0}]}");
}
on draw() {
    if isSelected("speed") { setControl("done", controlValue("speed")); }
}
```

### 更新と通知

[前景ジョブの制御](../../README.md#keep-a-panel-open-during-a-conversation)からの更新には、[宣言と制限](../rzui-runtime/src/parameters.rinzu)を使う。
[動作例](../../tests/acceptance/rzui-input/data.rzui)は既知の入力を使う開発試験用。この例の `signal` と `emit` 系の関数は開発用サンプルに限定する。

| 関数                                                                                | フックと内容                                                     |
| ----------------------------------------------------------------------------------- | ---------------------------------------------------------------- |
| `number(String, Float, Float, Float)` / `value(String)`                             | 数値の初期値と範囲を setup で宣言し、data で読み取る。           |
| `parameter(String, String, String)`                                                 | setup で名前、型定義の JSON、初期値の JSON を宣言する。          |
| `dataBool(String)`、`dataNumber(String)`、`dataString(String)`                      | data で値を Bool、Float、String として読み取る。                 |
| `dataLength(String)`                                                                | data で配列の要素数を Int で返す。                               |
| `signal(String, String)`                                                            | setup で通知名と値の型定義を宣言する。最大 16 名。               |
| `emit(String, String)`                                                              | 名前と JSON 文字列で通知する。文字列はデータとしてのみ解析する。 |
| `emitBool(String, Bool)`、`emitNumber(String, Float)`、`emitString(String, String)` | 各型の値を通知する。                                             |

型定義は `{"type":"boolean"}`、`{"type":"string","maxBytes":32}`、`{"type":"number","minimum":0,"maximum":4}`、
`{"type":"array","maxItems":2,"items":{"type":"boolean"}}`、`{"type":"object","properties":{"enabled":{"type":"boolean"}}}` の形式。
未知のキーを拒否し、レコードはすべてのフィールドを必須とする。階層 5 段、文字列 4096 バイト、配列 1024 要素、レコード 32 項目まで。
名前は 1〜128 バイト。複合値はスラッシュで区切ったパスで参照する。例は `dataString("rows/0/name")`。1 回の data で 4096 参照まで。

更新は最上位キー単位で置き換え、合計 65536 バイト、深さ 16、4096 ノードを再検査する。
すべての検証が通ると同じ VM の `on data()` を 1 回呼ぶ。例外時はシーンを停止し、新版や未確定の通知を返さない。
開発用サンプルの初期化・更新・各描画の通知は 1 バッチに最大 16 件、8192 バイト。管理側が `source` を `script` に固定する。
宣言は実行時に検査する。静的な `check` は関数の引数、型、フックを検査し、setup を実行しない。

### 数値配列と画素

`state a = grid(w,h);` はシーンが開始するときに 0 で初期化する行優先の Int 配列。w と h は整数リテラル。各辺 1〜8192、全宣言の合計 262144 要素。検査時に配列は確保しない。型 Grid は参照であり、宣言された配列と let の別名だけを使える。配列そのものの代入、整数からの変換、関数の引数・戻り値への指定はできない。組み込みによる要素の変更と、同じ寸法の配列の中身の交換ができる。

`repeat 4 as i { put(a,i,i*2); }` の i はそのブロック内だけで使える読み取り専用の Int で、0 から 3 までを取る。回数 0 なら実行しない。添字は 0 から w×h−1 まで。読み書きの範囲外、ゼロ除算、結果の Int 範囲外、不正な寸法の組み合わせは実行を停止する。点描は画像外をクリップする。

以下の表で g、dst、src、a、b、u、v、xs、ys、matrix、bias、pa、pb は Grid、中心 p と傾き q は成分が −8192〜8192 の整数である Point。引数はほかに指定しなければ Int。結果のない操作は文として書く。配列演算は各フックで使える。配列演算以外の純粋な数値処理は関数内でも使える。数式中の除算は 0 方向に切り捨てる。

| 組み込み                                        | 動作                                                                                                                                                                                                        |
| ----------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| integer(x)                                      | Int 範囲内の Float を 0 方向へ切り捨てる                                                                                                                                                                    |
| min(x,y)、max(x,y)、clamp(x,low,high)、mod(x,y) | 小さい値、大きい値、両端を含む制限、切り捨て除算の剰余。low ≤ high、剰余の y は 0 以外                                                                                                                      |
| nextSeed(seed)                                  | 1〜2147483646 の種を 48271 倍し、2147483647 で割った余りを返す。状態に保存するのは呼出側                                                                                                                    |
| rgb(n)、pixel(x,y,color)                        | 0〜16777215 を Color に変換。pixel は draw で指定した Color の 1 点を描く                                                                                                                                   |
| get(g,i)、put(g,i,n)                            | i 番目の Int の取得、設定。各 1 要素                                                                                                                                                                        |
| swap(a,b)                                       | 同じ寸法の配列の内容を参照交換。要素のコピーは 0                                                                                                                                                            |
| ramp(dst,dx,dy,k,d)                             | 各座標 (x,y) に (k + dx×x + dy×y) / d を格納。出力 N 要素で N 回                                                                                                                                            |
| distances(dst,xs,ys,n)                          | 正方行列に先頭 n 点の全組のユークリッド距離の二乗を設定。n は 0 以上で、各入力の長さと行数以下。残りは 0。5N 回                                                                                             |
| rowCounts(dst,matrix,low,high)                  | low 以上 high 未満の要素数を各行で数える。出力の長さは行数と同じ。行列の要素数 M + N 回                                                                                                                     |
| rowDeltas(dst,matrix,src,low,high,k,b,s)        | 上と同じ区間で、行 i、列 j、値 z ごとの (src[j] − src[i]) × k / (b + s×z) の和を出力。正方行列の一辺が両配列の長さ。3M + N 回                                                                               |
| splat(dst,p,r,k)                                | 距離の二乗を z とし、半径 r の内側で現在値と k×(r²−z)/r² の大きい方を格納                                                                                                                                   |
| impulse(dst,p,q,k,r,h,d,limit)                  | 格子間隔 h、中心からの差が (a,b) なら z = a²+b²。半径内で (k + q.x×a + q.y×b)×(r²−z)/d を加算し ±limit に制限。d は正、limit は非負                                                                         |
| stencil(dst,src,bias,k,d)                       | 同寸法の格子に (中心×k + 上下左右の合計 + bias の同一位置の値) / d を格納。外周は 0。7N 回                                                                                                                  |
| warp(dst,src,u,v,unit,gain)                     | 同寸法の入力の (x−u/unit, y−v/unit) を四辺に制限し双一次補間。整数化後に gain/256 を掛け再度整数化。u、v は同寸法で両辺が出力を割り切る格子。各区画で同じ変位を使う。unit は 1〜8192、gain は 0〜256。7N 回 |
| combine(dst,a,b,k,l,base,d,n)                   | 先頭 n 個について (a[i]×k+b[i]×l+base)/d、d は 0 以外。各積と各加算も Int で検査。3n 回                                                                                                                     |
| quotient(dst,a,b,k,n)                           | a[i]/(b[i]+k)。分母は 0 以外。3n 回                                                                                                                                                                         |
| peak(dst,a,b,k,n)                               | k と a[i]、b[i] の絶対値の最大値。3n 回                                                                                                                                                                     |
| bound(dst,src,lo,hi,n)                          | src[i] を閉区間 [lo,hi] に制限して格納。2n 回                                                                                                                                                               |
| reflect(a,b,lo,hi,n)                            | a[i] が閉区間 [lo,hi] の外なら、a[i] をその範囲に制限し b[i] の符号を反転。異なる 2 配列を使う。4n 回                                                                                                       |
| stamp(g,x,y,u,v,ink)                            | draw で 7 列の各行 (dx,dy,k,d,l,s,c) から、(x+dx+u×k/d+v×l/s, y+dy+v×k/d−u×l/s) に点を描く。d と s は正。各商と座標は Int 範囲。c は RGB 整数または −1 で Color の ink を使用。1 行 7 読出しと 1 画素       |
| freeze(g,pa)                                    | setup で g の各要素 i に pa[i] を適用し、不透明な RGBA の画像を g に 1 回だけ記録。元の格子の変更・交換は記録済み画像に影響しない。5N 回を予約                                                              |
| roll(g,y)                                       | draw で記録済み画像の y 行目を先頭にし、末尾から先頭に折り返して描く。y は 0 以上で高さ未満。宣言した画像と同寸法。最大 4N 回と N 画素                                                                      |
| palette(a,b,pa,pb,base)                         | draw で同寸法の a、b の全要素について Color の base の RGB 整数値と pa[a[i]]、pb[b[i]] の和を不透明な RGB として描く。5N 回に加えて N 画素                                                                  |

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
| RZV02  | 未知の版。この仕様がサポートする v2 の機能を使って書き直す                                                                                          |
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

## 実行と上限

macOS でリポジトリのルートから `scripts/build-rzui-vm.sh` を実行すると、`build/commands` に管理側と実行器を作る。標準配布版と同じ実行器と vm.sb を配置する。前景アプリケーションで `script.run` が true なら、端末内で生成した RZUI 2 を描画専用で実行できる。

```sh
export RZUI_VM="$PWD/build/commands/rzui-vm"
python3 tests/acceptance/test_rzui_vm.py -v
python3 tests/acceptance/test_rzui_components.py -v
python3 tests/acceptance/test_rzui_vm_limits.py -v
python3 tests/acceptance/test_rzui_vm_manager.py -v
python3 tests/acceptance/rzui-isolation/test_profiles.py -v
export RINZU_RZUI_TEST_ROOT="$PWD"
(cd tests/acceptance/rzui-vm && rinzu test tests --timeout-ms 600000)
(cd tests/acceptance/rzui-state && rinzu test tests --timeout-ms 600000)
```

| 適用範囲     | 上限                                                                                                                      |
| ------------ | ------------------------------------------------------------------------------------------------------------------------- |
| ソース       | 256 KiB、8192 トークン、識別子 128 バイト、文字列 4096 バイト、式とブロック各 32 段、式 4096、命令 8192                   |
| 状態と呼出し | 状態 128、関数 64、局所変数と引数の合計 128 / 関数、引数 8、呼出し 16 段、評価スタック 128 / 関数、フックごとに 10 万命令 |
| 画像         | 各辺 8192、面積 262140 画素、clear とクリップ後の円の外接矩形の累計 1048576 画素 / 枚                                     |
| セル         | 上書き込みで 8192 区間、描画する文字列の累計 1 MiB、重なり処理の走査 1048576 区間 / 枚                                    |
| 入出力       | 操作対象 256、入力 64 件 / 要求、待機 256 件、本文 1 MiB、子の返信 1114112 バイト                                         |
| 監視         | 読込、検査・起動は各 5 秒、最初の表示領域を待つ時間 4 秒、描画要求 2 秒。観測した子の RSS が 128 MiB を超えると停止する   |
| CPU          | 描画中は 1 秒あたり 800 ms を目安に調整し、一時的な超過は 50 ms まで許容する。検査専用プロセスの CPU 時間は 120 秒        |
| ファイル     | 出力ファイル 1 個につき 128 KiB。診断の読み込みは 64 KiB                                                                  |

`rzui capabilities --json` の `available` と `reason` で[前景ペインの利用可否](../rzui/src/capabilities.rinzu)を確認する。
照合できたときだけ `session.busy`・`panel`・`input` が付く。`topics` の仕様は CLI と同じマニフェストで検証する [spec](../../commands/rzui/spec) にある。

`rzui capabilities --json` は[管理側と VM の上限](../rzui-runtime/src/limits.rinzu)、[描画の上限](../rzui-drawing/src/limits.rinzu)、[送受信する本文の上限](../rzui-runtime/src/protocol.rinzu)を `limits` に整数で返す。`requestBytes` は許可と入力 64 件を含む 84776 バイト、`replyBytes` は画像と操作対象を含む 1114112 バイト。`frameBytes` は端末に提出する本文だけに適用する。`maxFps` はシーンが指定できる更新頻度で、入力やリサイズによる更新は別途発生する。`script.run` は前景アプリケーションに対する端末の描画対応を示す。開発用環境変数では変わらない。

[管理側の試験](../../tests/acceptance/test_rzui_vm_manager.py)で OS の実効値、無応答時の終了、取消から回収まで 250 ms 以内、連続 97 枚の最大サイズの描画と PTY 復帰を確認する。`LIMIT` 行は入口、負荷名、上限からの差、起動から終了までの実測 ms。負荷の生成方法は[境界入力](../../tests/acceptance/test_rzui_vm_limits.py)にある。

`check` は入力を静的に検査し、隔離された子で命令の検証までを行う。実行時の上限超過で作りかけの画面を公開しない。

描画中は RZUI が累積 CPU 時間によって終了させることはない。ペインを閉じるか、パネルにフォーカスを移して Esc または Ctrl-C を押すと終了する。前景アプリが終了した場合や前景から外れた場合も、そのアプリが開いたパネルは閉じる。

管理側は子の全スレッドのユーザー時間とシステム時間の増分から、経過時間に応じた予算（`cpuMsPerSecond`）を差し引く。余った予算は繰り越さない。超過分が `cpuBurstMs` を超えると次の描画要求を遅らせる。待機中も入力と終了を受け付け、最大 100 ms 間隔で監視する。描画要求を抑えても超過分が `responseMs` に達する異常な子は停止する。CPU と RSS は標本値で、観測間の超過を防ぐものではない。

`RZUI_TEST_CPU_LIMIT=1` を設定すると管理側の試験で CPU 時間が 120 秒を超えた後も描画でき、Esc で子を回収できることを確認する。

## 配布版の検証

[配布手順](../../README.md#build-a-macos-app-with-the-cell-ui-tools)で生成したアプリから、同じ CLI、実行器、隔離設定を持つ計測用アプリを作る。
[実表示の試験](../../tests/acceptance/compare_rzui.py)は、毎回新しいアプリ・ホームでの初回と、同一ペインでの再実行・編集、共有場所、同じアプリ、新しいセッション、事前検査後を区別する。
記録は各条件の入力ハッシュ、設置先、画面 ID、実表示完了時刻まで照合する。旧版の実行ファイルやビルド環境は使わない。

```sh
export RZUI_APP_VM="$PWD/build/Rinzu Terminal.app"
export RZUI_TEST_ASSETS="$RZUI_APP_VM/Contents/Resources/app/assets"
export RZUI_TEST_PROFILE_ROOT="$RZUI_TEST_ASSETS/cell-ui"
export RZUI_VM_TOOLS="$RZUI_TEST_PROFILE_ROOT/rzui-tools"
export RZUI_VM_TOOL="$RZUI_TEST_PROFILE_ROOT/tool.sh"
export RZUI_VM="$RZUI_VM_TOOLS/rzui-vm"
python3 tests/acceptance/test_rzui_startup.py -v
python3 tests/acceptance/test_rzui_replay.py -v
python3 tests/acceptance/test_rzui_vm_manager.py -v
python3 tests/acceptance/rzui-isolation/test_profiles.py -v
python3 tests/acceptance/profile_rzui_resources.py --app "$RZUI_APP_VM" --measure inventory
display="$PWD/build/display/Rinzu Terminal.app"
scripts/build-rzui-display.sh "$display" "$RZUI_APP_VM"
python3 tests/acceptance/compare_rzui.py --app "$display" --embedded --trials 20 --logs build/startup
python3 tests/acceptance/analyze_rzui_startup.py --compare \
  --trials 20 --csv build/startup.csv build/startup/*.log
python3 tests/acceptance/profile_rzui_resources.py --app "$display" --embedded --measure input
python3 tests/acceptance/profile_rzui_resources.py --app "$display" --embedded --measure reopen playback
```

起動測定では詳細トレースを無効にし、他のビルド・画面試験を止める。`--compare` は今回の測定値を集計する。
配布判定には、別途保管した VM4-03 の基準表 `rzui-vm4-reference.csv` の絶対パスを `RZUI_REFERENCE` に指定し、同じログで次の照合も行う。基準表がない場合は配布判定を保留する。

```sh
python3 tests/acceptance/analyze_rzui_startup.py --reference "${RZUI_REFERENCE:?}" \
  --trials 20 build/startup/*.log
```

[判定処理](../../tests/acceptance/analyze_rzui_startup.py)は基準表 280 件の SHA-256 と測定の組み合わせを検査し、初回の中央値 150 ms 以下、中央値と P95 の両方が保存値未満であることを各例で確認する。
短い試行は `--trials 3` と `--compare` で集計し、配布判定から分ける。入力試験と CPU・RSS の採取は別に行う。
子の内訳は `python3 tests/acceptance/profile_rzui_startup.py` で計測用コピーを作って照合する。署名済みアプリの実表示時間と合算しない。
