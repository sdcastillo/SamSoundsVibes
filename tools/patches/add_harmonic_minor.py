import shutil, sys
S = "amp_ui/static/staff-core.js"
T = "amp_ui/static/practice-theory.js"
STAFF = """    {
      id: "a-harmonic-minor",
      title: "A harmonic minor, first position",
      notes: upAndDown(["A2", "B2", "C3", "D3", "E3", "F3", "G#3", "A3"]),
      tip: "A natural minor with the 7th raised: G\u266F instead of G. The step from F up to G\u266F is three half steps (an augmented second), which gives it the dramatic sound.",
    },
    {
      id: "e-harmonic-minor",
      title: "E harmonic minor, open position",
      notes: upAndDown(["E2", "F#2", "G2", "A2", "B2", "C3", "D#3", "E3"]),
      tip: "Open low E up to the D string: the raised 7th is D\u266F (D string, fret 1). The leading tone wants to resolve up to E.",
    },
"""
THEORY = """item("harmonic-minor", name + " harmonic minor", [0, 2, 3, 5, 7, 8, 11],
          "Natural minor with the 7th raised a half step. That raised 7th is the 3rd of the major V chord, so it is the scale for the V7 to i cadence. The step from the flat 6 up to the raised 7 is an augmented second (three frets), which gives the exotic, classical sound."),
        """

def patch(path, find_marker, back, entry, done):
    t = open(path, encoding="utf-8").read()
    if done in t:
        print("skip", path)
        return
    i = t.find(find_marker)
    if i < 0:
        sys.exit("anchor not found in " + path)
    if back:
        i = t.rfind(back, 0, i)
    shutil.copyfile(path, path + ".bak")
    open(path, "w", encoding="utf-8").write(t[:i] + entry + t[i:])
    print("patched", path)

patch(S, 'id: "spider",', "    {", STAFF, 'id: "a-harmonic-minor"')
patch(T, 'item("dorian"', None, THEORY, 'item("harmonic-minor"')
