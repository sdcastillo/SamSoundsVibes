/* Glass Observatory — original prog rock for Song Studio.
   D Dorian, 104 BPM, 4/4. Five-bar ostinato, five-bar mediant lift, six-bar unison solo.
   Rhythm groups each bar 3+3+2. Not a transcription of an existing song. */
(function (root, factory) {
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else { root.SamSongData = root.SamSongData || {}; root.SamSongData["glass-observatory"] = api; }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";
  return {
    id: "glass-observatory",
    title: "Glass Observatory",
    songType: "prog rock",
    subtitle: "Prog rock — D Dorian, five-bar ostinato, 3+3+2",
    lede: "Original prog rock in D Dorian. The riff accents a 3+3+2 grouping, the form is 5 + 5 + 6 bars, and the flat-six Bb is the color note. Pick a part, load its tone, and record over the drum machine.",
    key: "D Dorian",
    bpm: 104,
    meter: [4, 4],
    bars: 16,
    chords: [
      "Dm7", "Dm7", "Cmaj7", "Bbmaj7", "A7",
      "Fmaj7", "Cmaj7", "Gm7", "Bbmaj7", "A7",
      "Dm7", "Fmaj7", "Cmaj7", "Bbmaj7", "Gm7", "A7"
    ],
    sections: [
      {
        id: "all",
        label: "Full Song (Bars 1–16)",
        shortLabel: "Full Song (1–16)",
        startBar: 0,
        endBar: 16,
        drumPattern: "ostinato",
        description: "Five-bar D Dorian ostinato, five-bar mediant lift, six-bar unison solo."
      },
      {
        id: "ostinato",
        label: "1 · Odd Ostinato (Bars 1–5)",
        shortLabel: "Ostinato (1–5)",
        startBar: 0,
        endBar: 5,
        drumPattern: "ostinato",
        description: "3+3+2 guitar ostinato through Dm7, Cmaj7, Bbmaj7, and A7."
      },
      {
        id: "lift",
        label: "2 · Mediant Lift (Bars 6–10)",
        shortLabel: "Lift (6–10)",
        startBar: 5,
        endBar: 10,
        drumPattern: "lift",
        description: "Fmaj7 lifts a third away from D, then the line falls through C, Gm, and Bb back to A7."
      },
      {
        id: "solo",
        label: "3 · Unison Solo (Bars 11–16)",
        shortLabel: "Solo (11–16)",
        startBar: 10,
        endBar: 16,
        drumPattern: "solo",
        description: "Lead and bass share the D Dorian line. Bend in bar 11, slide in bar 12, resolve on A."
      }
    ],

    parts: {
      rhythm: {
        id: "rhythm",
        number: "1",
        title: "1) Rhythm Guitar",
        subtitle: "3+3+2 D Dorian ostinato",
        octaveDown: false,
        tone: {
          slot: 23,
          name: "Gilmourizing",
          irWanted: "106 Mesa MKIIC+ TM1.wav",
          overrides: {
            drive: 14.0,
            bass: 0.52,
            mid: 0.64,
            treble: 0.58,
            presence: 0.52,
            delay_ms: 280,
            feedback: 0.18,
            mix: 0.12,
            volume: 0.64,
            octave_down: 0.0
          }
        },
        tip: "Accent eighths 1, 4, and 7 of each bar. That is the 3+3+2. Bars 11–16 open into quarters so the solo can speak.",
        tab: [
          "A5e A5e A5e A7e A5e A5e A3e A5e",
          "A5e A5e A5e A7e A5e A5e A3e A5e",
          "A3e A3e A3e A5e A3e A3e A1e A3e",
          "A1e A1e A1e A3e A1e A1e A0e A1e",
          "A0e A0e A0e A2e A0e A0e A3e A0e",
          "D3e D3e D3e D5e D3e D3e D1e D3e",
          "A3e A3e A3e A5e A3e A3e A1e A3e",
          "E3e E3e E3e E5e E3e E3e E1e E3e",
          "A1e A1e A1e A3e A1e A1e A0e A1e",
          "A0e A0e A0e A2e A0e A0e A3e A0e",
          "A5q A5q A7q A5q",
          "D3q D3q D5q D3q",
          "A3q A3q A5q A3q",
          "A1q A1q A3q A1q",
          "E3q E3q E5q E3q",
          "A0q A0q A2q A0q"
        ].join(" | ")
      },

      lead: {
        id: "lead",
        number: "2",
        title: "2) Lead Guitar + Solo",
        subtitle: "Dorian hooks and unison solo (Bars 11–16)",
        octaveDown: false,
        tone: {
          slot: 24,
          name: "Horizon Lead",
          irWanted: "106 Mesa MKIIC+ TM1.wav",
          overrides: {
            drive: 18.0,
            bass: 0.48,
            mid: 0.66,
            treble: 0.64,
            presence: 0.58,
            delay_ms: 420,
            feedback: 0.32,
            mix: 0.28,
            volume: 0.70,
            octave_down: 0.0
          }
        },
        tip: "Bars 1–10 are the vocal-range hook. Bar 11 bends the 12th fret toward the 15th, and bar 12 slides from the 8th fret to the 10th.",
        tab: [
          "B3e B5e B6e B8e B10e B8e B6e B5e",
          "B10q B8e B6e B5q B3q",
          "e8e e8e B8e B5e B1e B3e B5e B6e",
          "e6e e8e e10e B6e e6e e8e e6q",
          "B10e e7e e9e e12e B10q B10q",
          "e13q e12q e10q e8q",
          "e12q e8q B8q B5q",
          "e10q e8q B8q B6q",
          "e6q. B6e B10q B8q",
          "e9q e7q B10q B10q",
          "e10s e12s e13s e15s e12b15e e10e e8q B10q",
          "e8s10q e10q e12q e8q",
          "e12e e10e e8e e7e B8e B6e B5e B3e",
          "e6q. B6e B10q B8q",
          "B8s B10s B12s e12s e13s e15s e12e B10q e8q",
          "e9q e7q B10h"
        ].join(" | ")
      },

      bass: {
        id: "bass",
        number: "3",
        title: "3) Bass Part (-1 Oct Guitar)",
        subtitle: "Root and fifth locked to the 3+3+2 accent",
        octaveDown: true,
        tone: {
          slot: 50,
          name: "BAS:SVT Nrm",
          irWanted: "106 Mesa MKIIC+ TM1.wav",
          overrides: {
            drive: 10.0,
            bass: 0.76,
            mid: 0.54,
            treble: 0.40,
            presence: 0.36,
            mix: 0.0,
            volume: 0.76,
            low_cut: 35.0,
            high_cut: 4200.0,
            octave_down: 1.0
          }
        },
        tip: "Turn Down-Octave on. The fifth lands on the fourth eighth, which is the second accent of the 3+3+2.",
        tab: [
          "A5e A5e A5e E5e A5e A5e A7e A5e",
          "A5e A5e A5e E5e A5e A5e A7e A5e",
          "A3e A3e A3e E3e A3e A3e A5e A3e",
          "A1e A1e A1e E1e A1e A1e A3e A1e",
          "A0e A0e A0e E0e A0e A0e A2e A0e",
          "E1e E1e E1e A3e E1e E1e E3e E1e",
          "A3e A3e A3e E3e A3e A3e A5e A3e",
          "E3e E3e E3e A5e E3e E3e E5e E3e",
          "A1e A1e A1e E1e A1e A1e A3e A1e",
          "A0e A0e A0e E0e A0e A0e A2e A0e",
          "A5e A5e A5e E5e A5e A5e A7e A5e",
          "E1e E1e E1e A3e E1e E1e E3e E1e",
          "A3e A3e A3e E3e A3e A3e A5e A3e",
          "A1e A1e A1e E1e A1e A1e A3e A1e",
          "E3e E3e E3e A5e E3e E3e E5e E3e",
          "A0e A0e A0e E0e A0e A0e A2e A0e"
        ].join(" | ")
      },

      drums: {
        id: "drums",
        number: "4",
        title: "4) Drum Machine",
        subtitle: "3+3+2 kick, lift ride, unison solo",
        octaveDown: false,
        tone: null,
        tip: "Ostinato puts the kick on the 3+3+2. The lift switches to the ride. The solo opens the hats into a busier kick.",
        tab: [
          "E0e D2e E0e D2e E0e D2e E0e D2e",
          "E0e D2e E0e D2e E0e D2e E0e D2e",
          "E0e D2e E0e D2e E0e D2e E0e D2e",
          "E0e D2e E0e D2e E0e D2e E0e D2e",
          "E0e D2e A3e A2e E0e D2e E0q",
          "E0e D2e E0e D2e E0e D2e E0e D2e",
          "E0e D2e E0e D2e E0e D2e E0e D2e",
          "E0e D2e E0e D2e E0e D2e E0e D2e",
          "E0e D2e E0e D2e E0e D2e E0e D2e",
          "E0e D2e A3e A2e E0e D2e E0q",
          "E0e D2e E0e D2e E0e D2e E0e D2e",
          "E0e D2e E0e D2e E0e D2e E0e D2e",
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
        subtitle: "Observatory guide melody",
        octaveDown: false,
        tone: {
          slot: 26,
          name: "Soldano Lead",
          overrides: {
            drive: 8.0,
            bass: 0.46,
            mid: 0.60,
            treble: 0.58,
            presence: 0.52,
            mix: 0.16,
            volume: 0.56,
            octave_down: 0.0
          }
        },
        tip: "One syllable per quarter note. The guide follows the chord tones, including Bb, the flat six.",
        tab: [
          "B3q B6q B10q e10q",
          "B3q B5q B6q B10q",
          "B1q B5q B8q e8q",
          "e6q B3q B6q B10q",
          "B10q e9q B5q B8q",
          "B6q B10q e8q e12q",
          "B1q B5q B8q e7q",
          "B8q e6q e10q B6q",
          "e6q B3q B6q B10q",
          "B10q e9q B5q B8q",
          "B3q B6q B10q e8q",
          "B6q B10q e8q e12q",
          "B1q B5q B8q e7q",
          "e6q B3q B6q B8q",
          "B8q e6q e10q B6q",
          "B10q e9q B5q B10q"
        ].join(" | "),
        lyricsByBar: [
          ["Lights", "on", "the", "glass"],
          ["turn", "in", "the", "dark"],
          ["count", "the", "odd", "five"],
          ["flat", "six", "then", "five"],
          ["doors", "in", "the", "sky"],
          ["lift", "from", "the", "root"],
          ["bright", "and", "then", "dark"],
          ["fall", "to", "the", "flat"],
          ["six", "meets", "the", "five"],
          ["hold", "on", "the", "A"],
          ["ride", "the", "u-", "ni-"],
          ["son", "through", "the", "night"],
          ["col-", "ors", "shift", "down"],
          ["flat", "six", "in", "the"],
          ["shad-", "ow", "of", "G"],
          ["home", "on", "the", "A"]
        ],
        lyricSheet: [
          {
            section: "Odd Ostinato (Bars 1–5)",
            chords: "Dm7 · Dm7 · Cmaj7 · Bbmaj7 · A7",
            lines: [
              {
                words: "Lights on the glass, turn in the dark — count the odd five, flat six then five, doors in the sky",
                notes: "D4 F4 A4 D5 · D4 E4 F4 A4 · C4 E4 G4 C5 · Bb4 D4 F4 A4 · A4 C#5 E4 G4"
              }
            ]
          },
          {
            section: "Mediant Lift (Bars 6–10)",
            chords: "Fmaj7 · Cmaj7 · Gm7 · Bbmaj7 · A7",
            lines: [
              {
                words: "Lift from the root, bright and then dark — fall to the flat, six meets the five, hold on the A",
                notes: "F4 A4 C5 E5 · C4 E4 G4 B4 · G4 Bb4 D5 F4 · Bb4 D4 F4 A4 · A4 C#5 E4 G4"
              }
            ]
          },
          {
            section: "Unison Solo (Bars 11–16)",
            chords: "Dm7 · Fmaj7 · Cmaj7 · Bbmaj7 · Gm7 · A7",
            lines: [
              {
                words: "Ride the u-ni-son through the night. Colors shift down, flat six in the shadow of G, home on the A",
                notes: "D4 F4 A4 C5 · F4 A4 C5 E5 · C4 E4 G4 B4 · Bb4 D4 F4 G4 · G4 Bb4 D5 F4 · A4 C#5 E4 A4"
              }
            ]
          }
        ]
      }
    },

    drumPatterns: {
      ostinato: {
        name: "Ostinato: 3+3+2",
        rows: {
          crash: [1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
          ride: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
          hihat: [1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0],
          snare: [0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0],
          kick: [1, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1, 0, 0, 0]
        }
      },
      lift: {
        name: "Lift: Mediant Pulse",
        rows: {
          crash: [0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0],
          ride: [1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0],
          hihat: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
          snare: [0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0],
          kick: [1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1, 0]
        }
      },
      solo: {
        name: "Solo: Unison Ride",
        rows: {
          crash: [1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0],
          ride: [1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0],
          hihat: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
          snare: [0, 0, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0],
          kick: [1, 0, 1, 0, 0, 0, 1, 0, 1, 0, 0, 0, 1, 0, 1, 0]
        }
      }
    },

    drumProgram: {
      engine: "sixteenth-synth",
      kitRows: ["crash", "ride", "hihat", "snare", "kick"],
      barPatternKeys: [
        "ostinato", "ostinato", "ostinato", "ostinato", "ostinato",
        "lift", "lift", "lift", "lift", "lift",
        "solo", "solo", "solo", "solo", "solo", "solo"
      ]
    }
  };
});
