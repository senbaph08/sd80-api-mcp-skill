# SD-80 Control API — LLM Guide

Roland SD-80 をLLMから操作するための手引きです。MCPもClaude Skillも使えない
クライアント(HTTPだけ叩けるLLM)にはこの文書を渡してください。サーバは
`http://127.0.0.1:8760`(起動: `start_server.bat`)で稼働している前提です。

MCPが使える場合は `http://<host>:8760/mcp`(Streamable HTTP)に接続すれば同じツールが
そのまま使えます。Claude Code では Skill `sd80`(`.claude/skills/sd80/`)が同じ内容を
より詳しく持っています。

## 呼び出し方

すべてのツールは **`POST /tools/{name}`** にJSON引数を送るだけです。

```
POST /tools/sd80_status          {}
POST /tools/search_instruments   {"query": "tenor sax", "role": "solo"}
POST /tools/play_song            {"song": {...}}
GET  /tools                      全ツールの説明とJSONスキーマ
```

- 成功: 200 とJSON。失敗: 400 `{"error": "..."}`(直し方が書いてある)。
- `SD80_MCP_TOKEN` 設定時は `Authorization: Bearer <token>` が必要。
- 詳しい説明書はサーバーから取得できる: `POST /tools/sd80_guide {"topic": "notation"}`
  (topic は overview / tones / notation / arranging / troubleshooting)

## 基本ワークフロー

1. `sd80_status` — 接続(`midi.connected`)、モード、使用中のチャンネル、過去に評価
   された音色、保存済みの曲。`connected: false` や `mode: null` なら `sd80_init`。
2. 音色を決める — `suggest_palette {"style": "jazz"}` で編成一式、
   `search_instruments {"query": ..., "role": ...}` で個別の音色、
   `get_instrument {"instrument_id": ...}` で代替候補と音域。
3. 鳴らす — `play_song`(まず `"dry_run": true` で検算)または `play_notes`。
4. 聴いてもらって直す — `play_song {"song_id": ..., "instruments": {"piano": "con-001-00"}}`
   で音色だけ差し替え、`audition_instruments` で聴き比べ、`rate_instrument` で評価を保存。
5. `stop_playback` で停止。

**LLMには音が聞こえません。** 音色はIDを推測せず検索結果から選び、`warnings` は
すべて解消し、鳴らした内容をユーザーに伝えて感想を聞いてください。

## 音色のルール

`instrument_id` は `{セット}-{PC 3桁}-{LSB 2桁}`。同じ楽器が性格違いで4セットにあります。

| セット | 性格 | 向く役割 |
|---|---|---|
| `cla` Classical | アンサンブルに溶ける基本セット | 伴奏 |
| `con` Contemporary | リアル、ベロシティで音色変化 | 目立つ生楽器 |
| `sol` Solo | ステレオ・ビブラート付きで前に出る | メロディ、主役 |
| `enh` Enhanced / `sp1` `sp2` Special | マルチエフェクト(MFX)前提 | 主役級を3つまで |

- `search_instruments` の `role`(solo / ensemble / realistic / effect)で最適なセットが
  先頭に来る。結果の `is` が実際の楽器、`tags` が性格、`range` が音域。
- **`mfx: true` の音色はチャンネル1〜3にだけ置く(最大3つ)。** それ以外では素の音に
  なるので con / sol を使う。
- ドラムはチャンネル10。`d` で始まるID(`dsol-001-00`)がドラムセット。
- `guess: true` は名前からの推測。`audition_instruments` で確認してから使う。

## 記法

```
C4:1 E4:0.5 G4:0.5 | C4+E4+G4:2 R:2      音名:拍数 / + 和音 / R 休符 / | 小節線
C4:1@110  C4:2~ | C4:2  [C2:1 G2:1]*4    ベロシティ / タイ / 繰り返し
ped=on  expr=40>110:4  bend=1.5          ペダル / 4拍かけてクレッシェンド / ベンド
```

- C4 = 中央のド(MIDI 60)。長さは拍(4分音符 = 1)、省略時1拍。
- 小節線を書くと各小節の拍数を検算する。必ず書く。
- ドラムグリッド: `{"kick":"x...x...x...x...","snare":"....x.......x..."}`
  (1文字 = 16分。`x` 普通 / `X` アクセント / `o` 弱 / `.` 休み)。
  名前は kick snare rim clap chh phh ohh crash ride tom1〜tom6 など。

## ソング

```json
POST /tools/play_song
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

- セクションより短いパートは自動で繰り返される(1小節のドラム、2小節のリフ)。
- トラック直下に `notes` / `drums` を書けばセクションなしでも鳴らせる。
- 返り値: `song_id`、`duration_s`、`summary`(小節数、パートごとの音数と音域)、
  `warnings`(拍数違い・音域外・MFXの置き場所違い)。すぐ戻り、演奏は裏で続く。
- 引数: `song` または `song_id`、`start_bar`、`loops`、`dry_run`、`instruments`、`bpm`。

1パートだけ試すなら:

```json
POST /tools/play_notes  {"channel": 1, "instrument_id": "sol-067-00", "bpm": 120,
                         "notes": "G4:1 Bb4:0.5 C5:0.5 D5:2 | G4:4"}
POST /tools/play_notes  {"channel": 10, "bpm": 100, "repeat": 2,
                         "drums": {"kick": "x...x...x...x...", "chh": "x.x.x.x.x.x.x.x."}}
```

## 低レベルのエンドポイント

スクリプトやデバッグ用に、MIDIに近い操作も残してあります(一覧は `GET /`、仕様は `/docs`)。

```
POST /channels/{ch}/instrument   {"instrument_id": "sol-001-00"}
POST /channels/{ch}/note_on|note_off|note|phrase
POST /channels/{ch}/volume|pan|expression|reverb|chorus|sustain   {"value": 0-127}
GET  /midi/ports    POST /midi/probe    POST /midi/port
POST /midi/cc       POST /midi/program  POST /midi/sysex   (DT1はchecksum自動)
GET  /state         GET /transport      POST /transport/stop
```

通常の作曲・演奏では `/tools/...` だけで足ります。
