import shutil, sys
P = "amp_ui/static/staff-core.js"
t = open(P, encoding="utf-8").read()
if 'id: "sharp-keys"' in t:
    sys.exit("add_notation_content: already patched")
LEVELS = """    {
      id: "e-a-strings",
      title: "7 \u00B7 Low E and A strings (frets 0-5)",
      notes: naturalsBetween(40, 50),
      tip: "Bass-side strings. These notes sit below the staff, and the lowest ones hang on ledger lines.",
    },
    {
      id: "d-g-strings",
      title: "8 \u00B7 D and G strings (frets 0-5)",
      notes: naturalsBetween(50, 60),
      tip: "The middle strings. Open G sits on the second line of the staff; B is the middle line.",
    },
    {
      id: "b-e-strings",
      title: "9 \u00B7 B and high e strings",
      notes: naturalsBetween(59, 69),
      tip: "The treble-side strings. Learn each string's open note first.",
    },
    {
      id: "sharp-keys",
      title: "10 \u00B7 Sharp keys: F\u266F, C\u266F, G\u266F",
      notes: ["F#2", "G#2", "C#3", "F#3", "G#3", "C#4", "F#4", "C#5"],
      tip: "Order of sharps: F C G D A E B. A sharp in the key signature applies to every note of that name.",
    },
    {
      id: "flat-keys",
      title: "11 \u00B7 Flat keys: B\u266D, E\u266D, A\u266D",
      notes: ["Eb2", "Ab2", "Bb2", "Eb3", "Ab3", "Bb3", "Eb4", "Bb4"],
      tip: "Order of flats: B E A D G C F, the sharps backward. A flat lowers the note one fret.",
    },
    {
      id: "above-staff",
      title: "12 \u00B7 Above the staff (high e, frets 8-12)",
      notes: naturalsBetween(72, 76),
      tip: "Ledger lines above the staff: each one adds a third. All of these are on the high e string, frets 8, 10, 12.",
    },
"""
SCALES = """    {
      id: "a-natural-minor",
      title: "A natural minor, first position",
      notes: upAndDown(["A2", "B2", "C3", "D3", "E3", "F3", "G3", "A3"]),
      tip: "The relative minor of C major: the same notes as C major, starting on A.",
    },
    {
      id: "e-natural-minor",
      title: "E natural minor, open position",
      notes: upAndDown(["E2", "F#2", "G2", "A2", "B2", "C3", "D3", "E3"]),
      tip: "One sharp, F\u266F, the same as G major. Starts on the open low E string.",
    },
    {
      id: "f-major",
      title: "F major, first position",
      notes: upAndDown(["F2", "G2", "A2", "Bb2", "C3", "D3", "E3", "F3"]),
      tip: "One flat: B\u266D. Play it on the A string, 1st fret.",
    },
    {
      id: "c-major-pent",
      title: "C major pentatonic, first position",
      notes: upAndDown(["C3", "D3", "E3", "G3", "A3", "C4"]),
      tip: "Major scale without the 4th and 7th. Bright and open: country and classic rock.",
    },
    {
      id: "g-major-pent",
      title: "G major pentatonic, open position",
      notes: upAndDown(["G2", "A2", "B2", "D3", "E3", "G3"]),
      tip: "Five notes on the low strings with open E, A, D and G close at hand.",
    },
    {
      id: "a-blues",
      title: "A blues scale, first position",
      notes: upAndDown(["A2", "C3", "D3", "Eb3", "E3", "G3", "A3"]),
      tip: "Minor pentatonic plus the flat 5 (E\u266D): the blue note. Play it as a passing tone into E.",
    },
    {
      id: "e-blues",
      title: "E blues scale, open position",
      notes: upAndDown(["E2", "G2", "A2", "Bb2", "B2", "D3", "E3"]),
      tip: "E minor pentatonic with the blue note, B\u266D, between A and B.",
    },
    {
      id: "d-dorian",
      title: "D Dorian, first position",
      notes: upAndDown(["D3", "E3", "F3", "G3", "A3", "B3", "C4", "D4"]),
      tip: "The white notes from D to D. Minor with a raised 6th (B natural): the Santana and funk sound.",
    },
    {
      id: "a-mixolydian",
      title: "A Mixolydian, first position",
      notes: upAndDown(["A2", "B2", "C#3", "D3", "E3", "F#3", "G3", "A3"]),
      tip: "A major with a flat 7 (G natural). The classic dominant-chord scale for rock and blues rock.",
    },
"""
i = t.find("\n  ];\n\n  function upAndDown")
j = t.find('id: "spider",')
if i < 0 or j < 0:
    sys.exit("add_notation_content: anchors not found")
j = t.rfind("    {", 0, j)
shutil.copyfile(P, P + ".bak")
t = t[:j] + SCALES + t[j:]
t = t[:i + 1] + LEVELS + t[i + 1:]
open(P, "w", encoding="utf-8").write(t)
print("Added 6 levels and 9 scales")
