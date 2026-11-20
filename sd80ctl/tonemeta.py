"""Tone metadata: make terse Roland patch names choosable by an LLM.

The official lists only give 12-character names ("Barely Bari", "96 Year",
"Perky Spin"). This module derives, for every tone:

  is        what the tone actually is (GM2 slot name, or a hand-written
            description for the Special sets)
  category  one of the 16 GM families - also for Special 1/2, which the
            official list leaves unclassified
  tags      searchable descriptors decoded from the name (stereo, rotary,
            jupiter, wurlitzer, distortion, ...)
  range     typical playable range [low, high] as MIDI notes (C4 = 60)
  mfx       True when the tone was designed around a multi-effect
  guess     True when the description is only inferred from the name

Sources: SD-80 Owner's Manual (sound-set descriptions, MFX routing) and the
GM2 names in Roland's Cakewalk .INS file. Descriptions marked ``guess`` are
inferred from the patch name alone - audition them before relying on them.
"""

from __future__ import annotations

import re

SCHEMA_VERSION = 2

# ---------------------------------------------------------------- sound sets

MAP_INFO = {
    "cla": {
        "name": "Classical", "msb": 96, "mfx": False,
        "character": "Basic set that blends into an ensemble; the GM2-compatible voicing.",
        "best_for": "backing parts and dense arrangements",
    },
    "con": {
        "name": "Contemporary", "msb": 97, "mfx": False,
        "character": "Emphasises the realism of each instrument; many velocity-switched tones.",
        "best_for": "exposed acoustic parts, expressive accompaniment",
    },
    "sol": {
        "name": "Solo", "msb": 98, "mfx": False,
        "character": "Made to stand out: spacious stereo samples (St.) and solo "
                     "instruments with vibrato (vib).",
        "best_for": "melody / featured instrument, solo piano",
    },
    "enh": {
        "name": "Enhanced", "msb": 99, "mfx": True,
        "character": "Designed together with a multi-effect (distortion guitar, rotary "
                     "organ, phaser EP) or EQ'd for a clear top end.",
        "best_for": "hero sounds on channels 1-3 (the MFX parts)",
    },
    "sp1": {
        "name": "Special 1", "msb": 80, "mfx": True,
        "character": "Best-of Enhanced plus SD-80 originals: pianos, electric pianos, "
                     "organs, guitars, basses. Mostly MFX-based. Native mode only.",
        "best_for": "hero keyboards / guitars / basses on channels 1-3",
    },
    "sp2": {
        "name": "Special 2", "msb": 81, "mfx": True,
        "character": "Best-of Enhanced plus SD-80 originals: strings, choirs, brass, "
                     "winds, synth leads / pads / FX, ethnic. Mostly MFX-based. "
                     "Native mode only.",
        "best_for": "hero orchestral / synth sounds on channels 1-3",
    },
}

DRUM_MAP_INFO = {
    "dcla": {"name": "Classical", "msb": 104, "character": "standard kits"},
    "dcon": {"name": "Contemporary", "msb": 105, "character": "second-generation samples"},
    "dsol": {"name": "Solo", "msb": 106, "character": "stereo-sampled kits (St.)"},
    "denh": {"name": "Enhanced", "msb": 107,
             "character": "kits with ambience / gate processing (Amb.)"},
}

CATEGORIES = [
    "Piano", "Chromatic Percussion", "Organ", "Guitar", "Bass", "Strings",
    "Ensemble", "Brass", "Reed", "Pipe", "Synth Lead", "Synth Pad",
    "Synth Effects", "Ethnic", "Percussive", "Sound Effects", "Drum Kit",
]

CATEGORY_HINT = {
    "Piano": "acoustic & electric pianos, harpsichord, clavinet",
    "Chromatic Percussion": "celesta, glockenspiel, vibraphone, marimba, bells",
    "Organ": "drawbar / rock / church organs, accordion, harmonica",
    "Guitar": "nylon, steel, jazz, clean, muted, overdrive, distortion",
    "Bass": "acoustic, fingered, picked, fretless, slap, synth bass",
    "Strings": "solo violin / viola / cello / contrabass, pizzicato, harp, timpani",
    "Ensemble": "string sections, synth strings, choirs, orchestra hits",
    "Brass": "trumpet, trombone, tuba, horns, brass sections, synth brass",
    "Reed": "saxophones, oboe, english horn, bassoon, clarinet",
    "Pipe": "piccolo, flute, recorder, pan flute, shakuhachi, ocarina",
    "Synth Lead": "square / saw / sine leads and other monophonic-style synths",
    "Synth Pad": "warm, sweep, halo, choir and glass pads",
    "Synth Effects": "rain, soundtrack, crystal, atmosphere, echo textures",
    "Ethnic": "sitar, banjo, shamisen, koto, kalimba, bagpipe, fiddle",
    "Percussive": "tinkle bell, agogo, steel drums, woodblock, taiko, synth drum",
    "Sound Effects": "noises, nature, animals, machines (pitch = variation)",
    "Drum Kit": "drum sets - one drum sound per key",
}

