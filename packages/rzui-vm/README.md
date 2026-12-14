# RZUI 2 の言語仕様（VM1）

[Hello](../../examples/rzui-vm/hello.rzui) はセル、[Orbit](../../examples/rzui-vm/orbit.rzui) は RGBA の完全なプログラム。
旧版と比較するため、試作版でのみ読む。ファイルと標準入力の規則は同じ。
[試験入力](../../tests/acceptance/rzui_language.py) は正常例、拒否例、診断を出す位置を含む。

## 版と字句

先頭の宣言は `rzui 2;`。UTF-8、BOM なし。行・列は 1 起点、列は Unicode スカラー数で、タブも 1。
LF と CRLF をそれぞれ改行 1 個と数える。空白、タブ、改行、`//` から行末まではトークン間で無視する。
先頭行の旧マーカー `// rzui: 1`、版省略（旧 `class State`、`fn draw` を含む）は RZV01。
空入力も同じ。旧マーカーの他の版、`rzui 3;` など未知の版は RZV02。互換実行への自動移行はない。

識別子は `[A-Za-z_][A-Za-z0-9_]*` で大文字と小文字を区別する。
予約語は `rzui state fn on let if else repeat true false`、型名、ポインター定数と組み込み関数名。
`import native file socket process thread async await while for class return` は未対応の予約語。
フック名は `on` の直後だけ特別扱いする。文の末尾のセミコロンは必須。

## 文法

```ebnf
program = "rzui" "2" ";" { state } { function } { hook }
state = "state" name "=" literal ";"
function = "fn" name "(" name ":" type ")" "->" type "=" expr ";"
hook = "on" name "(" [ name { "," name } ] ")" block
block = "{" { statement } "}"
statement = "let" name "=" expr ";" | name "=" expr ";" | call ";"
          | "if" expr block [ "else" block ] | "repeat" integer block
call = name "(" [ expr { "," expr } ] ")"
primary = literal | name | call | "(" expr ")"
expr = primary | expr "[" expr "]" | ( "!" | "-" ) expr | expr binary expr
binary = "*" | "/" | "+" | "-" | "<" | "==" | "&&" | "||"
type = "Int" | "Float" | "Bool" | "String" | "Color" | "Point"
literal = integer | decimal | "true" | "false" | string | color
```

- 整数は十進数字 1 個以上。Int は符号付き 32 ビット、正のリテラルは 2147483647 まで。小数は整数部・小数点・小数部が必須で計 15 桁まで。十進整数を 10 の小数桁乗で割った Float（有限の倍精度、絶対値 1e100 以下）とする。負号は単項演算。文字列は二重引用符で囲み、生の制御文字は禁止。エスケープは `\n`、`\t`、`\"`、`\\`。Color は `#` と 16 進 6 桁の RGB。Point は Float 2 個、添字 0 が x、1 が y。
- 優先順位は強い順に添字、単項、`* /`、`+ -`、`<`、`==`、`&&`、`||`。二項は左結合、左から評価。算術・比較は同じ数値型、整数除算は 0 方向に切り捨てる。等値は同じ型、論理は Bool で短絡評価。暗黙変換なし。添字は Int。桁あふれ、非有限値、ゼロ除算、範囲外添字は停止する。
- state の型はリテラルから決める。各シーンに別々に確保し、代入先は state のみ。let は宣言以後の同一ブロック内で有効。引数と let は不変、可視名の再宣言は禁止。関数は 1 引数の純粋な式で、引数、定数、純粋な組み込み、先に定義した関数のみを参照する。再帰と前方参照は禁止。if は Bool、repeat は 0〜1024 の十進リテラル。ブロック内でも上限を共有する。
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
