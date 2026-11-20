# SD-80 を Windows 10 / 11 で認識させる

Roland が配布している SD-80 の純正 USB ドライバは Windows 8.1 までの対応で、
Windows 10 / 11 では「ドライバがインストールされていません(コード 28)」となり
MIDI ポートが現れません。次のどちらかの方法で使えます。

## 方法A: GENERIC モード(推奨)

SD-80 本体を **GENERIC モード**(標準の USB MIDI / Audio クラス準拠モード)で起動すると、
Windows 内蔵のドライバで認識され、純正ドライバは不要です。切り替え方は SD-80 の
オーナーズマニュアル(USB ドライバ・モードの設定)を参照してください。

認識されると、次のような MIDI ポートが現れます。

| ポート名 | 用途 |
|---|---|
| `EDIROL SD-80` | OUT1 = パートグループ A(ch1-16) |
| `MIDIOUT2 (EDIROL SD-80)` | OUT2 = パートグループ B(ch1-16、パート17-32) |
| `MIDIOUT3` / `MIDIOUT4` | エディタ・データ転送用(このAPIでは使わない) |

API はこの名前を自動検出します。純正ドライバ(ADVANCED モード)の
`EDIROL SD-80 MIDI OUT 1 / 2` という名前にも対応しています。

```bat
py -m sd80ctl ports       :: A / B に SD-80 のポートが表示されればOK
py -m sd80ctl selftest    :: 実機から音が鳴る
```

## 方法B: 5ピン MIDI ケーブル

USB を使わず、手持ちの MIDI インターフェイスの MIDI OUT → SD-80 の MIDI IN 1 につなぐ
方法です(SD-80 は USB ケーブルを抜いて電源を入れると MIDI モードで起動します)。

1. `POST /midi/probe` — 全出力ポートに Identity Request を送り、Roland 機器の応答が
   あったポートを表示(SD-80 の MIDI OUT → インターフェイスの MIDI IN も配線した場合)。
2. `open_midi_port` ツール(または `POST /midi/port {"name": "<ポート名>", "group": "A"}`)
   でそのポートを開く。
3. `sd80_init` で初期化。

この方法では MIDI IN 1 につながる 16 パート(グループ A)だけが使えます。

## 純正ドライバについて

Windows 10 / 11 で純正ドライバを動かすには、ドライバ定義ファイルの改変と
ドライバ署名の強制の無効化が必要になります。システムの安全性を下げるため、
このプロジェクトでは推奨しません。GENERIC モードで機能上の不足はありません。
