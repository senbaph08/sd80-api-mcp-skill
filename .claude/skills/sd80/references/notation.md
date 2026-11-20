# 記法リファレンス

`play_notes` と `play_song` で使うテキスト記法の全文法。

## 音符

空白区切りのトークン。`音名:拍数`。C4 = 中央のド(MIDI 60)、長さは拍(4分音符 = 1)。

| 書き方 | 意味 |
|---|---|
| `C4:1` `F#3:0.5` `Bb2:1/3` `60:2` | 音名(#/b)、分数、MIDI番号も可 |
| `C4` | 長さ省略 = 1拍 |
| `C4+E4+G4:2` | 和音 |
| `R:1` | 休符(`r` `_` も可) |
| `C4:1@110` `C4:1@mf` | ベロシティ 1-127、または pp p mp mf f ff |
| `C4:2~ \| C4:2` | `~` で次の同じ音へタイ |
| `\|` | 小節線。書くと各小節の拍数を検算。足りなければ休符で埋めて警告 |
| `[C2:1 G2:1]*4` | グループの繰り返し |
| `kick:1 snare:1` | ドラムチャンネルではドラム名(空白は `_`: `909_kick_1`) |

- 小節をまたぐ長い音・休符は `C4:8 |`(4/4で2小節)と書けば警告にならない。
- 同時に鳴る別の声部は文字列のリストで渡す: `["C5:4 | D5:4", "C3:1 G3:1 C3:1 G3:1 | ..."]`

## コントローラ(時間を消費しない)

| 書き方 | 意味 |
|---|---|
| `ped=on` `ped=off` | サステインペダル |
| `expr=90` `mod=40` `vol=100` `pan=64` `rev=60` `cho=30` | CC11/1/7/10/91/93 |
| `cutoff=90` `reso=70` `attack=50` `release=80` `cc74=100` | 音作り系・任意CC |
| `bend=1.5` | ピッチベンド(半音単位、既定レンジ±2。トラックの `bend_range` で変更) |
| `expr=40>110:4` `bend=0>2:0.5` | 4拍かけて 40→110 と滑らかに変化(ランプ) |

曲の開始時に各チャンネルのコントローラはリセットされる(expression=127、ペダルOFF)。

## ドラムグリッド

ドラム名 → 文字列。1文字 = 1ステップ(既定 `step` 0.25拍 = 16分音符)。

```json
{"kick": "x...x...x...x...", "snare": "....x.......x...", "chh": "x.x.x.x.x.x.x.x."}
```

`x` 普通(100) / `X` アクセント(122) / `o` 弱(60) / `1`-`9` ベロシティ×14 / `.` `-` 休み。
`|` と空白は無視されるので `x...|x...|x...|x...` と区切ってよい。
3連系は `"step": 1/3` 相当の数値(0.3333)を同じ辞書に入れる。

ドラム名の別名: `kick kick2 snare snare2 rim clap chh phh ohh crash crash2 ride ride2
ridebell china splash tom1`〜`tom6`(高→低)`tamb cowbell shaker maracas cabasa claves
conga hiconga loconga bongo timbale agogo guiro triangle woodblock surdo sticks click`。
セット固有の音は鍵盤名かノート番号で(`get_instrument(<ドラムセットID>)` で一覧)。
OrchestraSet / SFX Set は配列が違うので必ず確認する。

## ソング

```json
{"song": {
  "name": "曲名(保存IDになる)", "bpm": 120, "time_signature": "4/4",
  "swing": 0, "humanize": 0,
  "tracks": [ {...}, ... ],
  "sections": {"A": {"bars": 8, "parts": {"<トラック名>": <内容>}}},
  "arrangement": ["A", "B", "A"]}}
```

**トラック**: `name`(パートのキー。省略時 `ch<番号>`)/ `channel` 1-16(10=ドラム)/
`group` A,B / `instrument_id` / `volume` `pan` `reverb` `chorus` / `velocity`(既定96)/
`transpose`(半音)/ `gate`(音の長さの割合、0.5でスタッカート)/ `bend_range` /
`notes` `drums` `step` `repeat`(セクションを使わず頭から鳴らす内容)。

**セクションのパート内容**は次のどれか:
- 記法の文字列、または文字列のリスト(声部)
- ドラムグリッドの辞書(`"step"` `"loop"` を同居可)
- `{"notes": "...", "loop": false}`(繰り返さず1回だけ)

ルール:
- `bars` 省略時は一番長いパートの長さ。
- **セクションより短いパートは自動で繰り返して埋まる**(1小節のドラム、2小節のリフ)。
- `arrangement` 省略時は定義順に1回ずつ。
- トラック直下の `notes` はセクションと併用でき、1小節目から重ねて鳴る(通しのメロディ等)。
- `swing`: 0〜1。裏の8分を後ろへ(0.66でジャズの3連ノリ)。`humanize`: 0〜1。

**play_song の引数**: `song`(新規・修正)または `song_id`(保存済み)。`start_bar`、
`loops`、`dry_run`(検算のみ)、`instruments`(song_id と併用で音色差し替え)、`bpm`。

## よくある間違い

- 小節の拍数が合わない → 警告を読んで数え直す。8分音符は `:0.5`、16分は `:0.25`。
- `instrument` と書く → 正しくは `instrument_id`。未知のフィールドはエラーになる。
- メロディを低く書きすぎる → C4 が中央のド。メロディは C4〜C6。
- ドラムグリッドをドラムでないトラックに書く → `instrument_id` を `d...` にするか ch10。
- MFX音色(enh/sp)を ch4 以降に置く → 素の音になる。ch1〜3 へ。
