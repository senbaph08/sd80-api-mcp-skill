---
name: sd80
description: Roland SD-80 (Studio Canvas) ハードウェア音源を鳴らして作曲・編曲・演奏・音色選びをするためのスキル。SD-80 / Studio Canvas / 音源モジュールで「曲を作って」「演奏して」「鳴らして」「BGMを作って」「音色を探して・変えて・聴き比べたい」「ドラムパターンを作って」といった依頼や、sd80 MCPツール・sd80ctl サーバーを使う作業では、作業を始める前に必ずこのスキルを読むこと。Use this whenever the user wants to compose, arrange, play, audition or pick sounds on the Roland SD-80 synthesizer - including short requests like "play something jazzy" or "change the piano sound" when the sd80 tools are available.
---

# SD-80 で音楽を鳴らす

Roland SD-80 はユーザーのPCにつながった実機の音源モジュール(1,280音色 + ドラム36セット、
32パート)。このスキルは、音色を根拠を持って選び、テキスト記法で曲を書いて鳴らし、
ユーザーの耳を使って仕上げるための手順書。

## 1. 道具: 同じツールを2通りで呼べる

| 呼び方 | 使う場面 |
|---|---|
| MCPサーバー `sd80` のツール | ツール一覧にあればこちら(Claude Code では `mcp__sd80__sd80_status` のような名前で見える) |
| 同梱スクリプト `scripts/sd80.py <tool> key=value ...` | MCPが無い / 繋がっていないとき。ツール名も引数も同じ |

スクリプトはこのスキルのフォルダ(この SKILL.md と同じ場所)の `scripts/sd80.py`。
標準ライブラリのみで、シェルから実行する。以下の `<skill>` はこのスキルのフォルダの
絶対パスに置き換える(例: `~/.claude/skills/sd80`、`~/.codex/skills/sd80`)。

```bash
python <skill>/scripts/sd80.py health            # サーバーとSD-80の接続確認
python <skill>/scripts/sd80.py start             # サーバーが落ちていたら起動
python <skill>/scripts/sd80.py search_instruments query="tenor sax" role=solo
python <skill>/scripts/sd80.py play_song @song.json   # 曲はファイルに書いて渡す
```

曲のJSONをコマンドラインに直接書くとシェルの引用符で壊れやすいので、ファイル編集ツールで
ファイルに書いて `@file.json` で渡す。別PCのサーバーには環境変数 `SD80_URL` を向ける。

## 2. 大原則: 自分には音が聞こえない

結果を聴けるのはユーザーだけ。だから次の4つを守ると品質が大きく変わる。

1. **音色は推測でなく検索結果から選ぶ。** IDをでっち上げない。名前は12文字の略称
   (`Barely Bari`, `96 Year`)なので、結果の `is`(実際の楽器)と `tags` を読んで判断する。
2. **警告を無視しない。** `play_song` は小節の拍数違い・音域外・MFXの置き場所違いを
   `warnings` で返す。聞こえない自分にとって、これが唯一の検算手段。直して送り直す。
3. **鳴らしたら、何をどの音色で鳴らしたかを短く伝えて感想を聞く。** 「ピアノを Solo
   セットの St.Piano 1 にしました。硬ければ Mild Piano に替えます」のように、次の一手も
   添える。
4. **感想は `rate_instrument` で保存する。** 「この音いいね」「薄い」といった反応は
   サーバーに残り、次回以降の検索順位と `sd80_status` に反映される。

鳴らすこと自体に事前確認は要らない(そのための道具)。ただし長い曲をいきなり流さず、
まず8小節ほどで音色とバランスを確かめてもらうほうが早く仕上がる。

## 3. ワークフロー

1. `sd80_status` - 接続・現在の設定・過去に評価された音色・保存済みの曲を確認。
   `connected: false` や `mode: null` なら `sd80_init`。
2. **音色を決める**(詳細は `references/tones.md`)
   - ジャンルが決まっていれば `suggest_palette(style)` が編成一式(チャンネル・音色・
     ボリューム・パン・リバーブ・代替候補)を返す。まずこれを土台にする。
   - 個別の音色は `search_instruments(query, role)`。`role` は必ず付ける
     (solo / ensemble / realistic / effect)。
   - 系統を一覧したいときは `browse_instruments(category)`、代替候補と音域は
     `get_instrument(id)`。
3. **曲を書いて鳴らす**(記法は `references/notation.md`、書き方は `references/arranging.md`)
   - 複数パートは `play_song`。不安なら先に `dry_run: true` で検算。
   - 1パートの試し弾きは `play_notes`。
4. **聴いてもらって直す**
   - 音色だけ替える: `play_song(song_id=..., instruments={"piano": "con-001-00"})`
     (曲を送り直さなくてよい)。テンポは `bpm`、途中からは `start_bar`。
   - 候補を聴き比べてもらう: `audition_instruments([...])` → 順番を伝えて選んでもらう。
   - 決まったら `rate_instrument`。
5. 止めるときは `stop_playback`。