# how to write a convincing part for each family (shown by get_instrument)
CATEGORY_TIPS = {
    "Piano": "Left hand C2-C4, right hand C4-C6. Use ped=on / ped=off and "
             "velocities 55-105 for dynamics; electric pianos like 2-4 note voicings.",
    "Chromatic Percussion": "Notes decay on their own: write short values and repeat "
                            "notes instead of holding them.",
    "Organ": "No velocity dynamics and no decay: notes sound until released. Shape "
             "phrases with note length and expr= swells.",
    "Guitar": "Chords of 3-6 notes within E2-E5; strum by starting each note about "
              "0.03 beat after the previous one. Single-note lines sit in C3-C6.",
    "Bass": "One note at a time, mostly E1-G3, locked to the kick drum. "
            "Velocity 90-110; slap tones want short notes and octave jumps.",
    "Strings": "Solo string: one note at a time, legato lines. Tones ending in "
               "'vib' have vibrato sampled in - good for long notes.",
    "Ensemble": "Sustained chords or lines. Slow-attack tones speak late: start "
                "them a little early. Use expr=40>110:4 for crescendos.",
    "Brass": "Players breathe: leave rests. Stabs = short notes (gate 0.5) at high "
             "velocity; sections sound best in close 3-4 part voicings.",
    "Reed": "Monophonic melody with breathing rests. Velocity changes the tone "
            "(Contemporary / Solo tones are velocity-switched).",
    "Pipe": "Monophonic melody with breathing rests; soft attacks, avoid fast "
            "repeated notes.",
    "Synth Lead": "Monophonic melody around C4-C6; bend= and mod= add expression.",
    "Synth Pad": "Long chords of 3-4 notes that change slowly; keep the volume "
                 "low (60-80) so the pad sits behind everything else.",
    "Synth Effects": "Textures: a few long notes; the pitch changes the character.",
    "Ethnic": "Plucked tones decay quickly: use repeated notes, grace notes and "
              "pentatonic scales.",
    "Percussive": "Pitched percussion: short hits, the pitch sets the tuning.",
    "Sound Effects": "Play one long note (C4); other pitches change the playback speed.",
    "Drum Kit": "Use the drum grid. Standard keys: kick 36, snare 38, closed hat 42, "
                "open hat 46, crash 49, ride 51, toms 41-50. Accents (X) and soft "
                "hits (o) make the groove.",
}

# ---------------------------------------------------------------- names

_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_ALNUM = re.compile(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])")


def name_tokens(name: str) -> list[str]:
    """'Syn.Strings1' -> ['syn','strings','1'];  'OBSquareLead' -> ['ob','square','lead']."""
    s = _CAMEL.sub(" ", name or "")
    s = _ALNUM.sub(" ", s)
    return [t for t in re.split(r"[^A-Za-z0-9]+", s.lower()) if t]


# abbreviation -> plain words (added to the search index next to the name)
ABBREVIATIONS = {
    "st": "stereo", "enh": "enhanced", "pf": "piano", "ep": "electric piano",
    "gt": "guitar", "bs": "bass", "tp": "trumpet", "bone": "trombone",
    "vln": "violin", "cb": "contrabass", "str": "strings", "brs": "brass",
    "bras": "brass", "org": "organ", "hps": "harpsichord", "harpsi": "harpsichord",
    "harpsichd": "harpsichord", "acc": "accordion", "sop": "soprano",
    "bari": "baritone", "bariton": "baritone", "fr": "french", "orc": "orchestra",
    "orch": "orchestra", "orchestr": "orchestra", "vox": "voice", "syn": "synth",
    "sq": "square", "sect": "section", "shaku": "shakuhachi", "pizz": "pizzicato",
    "trem": "tremolo", "trm": "tremolo", "tremo": "tremolo", "harm": "harmonics",
    "aco": "acoustic", "ac": "acoustic", "elec": "electric", "amb": "ambience",
    "ld": "lead", "jz": "jazz", "cho": "chorus", "dly": "delay", "flg": "flanger",
    "flang": "flanger", "flanging": "flanger", "od": "overdrive",
    "dist": "distortion", "vib": "vibrato", "ens": "ensemble", "perc": "percussive",
    "oct": "octave", "sm": "small", "atk": "attack", "atack": "attack",
    "brite": "bright", "br": "bright", "mg": "moog", "jp": "jupiter",
    "ob": "oberheim", "tc": "telecaster", "ov": "ovation", "wurly": "wurlitzer",
    "wurlie": "wurlitzer", "whirly": "wurlitzer", "tynes": "rhodes",
    "dyno": "rhodes", "tron": "mellotron", "spin": "rotary",
    "frtless": "fretless", "fretles": "fretless", "uprit": "upright",
    "glocken": "glockenspiel", "vibra": "vibraphone", "tubula": "tubular",
    "tubular": "tubular bells", "xylophon": "xylophone", "bandneon": "bandoneon",
    "hamming": "humming", "atmos": "atmosphere", "seqence": "sequence",
    "rythm": "rhythm", "hawaian": "hawaiian", "cathdr": "cathedral",
    "muset": "musette", "clav": "clavinet", "clavi": "clavinet",
    "honky": "honky-tonk", "sax": "saxophone", "bone2": "trombone",
    "strat": "stratocaster", "gut": "nylon", "pro": "prophet",
    "mutedtp": "muted trumpet", "sn": "snare", "cym": "cymbal", "ana": "analog",
    "syn.": "synth", "calliope": "calliope", "koto": "koto",
}

