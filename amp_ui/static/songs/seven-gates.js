/* Seven Gates — original prog rock for Song Studio.
   E Mixolydian with a bVI, 128 BPM, 4/4. The form is 7 + 5 + 4 bars.
   Not a transcription of an existing song. */
(function (root, factory) {
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else { root.SamSongData = root.SamSongData || {}; root.SamSongData["seven-gates"] = api; }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";
  return {
    id: "seven-gates",
    title: "Seven Gates",
    songType: "prog rock",
    subtitle: "Prog rock — E Mixolydian, seven-bar gate, flat-six bridge",
    lede: "Original prog rock in E Mixolydian. The riff is seven bars, the bridge borrows C (the flat six), and the last four bars are the solo. Pick a part, load its tone, and record over the drum machine.",
    key: "E Mixolydian",
    bpm: 128,
    meter: [4, 4],
    bars: 16,
    chords: [
      "E5", "E5", "D5", "A5", "E5", "C5", "B5",
      "A5", "G5", "D5", "E5", "B5",
      "E5", "C5", "D5", "E5"
    ],
    sections: [
      {
        id: "all",
        label: "Full Song (Bars 1–16)",
        shortLabel: "Full Song (1–16)",
        startBar: 0,
        endBar: 16,
        drumPattern: "gate",
        description: "Seven-bar gate, five-bar flat-six bridge, four-bar odd-engine solo."
      },
      {
        id: "gate",
        label: "1 · Seven-Bar Gate (Bars 1–7)",
        shortLabel: "Gate (1–7)",
        startBar: 0,
        endBar: 7,
        drumPattern: "gate",
        description: "E Mixolydian riff that does not cadence until bar 7. Bar 6 is the flat-six C5."
      },
      {
        id: "bridge",
        label: "2 · Flat-Six Bridge (Bars 8–12)",
        shortLabel: "Bridge (8–12)",
        startBar: 7,
        endBar: 12,
        drumPattern: "bridge",
        description: "A–G–D–E–B. G is the flat three, the darkest color in the song."
      },
      {
        id: "solo",
        label: "3 · Odd Engine Solo (Bars 13–16)",
        shortLabel: "Solo (13–16)",
        startBar: 12,
        endBar: 16,
        drumPattern: "solo",
        description: "Short solo over E, C, D, and E. Bend in bar 13, slide in bar 14, resolve on E."
      }
    ],

    parts: {
      rhythm: {
        id: "rhythm",
        number: "1",
        title: "1) Rhythm Guitar",
        subtitle: "Seven-bar E Mixolydian gate",
        octaveDown: false,
        tone: {
          slot: 19,
          name: "Archetype JS",
          irWanted: "087 LX TDR Marshall 1.wav",
          overrides: {
            drive: 22.0,
            bass: 0.58,
            mid: 0.60,
            treble: 0.66,
            presence: 0.62,
            mix: 0.08,
            volume: 0.66,
            octave_down: 0.0
          }
        },
        tip: "The gate is seven bars, so do not add an eighth bar of E. Bar 6 is C5, the flat six. Bars 13–16 open into quarters under the solo.",
        tab: [
          "E0e E0e E0e E2e E0e E0e E4e E0e",
          "E0e E0e E0e E2e E0e E0e E4e E0e",
          "A5e A5e A5e A7e A5e A5e A3e A5e",
          "A0e A0e A0e A2e A0e A0e A4e A0e",
          "E0e E0e E0e E2e E0e E0e E4e E0e",
          "A3e A3e A3e A5e A3e A3e A6e A3e",
          "A2e A2e A2e A4e A2e A2e A0e A2e",
          "A0e A0e A0e A2e A0e A0e A4e A0e",
          "E3e E3e E3e E5e E3e E3e E1e E3e",
          "A5e A5e A5e A7e A5e A5e A3e A5e",
          "E0e E0e E0e E2e E0e E0e E4e E0e",
          "A2e A2e A2e A4e A2e A2e A0e A2e",
          "E0q E0q E2q E0q",
          "A3q A3q A5q A3q",
          "A5q A5q A7q A5q",
          "E0q E0q E4q E0q"
        ].join(" | ")
      },

      lead: {
        id: "lead",
        number: "2",
        title: "2) Lead Guitar + Solo",
        subtitle: "Flat-six bridge and odd-engine solo",
        octaveDown: false,
        tone: {
          slot: 7,
          name: "MK IV lead 2",
          irWanted: "087 LX TDR Marshall 1.wav",
          overrides: {
            drive: 26.0,
            bass: 0.50,
            mid: 0.68,
            treble: 0.70,
            presence: 0.64,
            delay_ms: 480,
            feedback: 0.30,
            mix: 0.24,
            volume: 0.70,
            octave_down: 0.0
          }
        },
        tip: "Stay on the E Mixolydian notes until bar 6, where Bb and C announce the flat six. Bar 13 bends toward F#, and bar 14 slides from C to D.",
        tab: [
          "e12e e10e e9e e7e e9e e10e e12e e10e",
          "e12q e10e e9e e7q e12q",
          "e10e e8e e7e e5e e7e e8e e10q",
          "e5e e7e e9e e12e B10q B10q",
          "e12e e14e e12e e10e e9e e7e e9e e10e",
          "e8e e6e e5e e3e e5e e6e e8q",
          "e7q e9q e10q e7q",
          "e5q e7q e9q e12q",
          "e3q e5q e7q e10q",
          "e10q e8q e7q e5q",
          "e12q e10q e9q e7q",
          "e7q e9q e10q e12q",
          "e12s e14s e15s e14s e12b14e e12e e10q e9q",
          "e8s10q e8q e6q e5q",
          "e10e e8e e7e e5e e7e e8e e10e e12e",
          "e12q e10q e12h"
        ].join(" | ")
      },

      bass: {
        id: "bass",
        number: "3",
        title: "3) Bass Part (-1 Oct Guitar)",
        subtitle: "Root and fifth under the seven-bar gate",
        octaveDown: true,
        tone: {
          slot: 50,
          name: "BAS:SVT Nrm",
          irWanted: "087 LX TDR Marshall 1.wav",
          overrides: {
            drive: 11.5,
            bass: 0.78,
            mid: 0.52,
            treble: 0.40,
            presence: 0.36,
            mix: 0.0,
            volume: 0.78,
            low_cut: 35.0,
            high_cut: 3800.0,
            octave_down: 1.0
          }
        },
        tip: "Turn Down-Octave on. Follow the seven-bar gate exactly, including the C in bar 6. Do not resolve early.",
        tab: [
          "E0e E0e E0e E7e E0e E0e E2e E0e",
          "E0e E0e E0e E7e E0e E0e E2e E0e",
          "A5e A5e A5e E5e A5e A5e A7e A5e",
          "A0e A0e A0e E0e A0e A0e A2e A0e",
          "E0e E0e E0e E7e E0e E0e E2e E0e",
          "A3e A3e A3e E3e A3e A3e A5e A3e",
          "A2e A2e A2e E2e A2e A2e A4e A2e",
          "A0e A0e A0e E0e A0e A0e A2e A0e",
          "E3e E3e E3e A5e E3e E3e E5e E3e",
          "A5e A5e A5e E5e A5e A5e A7e A5e",
          "E0e E0e E0e E7e E0e E0e E2e E0e",
          "A2e A2e A2e E2e A2e A2e A4e A2e",
          "E0e E0e E0e E7e E0e E0e E2e E0e",
          "A3e A3e A3e E3e A3e A3e A5e A3e",
          "A5e A5e A5e E5e A5e A5e A7e A5e",
          "E0e E0e E0e E7e E0e E0e E2e E0e"
        ].join(" | ")
      },

      drums: {
        id: "drums",
        number: "4",
        title: "4) Drum Machine",
        subtitle: "Gate pulse, half-time bridge, solo ride",
        octaveDown: false,
        tone: null,
        tip: "The gate is a straight eighth pulse. The bridge drops to half-time so the flat six can hang. The solo brings the ride back.",
        tab: [
          "E0e D2e E0e D2e E0e D2e E0e D2e",
          "E0e D2e E0e D2e E0e D2e E0e D2e",
          "E0e D2e E0e D2e E0e D2e E0e D2e",
          "E0e D2e E0e D2e E0e D2e E0e D2e",
          "E0e D2e E0e D2e E0e D2e E0e D2e",
          "E0e D2e E0e D2e E0e D2e E0e D2e",
          "E0e D2e A3e A2e E0e D2e E0q",
          "E0q D2q E0q D2q",
          "E0q D2q E0q D2q",
          "E0q D2q E0q D2q",
          "E0q D2q E0q D2q",
          "E0e D2e A3e A2e E0e D2e E0q",
          "E0e D2e E0e D2e E0e D2e E0e D2e",
          "E0e D2e E0e D2e E0e D2e E0e D2e",
          "E0e D2e E0e D2e E0e D2e E0e D2e",
          "E0e D2e A3e A2e E0e D2e E0q"
        ].join(" | ")
      },

      vocals: {
        id: "vocals",
        number: "5",
        title: "5) Lyrics (Notes + Words)",
        subtitle: "Seven Gates guide melody",
        octaveDown: false,
        tone: {
          slot: 33,
          name: "Zen Lead",
          overrides: {
            drive: 9.0,
            bass: 0.48,
            mid: 0.62,
            treble: 0.58,
            presence: 0.54,
            mix: 0.14,
            volume: 0.56,
            octave_down: 0.0
          }
        },
        tip: "One syllable per quarter note. Bar 6 drops to Bb and C for the flat six.",
        tab: [
          "B5q B9q e7q e10q",
          "B5q B7q B9q e7q",
          "e10q e8q e7q e5q",
          "e5q e7q e9q e12q",
          "e12q e10q e9q e7q",
          "e8q e6q e5q e3q",
          "e7q e9q e10q e12q",
          "e5q e7q e9q e12q",
          "e3q e5q e7q e10q",
          "e10q e8q e7q e5q",
          "e12q e10q e9q B9q",
          "e7q e9q e10q e12q",
          "e12q e14q e15q e14q",
          "e8q e8q e6q e5q",
          "e10q e8q e7q e5q",
          "e12q e10q e12q e12q"
        ].join(" | "),
        lyricsByBar: [
          ["Sev-", "en", "bar", "gate"],
          ["count-", "ing", "the", "pulse"],
          ["flat", "sev-", "en", "falls"],
          ["o-", "pen", "the", "A"],
          ["back", "to", "the", "root"],
          ["flat", "six", "in", "C"],
          ["turn", "on", "the", "B"],
          ["bridge", "lifts", "the", "line"],
          ["down", "to", "the", "G"],
          ["col-", "or", "of", "D"],
          ["home", "key", "re-", "turns"],
          ["five", "holds", "the", "gate"],
          ["en-", "gine", "u-", "ni-"],
          ["son", "through", "the", "flat"],
          ["shad-", "ow", "of", "D"],
          ["home", "on", "the", "E"]
        ],
        lyricSheet: [
          {
            section: "Seven-Bar Gate (Bars 1–7)",
            chords: "E5 · E5 · D5 · A5 · E5 · C5 · B5",
            lines: [
              {
                words: "Sev-en bar gate, count-ing the pulse. Flat sev-en falls, o-pen the A, back to the root. Flat six in C, turn on the B",
                notes: "E4 G#4 B4 D5 · E4 F#4 G#4 B4 · D5 C5 B4 A4 · A4 B4 C#5 E5 · E5 D5 C#5 B4 · C5 Bb4 A4 G4 · B4 C#5 D5 E5"
              }
            ]
          },
          {
            section: "Flat-Six Bridge (Bars 8–12)",
            chords: "A5 · G5 · D5 · E5 · B5",
            lines: [
              {
                words: "Bridge lifts the line, down to the G, col-or of D. Home key re-turns, five holds the gate",
                notes: "A4 B4 C#5 E5 · G4 A4 B4 D5 · D5 C5 B4 A4 · E5 D5 C#5 G#4 · B4 C#5 D5 E5"
              }
            ]
          },
          {
            section: "Odd Engine Solo (Bars 13–16)",
            chords: "E5 · C5 · D5 · E5",
            lines: [
              {
                words: "En-gine u-ni-son through the flat. Shad-ow of D, home on the E",
                notes: "E5 F#5 G5 F#5 · C5 C5 Bb4 A4 · D5 C5 B4 A4 · E5 D5 E5 E5"
              }
            ]
          }
        ]
      }
    },

    drumPatterns: {
      gate: {
        name: "Gate: Seven-Bar Pulse",
        rows: {
          crash: [1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
          ride: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
          hihat: [1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0],
          snare: [0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0],
          kick: [1, 0, 0, 0, 0, 0, 1, 0, 1, 0, 0, 0, 0, 0, 1, 0]
        }
      },
      bridge: {
        name: "Bridge: Flat-Six Half Time",
        rows: {
          crash: [1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
          ride: [1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0],
          hihat: [0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0],
          snare: [0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0],
          kick: [1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0]
        }
      },
      solo: {
        name: "Solo: Odd Engine",
        rows: {
          crash: [1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0],
          ride: [1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0],
          hihat: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
          snare: [0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 1, 0],
          kick: [1, 0, 1, 0, 0, 0, 1, 0, 1, 0, 1, 0, 0, 0, 1, 0]
        }
      }
    },

    drumProgram: {
      engine: "sixteenth-synth",
      kitRows: ["crash", "ride", "hihat", "snare", "kick"],
      barPatternKeys: [
        "gate", "gate", "gate", "gate", "gate", "gate", "gate",
        "bridge", "bridge", "bridge", "bridge", "bridge",
        "solo", "solo", "solo", "solo"
      ]
    }
  };
});