`play_song` / `play_notes` はすぐ戻り、演奏はバックグラウンドで続く。`duration_s` を
ユーザーに伝え、演奏中に次の `play_*` を呼ぶと前の演奏は止まる点に注意する。

## 4. 音色選びの要点

同じ楽器が**4つのサウンドセット**に性格違いで入っている。IDは `{セット}-{PC}-{LSB}`。

| セット | 性格 | 向く役割 |
|---|---|---|
| `cla` Classical | アンサンブルに溶ける基本セット | 伴奏、音数の多い編成 |
| `con` Contemporary | 楽器単体のリアルさ、ベロシティで音色が変わる | 目立つ生楽器の伴奏 |
| `sol` Solo | ステレオサンプル(St.)・ビブラート付き(vib)で前に出る | メロディ、主役、ソロピアノ |
| `enh` Enhanced | マルチエフェクト(MFX)込みで設計(歪みギター、ロータリーオルガン等) | 主役級の3音色まで |
| `sp1` `sp2` Special | Enhancedの選抜 + SD-80独自音色。ほぼMFX前提 | 同上 |

**MFXの制約(最重要)**: `mfx: true` の音色(enh / sp1 / sp2)は、出荷時設定では
**グループAのチャンネル1〜3でしかエフェクトが掛からない**。4以降に置くと素の音になり、
狙った音にならない。MFX音色は1曲3つまで・チャンネル1〜3に置き、それ以外は con / sol
を使う。`suggest_palette` はこの配置を守っている。

- ドラムはチャンネル10。`d` で始まるID(`dsol-001-00`)がドラムセット。
- `guess: true` は「名前からの推測」の印。使う前に `audition_instruments` で確認する。

## 5. 記法の要点

```
C4:1 E4:0.5 G4:0.5 | C4+E4+G4:2 R:2     音名:拍数 / + で和音 / R 休符 / | 小節線
C4:1@110   C4:2~ | C4:2   [C2:1 G2:1]*4  ベロシティ / タイ / 繰り返し
ped=on  expr=40>110:4  bend=1.5          ペダル / 4拍かけてクレッシェンド / ピッチベンド
```

- C4 = 中央のド(MIDI 60)。長さは拍(4分音符=1)。省略すると1拍。
- 小節線 `|` は任意だが、書けば各小節の拍数を検算してくれる。**必ず書く。**
- ドラムはグリッドが書きやすい(1文字=16分音符。`x` 普通 `X` アクセント `o` 弱 `.` 休み):
  `{"kick":"x...x...x...x...","snare":"....x.......x...","chh":"x.x.x.x.x.x.x.x."}`

曲は `tracks`(チャンネルと音色)と `sections`(セクションごとの各パート)で書く。
**パートがセクションより短いと自動で繰り返される**ので、1小節のドラムや2小節のベース
リフはそのまま書けばよい。

```json
{"song": {
  "name": "demo", "bpm": 110, "swing": 0,
  "tracks": [
    {"name": "piano", "channel": 1, "instrument_id": "sol-001-00", "volume": 96},
    {"name": "bass",  "channel": 2, "instrument_id": "sol-033-00", "reverb": 15},
    {"name": "drums", "channel": 10, "instrument_id": "dsol-001-00"}],
  "sections": {
    "A": {"bars": 4, "parts": {
      "piano": "C4+E4+G4:2 F4+A4+C5:2 | G3+B3+D4:2 C4+E4+G4:2",
      "bass":  "C2:2 F2:2 | G2:2 C2:2",
      "drums": {"kick": "x.......x.x.....", "snare": "....x.......x...",
                "chh": "x.x.x.x.x.x.x.x."}}}},
  "arrangement": ["A", "A"]}}
```

## 6. 良く鳴らすコツ(抜粋)

- **音域を守る。** ベースは E1〜G3、メロディは C4〜C6 あたり。`get_instrument` の
  `range` と `writing_tip` を見る。音域外は警告になる。
- **ベロシティに抑揚を付ける。** 全部同じ強さだと機械的に聞こえる。強拍 100 前後、
  裏拍 70〜85、`humanize: 0.3` も有効。
- **帯域を分ける。** パッドやストリングスは volume 60〜80 に下げ、ピアノとギターは
  オクターブか `pan` で分ける。ベースとキックは中央。
- **ジャズ・ブルースは `swing: 0.6〜0.7`。**
- 管楽器・ソロ弦は単音で、息継ぎの休符を入れる。

詳しくは `references/arranging.md`(ジャンル別のドラム・ベースパターン集つき)。

## 7. リファレンス

| ファイル | 読むとき |
|---|---|
| `references/tones.md` | 音色を選ぶ前。セットの違い、名前の略号、役割別のおすすめ、ドラムセット |
| `references/notation.md` | 曲を書く前。記法の全文法、ソングの全フィールド、よくある間違い |
| `references/arranging.md` | 編曲するとき。パートの書き方、ミックス、ジャンル別パターン |
| `references/troubleshooting.md` | 音が出ない、サーバーに繋がらない、音が薄い、止まらない |

MCP経由では同じ内容を `sd80_guide(topic)` でも読める。