# (regex on the raw name, tag). Order matters only for readability.
_TAG_RULES: list[tuple[re.Pattern, str]] = [(re.compile(p), t) for p, t in [
    # sampling / layering
    (r"^St\.", "stereo"),
    (r"(?<![A-Za-z])vib$", "vibrato"),
    (r"&|\+|[Ll]ayer|Stack|Multi|Triple", "layered"),
    (r"Oct\.?|Octrv|Coupl", "octave"),
    (r"Detuned", "detuned"),
    (r"\bSlow|Draggin", "slow-attack"),
    (r"Perc\.", "percussive"),
    # effects (mostly Enhanced / Special)
    (r"Spin|Rotary", "rotary"),
    (r"Phas|Rhase", "phaser"),
    (r"Flang|FLG", "flanger"),
    (r"Cho\.|Chorus|Space-D", "chorus"),
    (r"Delay|DLY|Dly\.|Echo|DL |D\.L\.A", "delay"),
    (r"Wah", "wah"),
    (r"Trem[\.&o]|Trm\.|Tremolo", "tremolo"),
    (r"Dist|Fuzz|Scream Drive|& Metal|Shout|Assalt", "distortion"),
    (r"Drive|\bOD\b|Overdrive|Crunch|Dirty|Amped", "overdrive"),
    (r"Comp(?![a-z])", "compressed"),
    (r"Amb\.|Ambient|Atmos", "ambient"),
    (r"3D", "3d"),
    (r"\bPan\b(?! ?Flute)|Panning|Travln|Circular", "auto-pan"),
    (r"\bRev\b|Reverse", "reverse"),
    (r"\bRing\b", "ring-mod"),
    (r"Feedb|FeedB", "feedback"),
    (r"Vowel|Folmant|Formant|Vocoder", "formant"),
    # timbre
    (r"Brite|Bright|\bBr\.", "bright"),
    (r"Dark|Moody|Mistery", "dark"),
    (r"Warm", "warm"),
    (r"Mild|Soft|Sweet|Mellow", "soft"),
    (r"Fat|Beef|Big|Rich", "fat"),
    (r"Hard|Atk|Atack|Attack|Rock|Power|Heavy|Loud", "hard"),
    (r"Mute", "muted"),
    (r"Breath|Blow|Barely", "breathy"),
    (r"Clean", "clean"),
    (r"Solo|Lead|\bLd\.", "lead"),
    # heritage
    (r"JP|Jp", "jupiter"),
    (r"MG", "moog"),
    (r"\bOB", "oberheim"),
    (r"P5|\bPro\b", "prophet"),
    (r"\bCS\b", "cs80"),
    (r"2600", "arp2600"),
    (r"101|SH-2", "sh-synth"),
    (r"303", "tb303"),
    (r"808", "808"),
    (r"Tron\b", "mellotron"),
    (r"FM", "fm"),
    (r"\bSA\b", "sa-digital"),
    (r"Rhodes|Dyno|Stage 73|Tynes", "rhodes"),
    (r"Wurl|Whirly", "wurlitzer"),
    (r"\bTC\b", "telecaster"),
    (r"Strat", "stratocaster"),
    (r"335", "semi-hollow"),
    (r"\bOV", "ovation"),
    # genre / era
    (r"Jazz|\bJz", "jazz"),
    (r"Rock", "rock"),
    (r"Funk|Slap|Clav", "funk"),
    (r"Gospel", "gospel"),
    (r"Blues|Boogie", "blues"),
    (r"Country|Banjo|Fiddle|Pedal Steel", "country"),
    (r"Techno|Dance|Rave|Acid|Klubb|Euro Hit", "dance"),
    (r"Orch|Concert|Symphony|Chamber|Overture|Vienna", "orchestral"),
    (r"60'|60s|Old|Vintage|Tape|Legend", "vintage"),
    (r"80'|80s", "80s"),
    (r"Church|Cathdr|Pipe Organ|Choir", "sacred"),
    (r"Taiko|Koto|Shamisen|Shaku|Fuji|Rising Sun|Green Tea", "japanese"),
]]

# GM-slot tags: what an LLM is likely to type that the name does not contain
_SLOT_TAGS = {
    range(1, 5): ["acoustic piano", "grand"],
    range(5, 7): ["electric piano", "ep"],
    range(17, 20): ["hammond", "drawbar", "tonewheel"],
    range(20, 21): ["pipe organ"],
    range(25, 27): ["acoustic guitar"],
    range(27, 33): ["electric guitar"],
    range(33, 34): ["upright bass", "double bass", "wood bass"],
    range(34, 39): ["electric bass"],
    range(39, 41): ["synth bass"],
    range(41, 45): ["solo strings"],
    range(49, 51): ["string section", "string ensemble"],
    range(51, 53): ["synth strings"],
    range(53, 56): ["choir", "voices"],
    range(57, 62): ["solo brass"],
    range(62, 63): ["brass section", "horn section"],
    range(63, 65): ["synth brass"],
    range(65, 69): ["saxophone"],
    range(69, 73): ["woodwind"],
    range(73, 81): ["woodwind", "flute family"],
    range(81, 89): ["synth lead"],
    range(89, 97): ["synth pad"],
    range(105, 113): ["world", "folk"],
    range(105, 106): ["indian"],
    range(112, 113): ["indian"],
    range(110, 112): ["celtic"],
}

