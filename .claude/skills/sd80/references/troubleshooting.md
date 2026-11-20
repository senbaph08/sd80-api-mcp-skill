# トラブルシューティング

## まず見るもの

`sd80_status`(スクリプトなら `sd80.py health`)。`connected` / `mode` / `warning` の
3つでほとんど切り分けられる。

## サーバーに繋がらない

| 症状 | 対処 |
|---|---|
| `sd80.py` が `cannot reach the SD-80 server` | SD-80がつながっているPCで `sd80.py start`、または `start_server.bat` を実行 |
| sd80 のMCPツールが一覧に無い | サーバーを起動してから新しいセッション/スレッドを開く。登録先は Claude Code が `~/.claude.json`(またはプロジェクトの `.mcp.json`)、Codex が `~/.codex/config.toml` の `[mcp_servers.sd80]`、URLは `http://127.0.0.1:8760/mcp`。繋がるまではスクリプトで代用できる |
| 別PC(Mac等)から使う | サーバー側で `SD80_MCP_TOKEN` を設定して `start_server_tailscale.bat` で起動(トークン必須)。クライアント側は `SD80_URL=http://<サーバーPCのIP>:8760` と同じ `SD80_MCP_TOKEN` を設定。詳しくはプロジェクトの `docs/REMOTE_SETUP.md` |
| `401 unauthorized` | サーバーが `SD80_MCP_TOKEN` を要求している。同じ値を環境変数 `SD80_MCP_TOKEN` に設定 |
| `403 forbidden host` | トークンなしのサーバーは `localhost` 宛てにしか応答しない。`http://127.0.0.1:8760` で接続するか、サーバーにトークンを設定する |
| 起動に失敗する | `data/server.log` を読む。ポート8760が使用中なら既に起動している可能性が高い(`health` で確認) |

## 音が出ない

1. **`warning: NOT CONNECTED`** → `sd80_init`(SD-80のポートを自動検出して開く)。
   それでも駄目なら `list_midi_ports` でポートを確認し `open_midi_port`。
   SD-80の電源とUSBケーブルを確認してもらう。
2. **`sent: true` なのに無音** → 本体側の問題。ユーザーに確認してもらうこと:
   本体の音量つまみ、ヘッドホン/スピーカーの接続、本体が NATIVE 表示になっているか。
3. **ポート一覧にSD-80が無い** → 本体をGENERICモード(電源投入時に設定するUSB MIDI
   クラス準拠モード)で起動するとWindows標準ドライバで認識される。経緯は
   プロジェクトの `docs/SD80_DRIVER_SETUP.md`。
4. **特定のパートだけ無音** → そのチャンネルの `volume` が0でないか、前の曲の
   `expr=` が残っていないか(`play_song` は開始時にリセットするので通常は起きない)。
   音域が極端に外れていないか(`summary.tracks` の `range`)。
5. **ドラムが鳴らない / 変な音** → OrchestraSet と SFX Set は鍵盤配列が違う。
   `get_instrument(<セットID>)` でキー表を確認する。

## 音が薄い・エフェクトが掛かっていない

Enhanced / Special の音色を ch4 以降に置いている。出荷時設定でMFXが掛かるのは
グループAの ch1〜3 だけ。ch1〜3 に移すか、同じ楽器の con / sol に替える。
本体パネルでパートのMFX割り当て(Part Output Assign)を変えている場合は挙動が変わる
ので、ユーザーに設定を聞く。

## 音が止まらない・前の音が残る

`stop_playback`。予約済みの音符を全部取り消し、全チャンネルに All Sound Off と
ペダルOFFを送る。それでも残るなら `sd80_init`(全パートを初期状態に戻す)。

## 演奏がおかしい

| 症状 | 原因と対処 |
|---|---|
| パートがずれていく | 小節線 `\|` を書いていない、または警告を無視している。全パートに小節線を入れて `dry_run` |
| 途中で切れる | セクションの `bars` より長いパートは切られる(警告が出る) |
| パートが意図せず繰り返される | セクションより短いパートは繰り返しで埋まる。1回だけなら `{"notes": "...", "loop": false}` か休符で埋める |
| 曲が思ったより長い/短い | `summary.bars` と `sections` の `from_bar` を確認。長さは拍(4分音符=1) |
| テンポが揺れる | サーバーPCの負荷。他の重い処理を止める |
| 2曲が重なって鳴る | `play_notes` を `layer: true` で呼んでいる。既定(false)なら前の演奏は止まる |

## ツールがエラーを返す

エラーメッセージに直し方が書いてある。代表例:

- `unknown instrument ...; closest: ...` → 挙がった候補のIDを使う。IDは検索結果から取る。
- `Extra inputs are not permitted`(`song.tracks.0.instrument` など)→ フィールド名の
  間違い。`instrument_id`、`notes`、`drums` など正しい名前に直す。
- `cannot read 'H4' ...` → 音名は A〜G。長さは `:` の後ろ。
- `no drum key named ...` → メッセージ中の別名かキー番号を使う。
- `a drum grid needs a drum track` → そのトラックの `instrument_id` をドラムセット
  (`d...`)にするか、チャンネル10を使う。

## モードについて

`sd80_init` の既定は `native`(全音色が使える)。`gm2` / `gs` / `xg` はSMF再生用で、
Special セットは使えず、instrument_id による音色選択は保証されない。特別な理由が
なければ native のままにする。
