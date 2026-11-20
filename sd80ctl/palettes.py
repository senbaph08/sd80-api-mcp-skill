"""Curated ensembles ("palettes"): a sensible starting line-up per style.

Each palette lists tracks with a channel, a tone and mix values that work
together on the SD-80. Rules baked in:

  * tones from the Enhanced / Special sets (MFX-based) only sit on
    channels 1-3 of group A - the parts that are routed to MFX with factory
    settings - and there are never more than three of them;
  * featured parts use the Solo set, backing parts Contemporary / Classical;
  * drums are on channel 10.

``alt`` holds drop-in alternatives for the same role. The tones were chosen
from the official lists by name and sound-set character, not by ear: audition
(audition_instruments) and swap freely.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Track:
    role: str
    channel: int
    instrument_id: str
    pan: int = 64
    volume: int = 100
    reverb: int = 40
    chorus: int = 0
    alt: tuple[str, ...] = ()
    note: str = ""


@dataclass(frozen=True)
class Palette:
    key: str
    title: str
    aliases: tuple[str, ...]
    tempo: str
    tracks: tuple[Track, ...]
    tips: tuple[str, ...] = field(default_factory=tuple)
    swing: float = 0.0


T = Track

PALETTES: tuple[Palette, ...] = (
    Palette(
        "piano_solo", "Solo piano", ("piano", "ピアノソロ", "ピアノ", "solo piano"),
        "60-140 bpm", (
            T("piano", 1, "sol-001-00", reverb=55,
              alt=("enh-001-00", "con-001-00", "sol-001-02", "con-001-02"),
              note="stereo grand; enh-001-00 SD Piano is the EQ'd showcase piano "
                   "(channel 1-3 only)"),
        ),
        ("use the sustain pedal (ped=on / ped=off) and velocities 50-100 for dynamics",),
    ),
    Palette(
        "pop_band", "Pop band", ("pop", "j-pop", "jpop", "ポップ", "ポップス", "歌謡曲"),
        "90-140 bpm", (
            T("melody", 1, "sol-066-00", volume=105, reverb=50, alt=("sol-074-00", "sol-082-03"),
              note="stand-in for the vocal line"),
            T("bass", 2, "sol-034-00", volume=100, reverb=10, alt=("con-034-00", "sol-035-00")),
            T("piano", 4, "sol-001-00", pan=54, volume=88, alt=("con-001-00",)),
            T("electric piano", 5, "con-005-00", pan=76, volume=78, chorus=30,
              alt=("con-006-00", "sol-005-01")),
            T("strings", 6, "sol-049-00", volume=72, reverb=60, alt=("sol-050-00", "con-049-00")),
            T("acoustic guitar", 7, "con-026-00", pan=38, volume=80, alt=("sol-026-00",)),
            T("drums", 10, "dsol-001-00", volume=105, reverb=30, alt=("dcon-001-00", "dsol-009-00")),
        ),
        ("keep piano / guitar / strings in different octaves so they do not mask the melody",),
    ),
    Palette(
        "ballad", "Ballad", ("ballad", "バラード", "slow"), "56-84 bpm", (
            T("piano", 1, "sol-001-00", volume=100, reverb=55, alt=("sol-001-02", "con-001-02")),
            T("bass", 2, "con-036-00", volume=92, reverb=15, alt=("sol-034-00", "sol-033-00"),
              note="fretless for a singing low end"),
            T("strings", 4, "sol-050-00", volume=78, reverb=65, alt=("sol-049-00",),
              note="slow attack: start notes slightly early"),
            T("pad", 5, "sol-090-00", volume=60, reverb=60, alt=("con-090-00",)),
            T("acoustic guitar", 6, "con-026-00", pan=40, volume=74, alt=("sol-025-00",)),
            T("drums", 10, "dsol-009-00", volume=95, reverb=45, alt=("dsol-041-00",)),
        ),
    ),
    Palette(
        "rock_band", "Rock band", ("rock", "ロック", "j-rock", "band"), "100-170 bpm", (
            T("lead guitar", 1, "enh-030-00", volume=104, reverb=35, alt=("sol-030-00", "sp1-095-00"),
              note="MFX overdrive lead"),
            T("rhythm guitar", 2, "enh-031-00", pan=34, volume=92, reverb=20,
              alt=("con-031-00", "enh-031-02"), note="MFX distortion; power chords E2-E4"),
            T("organ", 3, "enh-019-00", pan=92, volume=80, alt=("sol-019-00", "sp1-049-00"),
              note="rotary rock organ"),
            T("bass", 4, "sol-035-00", volume=102, reverb=5, alt=("con-035-00", "sol-034-00")),
            T("piano", 5, "con-002-00", pan=80, volume=80),
            T("drums", 10, "dsol-017-00", volume=108, reverb=35, alt=("dsol-009-00", "denh-017-00")),
        ),
        ("double the rhythm guitar an octave apart instead of adding more notes",),
    ),
    Palette(
        "metal", "Hard rock / metal", ("metal", "メタル", "hard rock", "ハードロック", "heavy"),
        "120-200 bpm", (
            T("lead guitar", 1, "sp1-112-00", volume=104, reverb=35, alt=("enh-030-01", "sp1-009-00")),
            T("rhythm guitar L", 2, "sp1-106-00", pan=24, volume=95, reverb=10,
              alt=("enh-031-00", "sp1-114-00")),
            T("rhythm guitar R", 3, "sp1-108-00", pan=104, volume=95, reverb=10,
              alt=("enh-031-02",), note="palm-muted chugs"),
            T("bass", 4, "sol-035-00", volume=104, reverb=0, alt=("con-035-00",)),
            T("drums", 10, "denh-017-00", volume=110, reverb=30, alt=("dsol-017-00",),
              note="double kick: keys 35 + 36"),
        ),
    ),
    Palette(
        "jazz_trio", "Jazz piano trio", ("jazz", "ジャズ", "piano trio", "ピアノトリオ", "swing"),
        "100-200 bpm", (
            T("piano", 1, "sol-001-00", volume=96, reverb=40, alt=("con-001-02", "con-001-00")),
            T("bass", 2, "sol-033-00", volume=100, reverb=15, alt=("cla-033-00", "sp1-117-00"),
              note="walking line E1-G3, one note per beat"),
            T("drums", 10, "dsol-033-00", volume=92, reverb=35, alt=("dsol-041-00", "dcon-033-00"),
              note="ride 51 on every beat, pedal hi-hat 44 on 2 and 4"),
        ),
        ("set swing 0.6-0.7", "comp with rootless voicings around C3-C5"),
        swing=0.66,
    ),
    Palette(
        "jazz_combo", "Jazz combo", ("jazz combo", "ジャズコンボ", "bebop", "quintet", "hard bop"),
        "120-220 bpm", (
            T("tenor sax", 1, "sp1-015-00", volume=102, reverb=40, alt=("sol-067-00", "con-067-00"),
              note="MFX tenor; sol-067-00 off channels 1-3"),
            T("trumpet", 4, "sol-057-00", pan=48, volume=98, alt=("sol-060-00", "con-057-00")),
            T("piano", 5, "con-001-00", pan=78, volume=84, alt=("sol-001-00",)),
            T("guitar", 6, "sol-027-00", pan=40, volume=80, alt=("con-027-00",)),
            T("bass", 2, "sol-033-00", volume=100, reverb=15, alt=("cla-033-00",)),
            T("vibraphone", 7, "sol-012-00", pan=90, volume=80, alt=("con-012-00",)),
            T("drums", 10, "dsol-033-00", volume=92, reverb=35, alt=("dsol-041-00",)),
        ),
        ("head in unison or thirds, then trade solos",), swing=0.66,
    ),
    Palette(
        "big_band", "Big band", ("big band", "ビッグバンド", "swing band"), "110-200 bpm", (
            T("sax section", 1, "sp2-040-00", pan=44, volume=96, alt=("con-066-00", "sol-066-00")),
            T("trumpets", 4, "sol-062-00", pan=84, volume=98, alt=("con-062-00", "con-062-01")),
            T("trombones", 5, "sol-058-00", pan=72, volume=92, alt=("con-058-00",)),
            T("solo trumpet", 6, "sol-057-00", volume=100, alt=("sol-060-00",)),
            T("piano", 7, "con-001-00", pan=50, volume=80),
            T("guitar", 8, "con-027-00", pan=38, volume=70, note="four-to-the-bar comping"),
            T("bass", 2, "sol-033-00", volume=100, reverb=15),
            T("drums", 10, "dsol-033-00", volume=96, reverb=35, alt=("dsol-001-00",)),
        ),
        ("write brass in close 4-part voicings; answer saxes with brass stabs",), swing=0.66,
    ),
    Palette(
        "funk", "Funk", ("funk", "ファンク", "soul", "ソウル", "r&b", "disco", "ディスコ"),
        "90-125 bpm", (
            T("clavinet", 1, "enh-008-01", pan=44, volume=88, reverb=15, alt=("con-008-00", "enh-008-00"),
              note="wah clav"),
            T("electric piano", 2, "enh-005-00", pan=84, volume=84, alt=("con-005-01", "sp1-028-00")),
            T("guitar", 3, "enh-029-02", pan=30, volume=84, reverb=15,
              alt=("con-029-01", "con-029-02"), note="16th-note muted scratches"),
            T("bass", 4, "con-038-00", volume=104, reverb=5, alt=("sol-037-00", "con-037-00"),
              note="slap; octave jumps E1-E3"),
            T("brass", 5, "con-062-01", volume=92, alt=("sol-062-00", "con-062-00"),
              note="short stabs"),
            T("drums", 10, "dsol-001-00", volume=106, reverb=20, alt=("dsol-025-00", "dcon-001-00"),
              note="dsol-025-00 Rust Set has the 70s kick"),
        ),
        ("leave space: every part plays a short, syncopated cell",),
    ),
    Palette(
        "bossa_nova", "Bossa nova", ("bossa", "bossa nova", "ボサノバ", "ボサノヴァ", "samba"),
        "110-150 bpm", (
            T("nylon guitar", 1, "enh-025-00", pan=50, volume=96, reverb=40,
              alt=("sol-025-00", "con-025-00")),
            T("melody flute", 4, "sol-074-00", volume=96, reverb=50, alt=("sol-066-00", "con-074-00")),
            T("piano", 5, "con-001-02", pan=80, volume=78, alt=("con-005-00",)),
            T("bass", 2, "sol-033-00", volume=96, reverb=15, alt=("cla-033-00",),
              note="root-fifth, dotted quarter + eighth"),
            T("drums", 10, "dsol-041-00", volume=86, reverb=35, alt=("dsol-033-00",),
              note="rim 37 clave pattern, shaker 82 or closed hat 8ths"),
        ),
    ),
    Palette(
        "latin", "Latin / salsa", ("latin", "salsa", "ラテン", "サルサ", "mambo", "cha-cha"),
        "90-110 bpm (in 2: 180-220)", (
            T("piano", 1, "con-002-00", volume=96, reverb=30, note="montuno in octaves"),
            T("bass", 2, "sol-033-00", volume=100, reverb=10, note="tumbao: anticipate beat 1"),
            T("brass", 4, "sol-062-00", volume=98, alt=("con-062-00",)),
            T("trumpet", 5, "sol-057-00", pan=84, volume=96),
            T("flute", 6, "sol-074-00", pan=44, volume=88),
            T("percussion", 10, "dsol-001-00", volume=100, reverb=25,
              note="congas 62-64, timbales 65-66, cowbell 56, claves 75, guiro 73/74"),
        ),
    ),
    Palette(
        "reggae", "Reggae", ("reggae", "レゲエ", "ska", "スカ", "dub"), "65-90 bpm", (
            T("organ", 1, "enh-017-00", pan=84, volume=78, alt=("con-018-01", "con-017-01"),
              note="bubble on the off-beat 8ths"),
            T("guitar skank", 4, "con-029-00", pan=40, volume=84, reverb=30, alt=("sol-028-00",),
              note="short chords on beats 2 and 4"),
            T("bass", 2, "sol-034-00", volume=108, reverb=5, alt=("con-034-00",),
              note="deep and melodic, leave beat 1 empty"),
            T("piano", 5, "con-001-00", volume=74),
            T("brass", 6, "con-062-01", volume=88),
            T("drums", 10, "dsol-001-00", volume=100, reverb=30, note="one drop: kick + rim 37 on beat 3"),
        ),
    ),
    Palette(
        "blues", "Blues", ("blues", "ブルース", "shuffle"), "70-130 bpm", (
            T("guitar", 1, "sp1-088-00", volume=100, reverb=40, alt=("sol-028-02", "enh-028-02")),
            T("organ", 2, "enh-017-01", pan=86, volume=80, alt=("con-017-03", "sp1-056-00")),
            T("harmonica", 4, "sol-023-00", pan=44, volume=92, alt=("con-023-00",)),
            T("piano", 5, "con-001-00", pan=74, volume=82, alt=("cla-004-00",)),
            T("bass", 6, "con-034-00", volume=100, reverb=10, alt=("sol-033-00",)),
            T("drums", 10, "dsol-009-00", volume=100, reverb=35, alt=("dsol-001-00",)),
        ),
        ("12-bar form, swing 0.6 for a shuffle",), swing=0.6,
    ),
    Palette(
        "gospel", "Gospel", ("gospel", "ゴスペル", "church"), "70-130 bpm", (
            T("organ", 1, "enh-017-01", volume=92, reverb=45, alt=("con-017-03", "sp1-055-00")),
            T("piano", 4, "sol-001-00", pan=50, volume=92),
            T("choir", 5, "sol-053-00", volume=96, reverb=60, alt=("con-053-00", "sol-054-00")),
            T("bass", 2, "sol-034-00", volume=100, reverb=10),
            T("drums", 10, "dsol-001-00", volume=100, reverb=35),
        ),
    ),
    Palette(
        "country", "Country / folk", ("country", "カントリー", "folk", "フォーク", "bluegrass"),
        "90-160 bpm", (
            T("acoustic guitar", 1, "enh-026-00", pan=44, volume=92, alt=("con-026-00", "sol-026-00")),
            T("pedal steel", 4, "sol-027-01", pan=86, volume=84, reverb=50, alt=("con-027-01",)),
            T("fiddle", 5, "sol-111-00", volume=94, alt=("con-111-00",)),
            T("banjo", 6, "sol-106-00", pan=30, volume=82, alt=("con-106-00",)),
            T("piano", 7, "cla-004-00", pan=76, volume=74, note="honky-tonk"),
            T("bass", 2, "con-034-00", volume=100, reverb=10, alt=("sol-033-00",),
              note="root-fifth on beats 1 and 3"),
            T("drums", 10, "dsol-001-00", volume=96, reverb=30, alt=("dsol-041-00",)),
        ),
    ),
    Palette(
        "orchestra", "Symphony orchestra", ("orchestra", "orchestral", "オーケストラ", "クラシック",
                                           "classical", "symphony", "交響曲"),
        "any", (
            T("violins", 1, "sol-049-00", pan=40, volume=96, reverb=65, alt=("sp2-005-00", "con-049-00")),
            T("low strings", 2, "con-049-00", pan=84, volume=92, reverb=65, alt=("sol-050-00",),
              note="violas / cellos / basses, C2-C4"),
            T("pizzicato", 3, "sol-046-00", volume=90, reverb=55, alt=("con-046-00",)),
            T("flute", 4, "sol-074-00", pan=54, volume=88, reverb=60),
            T("oboe", 5, "sol-069-00", pan=60, volume=84, reverb=60, alt=("con-069-00",)),
            T("clarinet", 6, "cla-072-00", pan=70, volume=84, reverb=60),
            T("bassoon", 7, "sol-071-00", pan=76, volume=84, reverb=60),
            T("french horns", 8, "sol-061-00", pan=48, volume=90, reverb=65, alt=("con-061-00",)),
            T("trumpets", 9, "sol-062-00", pan=78, volume=92, reverb=60, alt=("sol-057-00",)),
            T("trombones / tuba", 11, "sol-058-00", pan=88, volume=90, reverb=60, alt=("sol-059-00",)),
            T("timpani", 12, "sol-048-00", volume=100, reverb=60, note="D2-A3"),
            T("harp", 13, "sol-047-00", pan=30, volume=84, reverb=60),
            T("choir", 14, "sol-053-00", volume=86, reverb=70, alt=("sol-054-00",)),
            T("percussion", 10, "dcla-049-00", volume=100, reverb=55,
              note="concert BD 36, snare 38, cymbals 57/59, timpani on keys 41-53"),
        ),
        ("stay inside each instrument's range (get_instrument shows it)",
         "use expression ramps (expr=40>110:4) for crescendos"),
    ),
    Palette(
        "string_quartet", "String quartet", ("string quartet", "弦楽四重奏", "quartet", "chamber"),
        "any", (
            T("violin 1", 1, "sol-041-00", pan=40, volume=100, reverb=55, alt=("sp2-003-00", "con-041-00")),
            T("violin 2", 2, "con-041-00", pan=56, volume=94, reverb=55, alt=("sol-041-00",)),
            T("viola", 3, "sol-042-00", pan=74, volume=94, reverb=55, alt=("con-042-00",)),
            T("cello", 4, "sol-043-00", pan=88, volume=98, reverb=55, alt=("con-043-00",)),
        ),
        ("solo strings: one note at a time per part, legato lines",),
    ),
    Palette(
        "baroque", "Baroque ensemble", ("baroque", "バロック", "harpsichord", "bach", "renaissance"),
        "60-130 bpm", (
            T("harpsichord", 1, "sol-007-00", volume=92, reverb=45, alt=("con-007-00", "enh-007-00")),
            T("strings", 4, "con-049-00", volume=84, reverb=55, alt=("sol-049-00",)),
            T("recorder", 5, "sol-075-00", pan=48, volume=88, alt=("con-075-00",)),
            T("oboe", 6, "sol-069-00", pan=78, volume=84),
            T("cello continuo", 7, "sol-043-00", volume=90, alt=("con-043-00",)),
            T("organ", 8, "con-020-00", volume=74, reverb=65),
        ),
        ("harpsichord has no dynamics: shape phrases with note length",),
    ),
    Palette(
        "cinematic", "Cinematic / epic", ("cinematic", "epic", "film", "trailer", "映画", "サントラ",
                                         "soundtrack", "game", "rpg", "壮大"),
        "60-140 bpm", (
            T("strings", 1, "sp2-005-00", volume=100, reverb=70, alt=("sol-049-00",)),
            T("brass", 2, "sp2-031-00", volume=98, reverb=65, alt=("sol-062-00", "enh-062-00")),
            T("choir", 3, "sp2-018-00", volume=90, reverb=75, alt=("sol-053-00",)),
            T("french horns", 4, "sol-061-00", pan=48, volume=94, reverb=65),
            T("low strings", 5, "con-049-00", volume=96, reverb=60, note="ostinato C2-C3"),
            T("piano", 6, "sol-001-00", volume=84, reverb=60),
            T("timpani", 7, "sol-048-00", volume=104, reverb=60),
            T("taiko", 8, "cla-117-00", volume=108, reverb=55),
            T("pad", 9, "sol-098-00", volume=64, reverb=70, alt=("con-098-00",)),
            T("percussion", 10, "dcla-049-00", volume=104, reverb=55),
        ),
        ("build in layers: low ostinato, then horns, then full strings + choir",),
    ),
    Palette(
        "techno", "Techno / EDM", ("techno", "edm", "テクノ", "trance", "トランス", "electro", "club",
                                   "dance", "ダンス"),
        "124-140 bpm", (
            T("lead", 1, "sp2-065-00", volume=98, reverb=40, alt=("sol-082-00", "con-082-00")),
            T("acid bass", 2, "sp1-127-00", volume=102, reverb=5, alt=("con-039-02", "enh-039-02"),
              note="16th-note lines C1-C3 with slides"),
            T("pad", 3, "enh-096-00", volume=70, reverb=60, alt=("sol-096-00", "sol-090-00")),
            T("chord stab", 4, "con-091-00", pan=80, volume=84, alt=("sol-091-00",)),
            T("sequence", 5, "con-082-04", pan=44, volume=80, reverb=35, alt=("sol-082-04",)),
            T("drums", 10, "denh-025-00", volume=110, reverb=15, alt=("dsol-026-00", "dcon-025-00"),
              note="909: four-on-the-floor kick 36, open hat 46 on the off-beat"),
        ),
    ),
    Palette(
        "house", "House", ("house", "ハウス", "garage", "deep house"), "118-128 bpm", (
            T("organ", 1, "sp1-057-00", pan=80, volume=86, alt=("con-018-01", "enh-018-00")),
            T("piano", 4, "con-002-00", pan=48, volume=92, reverb=35, note="bright house-piano chords"),
            T("bass", 2, "con-040-00", volume=102, reverb=5, alt=("con-039-01", "cla-040-00")),
            T("strings", 5, "con-051-00", volume=72, reverb=55, alt=("sol-051-00",)),
            T("drums", 10, "dsol-026-00", volume=110, reverb=15, alt=("denh-025-00", "dcon-025-00")),
        ),
    ),
    Palette(
        "synthwave", "80s synth pop / synthwave", ("synthwave", "80s", "synth pop", "シンセポップ",
                                                 "シンセウェーブ", "new wave", "eurobeat"),
        "100-130 bpm", (
            T("synth brass", 1, "enh-063-00", volume=96, reverb=40, alt=("con-063-00", "con-063-03")),
            T("synth strings", 2, "enh-051-00", volume=76, reverb=55, alt=("con-051-00", "sol-052-00")),
            T("lead", 3, "enh-082-03", volume=98, reverb=40, alt=("con-082-00", "con-082-03")),
            T("fm electric piano", 4, "con-006-00", pan=78, volume=82, chorus=40),
            T("bass", 5, "sol-039-01", volume=102, reverb=5, alt=("cla-040-00", "con-040-00"),
              note="steady 8ths on the root"),
            T("drums", 10, "dcla-025-00", volume=108, reverb=40, alt=("denh-017-00", "dcla-017-00"),
              note="e-drum toms 41-50 for fills"),
        ),
    ),
    Palette(
        "hiphop", "Hip-hop / lo-fi", ("hiphop", "hip-hop", "hip hop", "ヒップホップ", "lofi", "lo-fi",
                                      "trap", "chill", "チル"),
        "70-95 bpm", (
            T("electric piano", 1, "sp1-024-00", volume=88, reverb=45, alt=("con-005-00", "sol-005-01")),
            T("sub bass", 2, "cla-039-01", volume=106, reverb=0, alt=("con-039-01", "cla-081-02")),
            T("piano", 4, "con-001-02", pan=50, volume=78, reverb=40),
            T("pad", 5, "sol-090-00", volume=58, reverb=55),
            T("drums", 10, "dcla-026-00", volume=108, reverb=10, alt=("dcon-026-00", "dsol-025-00"),
              note="808: kick 36, snare 38 on 2 and 4, 16th closed hats"),
        ),
        ("swing 0.3-0.5 and soft velocities for a laid-back feel",), swing=0.4,
    ),
    Palette(
        "ambient", "Ambient", ("ambient", "アンビエント", "new age", "ニューエイジ", "healing", "癒し",
                               "meditation"),
        "50-90 bpm", (
            T("pad", 1, "sp2-080-00", volume=84, reverb=80, alt=("sol-095-00", "sol-090-00")),
            T("texture", 2, "sp2-106-00", volume=66, reverb=80, alt=("sol-100-00", "sol-098-00")),
            T("bells", 4, "sol-099-00", pan=84, volume=74, reverb=75, alt=("sol-089-00",)),
            T("piano", 5, "sol-001-02", pan=50, volume=80, reverb=70),
            T("low drone", 6, "sol-090-01", volume=64, reverb=60),
        ),
        ("long notes, wide voicings, few events; let the reverb do the work",),
    ),
    Palette(
        "japanese", "Japanese traditional", ("japanese", "和風", "和楽器", "邦楽", "wafu", "japan",
                                           "koto", "和"),
        "60-120 bpm", (
            T("koto", 1, "sol-108-00", pan=48, volume=98, reverb=50, alt=("sp2-074-00", "con-108-00")),
            T("shakuhachi", 2, "sol-078-00", volume=96, reverb=60, alt=("enh-078-00", "con-078-00")),
            T("shamisen", 3, "sol-107-00", pan=84, volume=92, reverb=40, alt=("con-107-00",)),
            T("taiko", 4, "cla-117-00", volume=108, reverb=50),
            T("strings", 5, "sol-050-00", volume=64, reverb=60),
        ),
        ("pentatonic scales: in-sen D Eb G A C, or yo D E G A B",),
    ),
    Palette(
        "celtic", "Celtic / Irish", ("celtic", "irish", "ケルト", "アイリッシュ", "folk dance"),
        "90-180 bpm", (
            T("fiddle", 1, "sol-111-00", volume=98, reverb=45, alt=("enh-111-00", "con-111-00")),
            T("tin whistle", 4, "sol-079-00", pan=48, volume=92, reverb=50, alt=("sol-075-00",)),
            T("bagpipe", 5, "sol-110-00", pan=80, volume=84, alt=("con-110-00",)),
            T("harp", 6, "sol-047-00", pan=34, volume=86, reverb=55),
            T("accordion", 7, "sol-022-00", pan=88, volume=78),
            T("acoustic guitar", 8, "con-026-00", volume=80),
            T("bodhran", 10, "dsol-001-00", volume=92, reverb=30, note="use low toms 41/43/45"),
        ),
        ("jigs are 6/8, reels 4/4 in running 8ths; add grace notes",),
    ),
    Palette(
        "chiptune", "Chiptune / 8-bit", ("chiptune", "8bit", "8-bit", "チップチューン", "ファミコン",
                                         "retro game", "ピコピコ"),
        "110-180 bpm", (
            T("pulse lead", 1, "cla-081-00", volume=96, reverb=0, alt=("cla-081-01", "con-081-00")),
            T("pulse harmony", 2, "cla-081-01", pan=84, volume=80, reverb=0, note="fast arpeggios"),
            T("triangle bass", 3, "cla-081-02", volume=100, reverb=0, note="sine as the triangle channel"),
            T("noise drums", 10, "dcla-026-00", volume=96, reverb=0, alt=("dcla-025-00",)),
        ),
        ("no reverb, at most 3 melodic voices, 16th-note arpeggios instead of chords",),
    ),
    Palette(
        "city_pop", "City pop / fusion", ("city pop", "シティポップ", "fusion", "フュージョン", "aor"),
        "95-125 bpm", (
            T("fm electric piano", 1, "enh-006-00", volume=88, reverb=40, alt=("con-006-00", "sol-006-00")),
            T("slap bass", 2, "enh-038-00", volume=102, reverb=5, alt=("con-037-00", "sol-034-00")),
            T("clean guitar", 3, "enh-028-01", pan=34, volume=84, alt=("sol-028-01", "con-029-01"),
              note="chorused 16th-note cutting"),
            T("alto sax", 4, "sol-066-00", volume=100, reverb=50, alt=("con-066-00",)),
            T("brass", 5, "con-062-01", pan=86, volume=90),
            T("strings", 6, "sol-049-00", volume=70, reverb=60),
            T("synth lead", 7, "cla-082-00", volume=88, alt=("con-082-00",)),
            T("drums", 10, "dsol-001-00", volume=106, reverb=30, alt=("dsol-009-00",)),
        ),
    ),
    Palette(
        "music_box", "Music box / lullaby", ("music box", "オルゴール", "lullaby", "子守唄", "cute",
                                            "かわいい", "toy"),
        "60-110 bpm", (
            T("music box", 1, "sol-011-00", volume=100, reverb=55, alt=("con-011-00", "enh-011-00")),
            T("celesta", 4, "sol-009-00", pan=84, volume=84, reverb=55),
            T("glockenspiel", 5, "sol-010-00", pan=44, volume=80, reverb=55),
            T("strings", 6, "sol-050-00", volume=58, reverb=65),
        ),
    ),
    Palette(
        "march", "March / brass band", ("march", "マーチ", "行進曲", "brass band", "吹奏楽", "wind band"),
        "108-126 bpm", (
            T("trumpets", 1, "sol-062-00", pan=80, volume=100, alt=("con-057-00",)),
            T("trombones", 2, "sol-058-00", pan=92, volume=94),
            T("french horns", 3, "sol-061-00", pan=44, volume=90, note="off-beat chords"),
            T("tuba", 4, "sol-059-00", volume=100, note="bass on beats 1 and 2"),
            T("piccolo", 5, "sol-073-00", pan=50, volume=86),
            T("clarinets", 6, "cla-072-00", pan=36, volume=86),
            T("glockenspiel", 7, "sol-010-00", volume=80),
            T("percussion", 10, "dcla-049-00", volume=104, reverb=45,
              note="snare 38 rolls, bass drum 36, cymbals 59"),
        ),
    ),
)

_BY_KEY = {p.key: p for p in PALETTES}


def styles() -> list[dict]:
    return [{"style": p.key, "title": p.title, "tempo": p.tempo,
             "tracks": len(p.tracks)} for p in PALETTES]


def find(style: str, exact: bool = False) -> Palette | None:
    """Match a style name (key, title, alias; English or Japanese). Unless
    ``exact`` is set, substrings match too ('lofi hiphop beat' -> hiphop)."""
    s = (style or "").strip().lower().replace("_", " ")
    if not s:
        return None
    for p in PALETTES:
        if s in (p.key.replace("_", " "), p.title.lower()) or s in p.aliases:
            return p
    if exact:
        return None
    for p in PALETTES:  # substring either way, longest alias first
        for a in sorted((p.key.replace("_", " "), p.title.lower()) + p.aliases,
                        key=len, reverse=True):
            if len(a) >= 2 and (a in s or (len(s) >= 3 and s in a)):
                return p
    return None


def describe(p: Palette, db) -> dict:
    """Palette as plain data with tone names resolved from the dictionary."""
    def label(iid: str) -> dict:
        e = db.get(iid)
        out = {"id": iid, "name": e["name"].strip(), "map": e["map_name"]}
        if e.get("mfx"):
            out["mfx"] = True
        return out

    tracks = []
    for t in p.tracks:
        tone = label(t.instrument_id)
        row = {"role": t.role, "channel": t.channel, "instrument_id": tone.pop("id"),
               **tone, "volume": t.volume, "pan": t.pan, "reverb": t.reverb}
        if t.chorus:
            row["chorus"] = t.chorus
        if t.alt:
            row["alt"] = [label(a) for a in t.alt]
        if t.note:
            row["note"] = t.note
        tracks.append(row)
    out = {"style": p.key, "title": p.title, "tempo": p.tempo, "tracks": tracks}
    if p.swing:
        out["swing"] = p.swing
    if p.tips:
        out["tips"] = list(p.tips)
    out["usage"] = ("copy channel / instrument_id / volume / pan / reverb into the "
                    "tracks of play_song; mfx tones must stay on channels 1-3")
    return out


def validate(db) -> list[str]:
    """Consistency check used by the test-suite; returns a list of problems."""
    problems = []
    for p in PALETTES:
        seen: set[int] = set()
        mfx = 0
        for t in p.tracks:
            if t.channel in seen:
                problems.append(f"{p.key}: channel {t.channel} used twice")
            seen.add(t.channel)
            for iid in (t.instrument_id,) + t.alt:
                try:
                    e = db.get(iid)
                except (KeyError, ValueError):
                    problems.append(f"{p.key}/{t.role}: unknown tone {iid}")
                    continue
                if e.get("same_as"):
                    problems.append(f"{p.key}/{t.role}: {iid} duplicates {e['same_as']}")
                if (e["kind"] == "drum") != (t.channel == 10):
                    problems.append(f"{p.key}/{t.role}: {iid} drum/channel mismatch")
            try:
                if db.get(t.instrument_id).get("mfx"):
                    mfx += 1
                    if t.channel > 3:
                        problems.append(f"{p.key}/{t.role}: MFX tone on channel {t.channel}")
            except (KeyError, ValueError):
                pass
        if mfx > 3:
            problems.append(f"{p.key}: {mfx} MFX tones (max 3)")
    return problems