_SUFFIX_NOTES = [
    ("(wide)", "wide"), ("(dark)", "dark"), ("(octave mix)", "octave"),
    ("key off", "key-off noise"), ("slow attack", "slow-attack"),
    ("velocity mix", "velocity-switch"), ("velo-sw", "velocity-switch"),
    ("detuned", "detuned"), ("warm", "warm"), ("power", "hard"),
]

# ---------------------------------------------------------------- ranges

# typical sounding range per GM program number (1-128), MIDI notes, C4 = 60
_RANGE_BY_PC: list[tuple[int, int, int, int]] = [
    (1, 6, 21, 108), (7, 7, 29, 89), (8, 8, 36, 96),
    (9, 9, 60, 108), (10, 10, 72, 108), (11, 11, 60, 96), (12, 12, 53, 89),
    (13, 13, 36, 96), (14, 14, 65, 108), (15, 15, 48, 84), (16, 16, 48, 84),
    (17, 19, 36, 96), (20, 20, 24, 96), (21, 21, 36, 96), (22, 22, 53, 93),
    (23, 23, 60, 96), (24, 24, 48, 93),
    (25, 25, 40, 84), (26, 26, 40, 86), (27, 31, 40, 88), (32, 32, 52, 96),
    (33, 33, 28, 55), (34, 38, 28, 60), (39, 40, 24, 60),
    (41, 41, 55, 103), (42, 42, 48, 88), (43, 43, 36, 81), (44, 44, 28, 60),
    (45, 46, 36, 96), (47, 47, 24, 103), (48, 48, 36, 57),
    (49, 52, 28, 96), (53, 55, 43, 84), (56, 56, 48, 72),
    (57, 57, 52, 84), (58, 58, 40, 77), (59, 59, 26, 60), (60, 60, 52, 84),
    (61, 61, 35, 77), (62, 64, 36, 84),
    (65, 65, 56, 88), (66, 66, 49, 80), (67, 67, 44, 76), (68, 68, 36, 69),
    (69, 69, 58, 91), (70, 70, 52, 81), (71, 71, 34, 72), (72, 72, 50, 91),
    (73, 73, 74, 108), (74, 76, 60, 96), (77, 77, 60, 84), (78, 78, 55, 84),
    (79, 79, 72, 96), (80, 80, 60, 89),
    (81, 104, 36, 96),
    (105, 106, 48, 84), (107, 107, 50, 86), (108, 108, 43, 84), (109, 109, 48, 84),
    (110, 110, 48, 82), (111, 111, 55, 96), (112, 112, 60, 84),
    (113, 113, 72, 108), (114, 114, 60, 84), (115, 115, 52, 88), (116, 116, 60, 84),
    (117, 119, 36, 72), (120, 120, 48, 72),
]

_RANGE_BY_CATEGORY = {
    "Piano": (21, 108), "Chromatic Percussion": (48, 96), "Organ": (36, 96),
    "Guitar": (40, 88), "Bass": (28, 60), "Strings": (36, 96), "Ensemble": (36, 96),
    "Brass": (36, 84), "Reed": (44, 88), "Pipe": (60, 96), "Synth Lead": (36, 96),
    "Synth Pad": (36, 96), "Synth Effects": (36, 96), "Ethnic": (48, 84),
    "Percussive": (36, 84),
}

_NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def note_name(n: int) -> str:
    """MIDI note number -> name with the Roland convention C4 = 60."""
    return f"{_NOTE_NAMES[n % 12]}{n // 12 - 1}"


def range_text(rng: list[int] | None) -> str | None:
    return f"{note_name(rng[0])}-{note_name(rng[1])}" if rng else None


def _range_for_pc(pc: int) -> list[int] | None:
    for lo_pc, hi_pc, lo, hi in _RANGE_BY_PC:
        if lo_pc <= pc <= hi_pc:
            return [lo, hi]
    return None


# ---------------------------------------------------------------- GM categories

_PC_CATEGORIES = [
    (8, "Piano"), (16, "Chromatic Percussion"), (24, "Organ"), (32, "Guitar"),
    (40, "Bass"), (48, "Strings"), (56, "Ensemble"), (64, "Brass"),
    (72, "Reed"), (80, "Pipe"), (88, "Synth Lead"), (96, "Synth Pad"),
    (104, "Synth Effects"), (112, "Ethnic"), (120, "Percussive"), (128, "Sound Effects"),
]


def category_for_pc(pc: int) -> str:
    for upper, cat in _PC_CATEGORIES:
        if pc <= upper:
            return cat
    return "Sound Effects"


