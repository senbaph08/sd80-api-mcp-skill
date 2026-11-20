# 音色選びリファレンス

## サウンドセット(マニュアルの説明に基づく)

| ID | セット | 性格 | 使いどころ |
|---|---|---|---|
| `cla` | Classical | アンサンブルに溶ける基本セット(GM2互換) | 伴奏、編成が厚いとき |
| `con` | Contemporary | 楽器単体のリアルさ重視。ベロシティスイッチが多い | 目立つ生楽器、表情のある伴奏 |
| `sol` | Solo | ソロで映える。ステレオサンプル(St.)、ビブラート付き(vib) | メロディ、主役 |
| `enh` | Enhanced | MFX込みで設計(歪み、ロータリー、フェイザー等)。MFX無しの音色も一部ある | 主役級(ch1〜3) |
| `sp1` | Special 1 | Enhanced選抜+独自音色: ピアノ/エレピ/オルガン/ギター/ベース | 同上。Nativeモード専用 |
| `sp2` | Special 2 | 同: 弦/合唱/金管/木管/シンセ/民族 | 同上。Nativeモード専用 |

ドラム: `dcla` 標準 / `dcon` 新しめのサンプル / `dsol` ステレオ(St.) / `denh` アンビエンス・ゲート(Amb.)。

## MFX のルール

Nativeモードでは Enhanced / Special の音色を選んでもエフェクトは自動では掛からず、
パートがMFXに接続されている必要がある。MFXは3系統で、出荷時設定ではパート A01〜A03
だけが接続されている。したがって:

- `mfx: true` の音色は **チャンネル1〜3、最大3つ**。
- それ以外のチャンネルでは同じ楽器の `con` / `sol` を使う(`get_instrument` の
  `alternatives.other_maps` に出る)。
- 本体パネルでパートのMFX割り当てを変えていればこの限りではない(ユーザーに確認)。

## 探し方

- `search_instruments(query, role)`: `role` で最適なセットが先頭に来る。
  solo=sol優先 / ensemble=cla,con優先 / realistic=con優先 / effect=enh,sp優先。
- クエリは楽器名・性格・機材名・日本語で通る: `tenor sax` `warm pad` `rotary organ`
  `jupiter brass` `mellotron` `エレピ` `尺八`。
- 結果の `is` が実際の楽器(GM2名または説明)、`tags` が性格、`range` が音域。
- `browse_instruments(category)` は1楽器1行で4セットの名前を横並びにする。全候補を
  一度に見たいときはこちらが速い。

## 名前の略号

| 略号 | 意味 | 略号 | 意味 |
|---|---|---|---|
| `St.` | ステレオサンプル | `Enh.` | Enhanced(MFX/EQ) |
| `vib` | ビブラート付き | 末尾 `w` / `o` | ワイド / キーオフノイズ付き |
| `JP` `MG` `OB` `P5` `CS` | Jupiter / Moog / Oberheim / Prophet-5 / CS-80 系 | `101` `303` `2600` | SH-101 / TB-303 / ARP 2600 |
| `Spin` | ロータリースピーカー | `Tron` | メロトロン |
| `TC` `Strat` `335` `OV` | テレキャス / ストラト / セミアコ / オベーション | `SA` | SA音源デジタルピアノ |
| `Dyno` `Tynes` `Stage 73` | ローズ系 | `Wurly` `Whirly` | ウーリッツァー |
| `Amb.` `Cho.` `Dly.` `Trem.` | アンビエンス / コーラス / ディレイ / トレモロ | `Brite` `Br.` | ブライト |

## 役割別の出発点(名前とセットの性格からの選定。耳で確認して差し替える)

| 役割 | 主役向き | 伴奏向き | MFX(ch1〜3) |
|---|---|---|---|
| ピアノ | `sol-001-00` St.Piano 1 | `con-001-00` Ac.Piano / `con-001-02` Mild Piano | `enh-001-00` SD Piano |
| エレピ | `sol-005-01` Sweet Tynes | `con-005-00` Soft Rhodes / `con-006-00` FM E.Piano | `enh-005-00` Stage 73 |
| オルガン | `sol-019-00` Rock Organ | `con-017-03` Tone Wheel | `enh-017-00` Perky Spin |
| アコギ | `sol-025-00` Nylon Gt 3 | `con-026-00` OV Steel Gt | `enh-025-00` Enh.Nylon Gt |
| エレキ | `sol-028-01` Chorus Clean | `con-029-00` TC Mute Gt | `enh-031-00` Heavy DistGt / `enh-030-00` TC Lead Gt |
| ベース | `sol-033-00` Fat Aco.Bass / `sol-034-00` Jazz Bass | `con-034-00` Fingered Bs2 / `con-038-00` Funky Slap | `enh-038-00` Enh.Slap Pop |
| 弦 | `sol-041-00` Violin 2 vib / `sol-049-00` St.Strings | `con-049-00` Strings 2 / `sol-050-00` St.Slow Str | `sp2-005-00` Overture Str |
| 金管 | `sol-057-00` Romantic Tp / `sol-062-00` St.Brass | `con-062-01` BrassSection | `sp2-031-00` Brass Orch |
| サックス | `sol-067-00` Blow Tenor / `sol-066-00` AltoSoft vib | `con-066-00` Breathy Alto | `sp1-015-00` NY Tenor |
| 木管 | `sol-074-00` Flute vib / `sol-069-00` Classic Oboe | `cla-072-00` Clarinet | `enh-074-00` Enh.Flute |
| シンセ | `con-082-00` JP Saw Wave | `sol-090-00` Warm Pad 3 | `sp2-065-00` JP-6 Lead / `sp2-080-00` OB Borealis |

ジャンル一式は `suggest_palette(style)`(引数なしで全30スタイルの一覧)。

## ドラムセット(PC番号は4マップ共通)

| PC | セット | 用途 |
|---|---|---|
| 001 | Standard | 万能(ポップ/ロック) |
| 009 | Room | 部屋鳴りのスネアとタム |
| 017 | Power(denhは Gated Power) | 80年代パワーロック |
| 025 | Electric / Dance / Rust / Techno | 電子ドラム / ダンス / 70年代キック / 909テクノ |
| 026 | Analog / Rave / Analog2 / Bully | 808 / 808レイヴ / 909 / 909+808ハード |
| 033 | Jazz | ジャズ(柔らかいキック) |
| 041 | Brush | ブラシ(38 tap / 39 slap / 40 swirl) |
| 049 | Orchestra | 演奏会用打楽器。鍵41〜53はティンパニ |
| 057 | SFX | 効果音メニュー(鍵39〜84) |

例: ステレオのジャズキット = `dsol-033-00`、909テクノ = `denh-025-00`、808 = `dcla-026-00`。

## 聴き比べと記憶

1. 候補を2〜4個に絞り `audition_instruments([...])`。既定でch1(MFXパート)で鳴る。
2. 返ってきた順番をユーザーに伝え、どれが良いか聞く。
3. `rate_instrument(id, rating, note)`: 2=お気に入り / 1=良い / 0=普通 / -1=避ける。
   評価は検索順位に反映され、`sd80_status` の `rated_tones` に出る。
4. `guess: true` の音色(Specialセットの謎めいた名前)は必ず聴いてから使う。