# ---------------------------------------------------------------- Special sets
# Hand-classified from the official Special Set list. A trailing "?" marks a
# description that is only a guess from the patch name.

_SPECIAL: dict[str, dict[int, tuple[str, str]]] = {
    "sp1": {
        1: ("Synth Pad", "synth pad with long delay"),
        2: ("Synth Pad", "animated saw-wave synth pad"),
        3: ("Synth Effects", "extreme evolving synth texture?"),
        4: ("Synth Pad", "atmospheric string pad"),
        5: ("Synth Effects", "original synth texture?"),
        6: ("Synth Pad", "mysterious dark pad"),
        7: ("Ethnic", "Eastern-European folk flavoured tone?"),
        8: ("Piano", "harpsichord layered with strings"),
        9: ("Guitar", "screaming distorted lead guitar"),
        10: ("Guitar", "clean electric guitar with chorus"),
        11: ("Guitar", "mid-boosted overdriven lead guitar"),
        12: ("Guitar", "electric guitar with vibe-style modulation"),
        13: ("Brass", "brass section in cluster voicing"),
        14: ("Brass", "mariachi-style trumpet"),
        15: ("Reed", "New York jazz tenor sax"),
        16: ("Reed", "jazz-club flavoured solo tone?"),
        17: ("Reed", "moody soft alto sax"),
        18: ("Ethnic", "Japanese-flavoured tone?"),
        20: ("Piano", "acoustic piano layered with strings"),
        21: ("Piano", "acoustic piano layered with a warm voice pad"),
        24: ("Piano", "ambient electric piano"),
        26: ("Piano", "Dyno Rhodes electric piano with wah"),
        27: ("Piano", "electric piano through a vowel filter"),
        30: ("Piano", "Wurlitzer electric piano through an amp"),
        31: ("Piano", "overdriven dirty Wurlitzer electric piano"),
        32: ("Piano", "electric piano with phaser and flanger"),
        33: ("Piano", "distorted Wurlitzer electric piano"),
        34: ("Piano", "cross-modulated metallic electric piano"),
        35: ("Piano", "layered electric piano?"),
        36: ("Piano", "Rhodes electric piano variant?"),
        37: ("Piano", "FM (DX-style) electric piano"),
        41: ("Chromatic Percussion", "vibraphone + marimba layer"),
        42: ("Chromatic Percussion", "FM layered bell / keys tone?"),
        43: ("Chromatic Percussion", "vibraphone layered with flute?"),
        44: ("Chromatic Percussion", "chime bells"),
        45: ("Organ", "big rotary-speaker drawbar organ"),
        46: ("Organ", "rotary-speaker drawbar organ"),
        49: ("Organ", "hard-rock overdriven rotary organ"),
        50: ("Organ", "ringing drawbar organ"),
        51: ("Organ", "60s combo lead organ"),
        52: ("Organ", "distorted lead organ"),
        53: ("Organ", "aggressive distorted organ"),
        56: ("Organ", "boogie / blues drawbar organ"),
        57: ("Organ", "club / house dance organ"),
        59: ("Organ", "church organ in a stone hall"),
        60: ("Organ", "organ layered with strings"),
        61: ("Organ", "cathedral pipe organ"),
        64: ("Guitar", "acoustic guitar layered with strings"),
        65: ("Guitar", "electro-acoustic nylon guitar"),
        66: ("Guitar", "nylon guitar with chorus"),
        68: ("Guitar", "compressed steel-string acoustic guitar"),
        69: ("Guitar", "electro-acoustic steel-string guitar"),
        70: ("Guitar", "hard-picked steel-string acoustic guitar"),
        73: ("Guitar", "steel-string acoustic guitar with wah"),
        74: ("Guitar", "soft steel-string acoustic guitar"),
        80: ("Guitar", "fat clean electric guitar"),
        81: ("Guitar", "clean electric guitar with spatial chorus"),
        82: ("Guitar", "lead guitar with whammy pitch shift"),
        83: ("Guitar", "clean electric guitar with tremolo and chorus"),
        84: ("Guitar", "electric guitar with long delay"),
        85: ("Guitar", "compressed guitar with feedback"),
        86: ("Guitar", "muted electric guitar with chasing delay"),
        88: ("Guitar", "vintage blues guitar, lightly overdriven"),
        90: ("Guitar", "overdriven semi-hollow guitar"),
        91: ("Guitar", "small-amp overdrive guitar"),
        92: ("Guitar", "country slide guitar"),
        93: ("Guitar", "compressed semi-hollow guitar"),
        95: ("Guitar", "mild overdriven lead guitar"),
        96: ("Guitar", "crunch rhythm guitar"),
        97: ("Guitar", "electric guitar with auto-wah"),
        98: ("Guitar", "formant-filtered electric guitar"),
        99: ("Guitar", "fuzz guitar"),
        100: ("Guitar", "electric guitar with mono phaser"),
        101: ("Guitar", "two-layer electric guitar"),
        102: ("Guitar", "distortion guitar with mono delay"),
        103: ("Guitar", "electric guitar with step flanger"),
        104: ("Guitar", "fuzz semi-hollow guitar"),
        105: ("Guitar", "overdriven funk rhythm guitar"),
        106: ("Guitar", "loud heavy-metal distortion guitar"),
        108: ("Guitar", "palm-muted power distortion guitar"),
        110: ("Guitar", "combo-amp overdrive guitar"),
        111: ("Guitar", "ring-modulated guitar"),
        112: ("Guitar", "screaming overdrive lead guitar"),
        113: ("Guitar", "pinch-harmonic lead guitar with wah"),
        114: ("Guitar", "power distortion guitar"),
        115: ("Guitar", "three-layer guitar"),
        116: ("Guitar", "reversed guitar harmonics"),
        117: ("Bass", "driving upright (acoustic) bass"),
        121: ("Bass", "fingered electric bass with octaver"),
        123: ("Bass", "distorted electric bass"),
        124: ("Bass", "solo fretless bass"),
        125: ("Bass", "slap bass with wah"),
        126: ("Bass", "squelchy envelope-filter bass"),
        127: ("Bass", "TB-303 acid synth bass with 3D effect"),
    },
    "sp2": {
        1: ("Bass", "breathy blown synth bass?"),
        3: ("Strings", "solo violin"),
        5: ("Ensemble", "full orchestral string section"),
        8: ("Ensemble", "intimate small string section"),
        9: ("Ensemble", "strings + brass orchestra"),
        12: ("Ensemble", "chamber string players"),
        13: ("Ensemble", "orchestral ensemble?"),
        14: ("Ensemble", "Mellotron-style tape strings"),
        17: ("Ensemble", "sci-fi synth choir"),
        20: ("Ensemble", "Mellotron choir"),
        21: ("Ensemble", "rhythmic vocal texture?"),
        22: ("Ensemble", "choir layered with brass"),
        23: ("Ensemble", "voice-like keyboard tone"),
        24: ("Ensemble", "80s sampler-style tone?"),
        25: ("Ensemble", "spectral synth voice pad"),
        26: ("Ensemble", "formant synth voice"),
        27: ("Ensemble", "vocoder-like synth voice"),
        30: ("Brass", "concert French horn section"),
        31: ("Brass", "orchestral brass section"),
        32: ("Brass", "loose jazz brass?"),
        33: ("Brass", "multi-layer brass section"),
        36: ("Brass", "slow dragging brass swell"),
        40: ("Reed", "saxophone section"),
        41: ("Reed", "romantic reed ensemble?"),
        42: ("Reed", "marching-band winds?"),
        46: ("Pipe", "Mellotron flutes"),
        47: ("Pipe", "flute + clarinet layer"),
        48: ("Reed", "orchestral woodwind section"),
        51: ("Ensemble", "velocity-dynamic full orchestra"),
        52: ("Ethnic", "Celtic folk ensemble"),
        53: ("Ensemble", "early-music (renaissance) ensemble"),
        54: ("Reed", "symphonic woodwind section"),
        55: ("Reed", "Viennese woodwind ensemble"),
        56: ("Reed", "stage woodwind ensemble"),
        57: ("Pipe", "flute with tremolo"),
        58: ("Reed", "supporting woodwind section"),
        59: ("Ethnic", "fiddle + oboe folk layer"),
        60: ("Synth Lead", "monophonic blues lead?"),
        61: ("Pipe", "auto-panning flutes"),
        62: ("Synth Lead", "distorted saw lead"),
        63: ("Synth Lead", "strong synth lead"),
        64: ("Synth Lead", "Roland SH-2 style analog lead"),
        65: ("Synth Lead", "Jupiter-6 style analog lead"),
        66: ("Synth Lead", "glassy saw-wave synth"),
        67: ("Synth Lead", "pure sine-like lead"),
        68: ("Synth Lead", "monophonic analog lead"),
        72: ("Synth Lead", "original synth lead?"),
        73: ("Synth Lead", "twangy solo lead?"),
        74: ("Ethnic", "powerful koto"),
        75: ("Ethnic", "solo dulcimer"),
        76: ("Guitar", "whining lead guitar?"),
        77: ("Synth Effects", "bouncy synth keys?"),
        79: ("Synth Pad", "lush synth-string pad"),
        80: ("Synth Pad", "Oberheim-style shimmering pad"),
        81: ("Synth Pad", "wet glassy pad"),
        82: ("Synth Pad", "vintage phased synth pad"),
        83: ("Synth Pad", "layered pad?"),
        85: ("Synth Pad", "atmospheric pad with a fifth"),
        86: ("Synth Pad", "comb-filtered pad"),
        87: ("Synth Effects", "modular-synth texture"),
        92: ("Synth Effects", "techno synth stab?"),
        93: ("Synth Effects", "techno synth in a cavernous space?"),
        94: ("Synth Effects", "dance synth effect?"),
        95: ("Synth Effects", "dance sweep synth?"),
        96: ("Synth Effects", "dance-floor synth stab?"),
        97: ("Synth Effects", "frog-like oscillator synth?"),
        98: ("Synth Effects", "dance zipper sweep?"),
        99: ("Synth Effects", "lo-fi sampled chord stab"),
        100: ("Synth Effects", "sliced (gated) synth"),
        101: ("Synth Effects", "chopped dance synth"),
        102: ("Synth Effects", "wild dance synth effect?"),
        103: ("Synth Effects", "tropical texture?"),
        104: ("Synth Effects", "FM bell effects"),
        105: ("Synth Effects", "crystal glass bells"),
        106: ("Synth Pad", "shimmering aurora pad"),
        107: ("Synth Pad", "circular auto-panning pad"),
        108: ("Synth Effects", "airy synth texture?"),
        109: ("Synth Effects", "spacey sci-fi texture?"),
        110: ("Synth Effects", "psychedelic sweep"),
        111: ("Synth Effects", "dark ominous section?"),
        112: ("Synth Effects", "digital drone"),
        113: ("Synth Effects", "harp glissando effect?"),
        114: ("Synth Effects", "runaway resonance sweep"),
        115: ("Synth Effects", "wacky pizzicato effect"),
        117: ("Synth Effects", "starburst sparkle effect"),
        118: ("Synth Effects", "percussive tone with delay?"),
        119: ("Synth Effects", "cascading delay effect"),
        120: ("Ensemble", "legato / staccato velocity-switched strings?"),
        123: ("Ethnic", "Japanese-flavoured tone?"),
        124: ("Ethnic", "Japanese-flavoured tone?"),
        125: ("Ethnic", "koto with effect"),
        126: ("Ethnic", "Indian-flavoured tone?"),
        127: ("Ethnic", "Indian-flavoured tone?"),
        128: ("Sound Effects", "guitar / bass noise menu (a different noise per key)"),
    },
}

_SPECIAL_EXTRA_TAGS = {
    ("sp2", range(92, 103)): ["dance", "techno"],
    ("sp2", range(123, 126)): ["japanese"],
    ("sp2", range(126, 128)): ["indian"],
    ("sp1", range(18, 19)): ["japanese"],
    ("sp2", range(52, 53)): ["celtic"],
    ("sp1", range(24, 40)): ["electric piano", "ep"],
    ("sp1", range(19, 24)): ["acoustic piano"],
    ("sp1", range(45, 59)): ["hammond", "drawbar"],
    ("sp1", range(64, 75)): ["acoustic guitar"],
    ("sp1", range(75, 117)): ["electric guitar"],
    ("sp1", range(9, 13)): ["electric guitar"],
    ("sp2", range(5, 17)): ["string section"],
    ("sp2", range(17, 28)): ["choir", "voices"],
    ("sp2", range(37, 41)): ["saxophone"],
    ("sp2", range(62, 74)): ["synth lead"],
    ("sp2", range(77, 92)): ["synth pad"],
}

# ---------------------------------------------------------------- drum sets

_DRUM_DESC = {
    ("Standard Set", "StandardSet2", "St.Standard", "Amb.Standard"):
        ("all-purpose acoustic kit", ["pop", "rock", "acoustic"]),
    ("Room Set", "Room Set 2", "St.Room", "Amb.Room"):
        ("acoustic kit with roomy snare and toms", ["rock", "ballad", "acoustic"]),
    ("Power Set", "Power Set 2", "St.Power"):
        ("big power-rock kit", ["rock", "80s", "hard"]),
    ("Gated Power",): ("gated-reverb power kit", ["rock", "80s", "hard"]),
    ("Electric Set",): ("electronic drums (80s e-drum toms and snares)",
                        ["electronic", "80s", "synthpop"]),
    ("Dance Set",): ("dance kit: techno kick, dance snare, analog toms",
                     ["dance", "house", "electronic"]),
    ("Rust Set",): ("70s kick and old snares with electronic toms",
                    ["vintage", "lo-fi", "funk"]),
    ("Techno Set",): ("TR-909 kicks with techno snares", ["techno", "909", "dance"]),
    ("Analog Set",): ("TR-808 style analog kit", ["808", "hip-hop", "electro"]),
    ("Rave Set",): ("808 kick / snare / toms rave kit", ["808", "rave", "dance"]),
    ("Analog2 Set",): ("TR-909 style analog kit", ["909", "house", "dance"]),
    ("Bully Set",): ("hard 909 kicks with 909 / 808 snares", ["909", "808", "techno"]),
    ("Jazz Set", "Jazz Set 2", "St.Jazz", "Amb.Jazz"):
        ("jazz kit with a soft kick", ["jazz", "acoustic", "swing"]),
    ("Brush Set", "Brush Set 2", "St.Brush", "Amb.Brush"):
        ("brush kit: 38 tap, 39 slap, 40 swirl", ["jazz", "brush", "ballad"]),
    ("OrchestraSet",): ("concert percussion; keys 41-53 are timpani F2-F3, "
                        "35/36 concert bass drum, 38/40 concert snare",
                        ["orchestral", "timpani", "classical"]),
    ("SFX Set",): ("sound-effect menu on keys 39-84 (not a rhythm kit)", ["sfx"]),
}


def _drum_desc(name: str) -> tuple[str, list[str]]:
    key = name.strip()
    for names, value in _DRUM_DESC.items():
        if key in names:
            return value
    return ("drum kit", [])


# ---------------------------------------------------------------- enrichment

def _normalise_gm2(name: str) -> str:
    return _ALNUM.sub(" ", name).replace("  ", " ").strip()


_QUALIFIERS = re.compile(
    r"\s*\((wide|dark|velocity mix|octave mix|slow attack)\)", re.IGNORECASE)


def _base_slot(slot: str) -> str:
    """GM2 slot name without the qualifiers that only describe the Classical tone.

    'Acoustic Grand Piano (dark)' -> 'Acoustic Grand Piano': the Contemporary
    tone in that slot is 'Mild Piano', which is not necessarily dark.
    """
    s = _QUALIFIERS.sub("", slot)
    s = s.replace("(nylon + key off)", "(nylon)").replace("(detuned clean)", "(clean)")
    s = s.replace("(muted velo-sw)", "(muted)")
    if s.startswith("Detuned "):
        s = s[len("Detuned "):]
    return s.strip()


def _tags_from_name(name: str) -> list[str]:
    return [tag for rx, tag in _TAG_RULES if rx.search(name)]


def _dedupe(seq: list[str]) -> list[str]:
    seen: set[str] = set()
    out = []
    for s in seq:
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def enrich(instruments: list[dict], drum_sets: list[dict]) -> None:
    """Add is / category / tags / range / mfx / guess to every entry (in place)."""
    gm2_by_slot = {(e["pc"], e["lsb"]): _normalise_gm2(e["gm2_name"])
                   for e in instruments if e["map"] == "cla" and e.get("gm2_name")}
    by_name: dict[str, dict] = {}
    for e in instruments:
        if e["map"] in ("cla", "con", "sol", "enh") and not e.get("same_as"):
            by_name.setdefault(e["name"].strip(), e)
    enh_by_name = {e["name"].strip(): e for e in instruments if e["map"] == "enh"}

    for e in instruments:
        e.pop("keywords", None)
        name = e["name"].strip()
        tags: list[str] = []
        guess = False
        if e["map"] in ("sp1", "sp2"):
            twin = enh_by_name.get(name) or by_name.get(name)
            hand = _SPECIAL[e["map"]].get(e["pc"])
            if twin is not None:
                slot = gm2_by_slot.get((twin["pc"], twin["lsb"]), twin["name"])
                e["is"] = _base_slot(slot)
                e["category"] = category_for_pc(twin["pc"])
                e["same_sound_as"] = twin["instrument_id"]
                e["range"] = _range_for_pc(twin["pc"])
                for rng, extra in _SLOT_TAGS.items():
                    if twin["pc"] in rng:
                        tags += extra
            elif hand is not None:
                cat, desc = hand
                guess = desc.endswith("?")
                e["is"] = desc.rstrip("?")
                e["category"] = cat
                rng = _RANGE_BY_CATEGORY.get(cat)
                e["range"] = list(rng) if rng else None
            else:  # pragma: no cover - every Special tone is classified above
                e["is"] = "Special set tone"
                e["category"] = "Synth Effects"
                e["range"] = [36, 96]
                guess = True
            for (m, rng), extra in _SPECIAL_EXTRA_TAGS.items():
                if m == e["map"] and e["pc"] in rng:
                    tags += extra
            # a solo instrument keeps its own range
            low = e["is"].lower()
            for word, rng in (("violin", (55, 103)), ("cello", (36, 81)),
                              ("alto sax", (49, 80)), ("tenor sax", (44, 76)),
                              ("trumpet", (52, 84)), ("koto", (43, 84))):
                if word in low and e.get("same_sound_as") is None:
                    e["range"] = list(rng)
            e["mfx"] = True
        else:
            slot = gm2_by_slot.get((e["pc"], e["lsb"]))
            classical = e["map"] == "cla" or bool(e.get("same_as"))
            e["is"] = (slot if classical else _base_slot(slot)) if slot else name
            e["category"] = category_for_pc(e["pc"])
            e["range"] = _range_for_pc(e["pc"])
            e["mfx"] = e["map"] == "enh" and not e.get("same_as")
            for rng, extra in _SLOT_TAGS.items():
                if e["pc"] in rng:
                    tags += extra
            if slot:
                low = slot.lower()
                if classical:
                    tags += [t for needle, t in _SUFFIX_NOTES if needle in low]
                else:  # the other maps mirror the suffix letter in their own name
                    if "(wide)" in low and name.endswith("w"):
                        tags.append("wide")
                    if "key off" in low and name.endswith(" o"):
                        tags.append("key-off noise")
        tags += _tags_from_name(name)
        if e["mfx"]:
            tags.append("mfx")
        e["tags"] = _dedupe(tags)
        e["guess"] = guess

    for d in drum_sets:
        d.pop("keywords", None)
        desc, tags = _drum_desc(d["name"])
        d["is"] = desc
        d["category"] = "Drum Kit"
        d["tags"] = _dedupe(tags + _tags_from_name(d["name"]))
        d["range"] = None
        d["mfx"] = False
        d["guess"] = False
