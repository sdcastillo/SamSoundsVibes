import shutil, sys
HTML = "amp_ui/static/index.html"
CSS = "amp_ui/static/pedalboard.css"
html = open(HTML, encoding="utf-8").read()
if 'class="pedalboard"' in html:
    sys.exit("reorganize_pedalboard: already done")
start = html.find('<div class="tone-cards">')
if start < 0:
    sys.exit("reorganize_pedalboard: tone-cards block not found")

def balanced(text, begin, tag):
    depth, i = 0, begin
    while True:
        o = text.find("<" + tag, i)
        c = text.find("</" + tag, i)
        if c < 0:
            raise ValueError("unbalanced " + tag)
        if 0 <= o < c:
            depth += 1
            i = o + 1
        else:
            depth -= 1
            i = c + 1
            if depth == 0:
                return text.index(">", c) + 1

end = balanced(html, start, "div")
old = html[start:end]

def piece(marker, tag, closing):
    k = old.find(marker)
    if k < 0:
        sys.exit("missing piece: " + marker)
    s = old.rfind("<" + tag, 0, k)
    return old[s:balanced(old, s, closing)]

def control(p):
    return piece('data-param="%s">' % p, "div", "div")

def section(cls):
    return piece('class="tone-card %s"' % cls, "section", "section")

def body_of(sec):
    inner = sec[sec.index(">") + 1: sec.rindex("</section>")]
    a = inner.find("<h2>")
    b = inner.find("</h2>") + 5
    return inner[:a] + inner[b:] if a >= 0 else inner

octave_btn = piece('id="octave-down-btn"', "button", "button")
crowd_btns = piece('class="crowd-octave-btns"', "div", "div")

def pedal(n, cls, title, hint, content, more_title=None, more=""):
    drawer = ""
    if more:
        drawer = '\n          <details class="pedal-more"><summary>%s</summary>\n%s\n          </details>' % (more_title, more)
    return ('        <section class="tone-card pedal %s" aria-label="%s">\n'
            '          <header class="pedal-head"><span class="pedal-step">%d</span><div><h3>%s</h3><p>%s</p></div></header>\n'
            '%s%s\n        </section>\n') % (cls, title, n, title, hint, content, drawer)

def stack(*parts):
    return "\n".join(parts)

gate = pedal(1, "pedal-gate", "Noise gate", "Cuts hiss between notes. Raise it for high gain.", control("noise_gate"))
wah = pedal(2, "pedal-wah", "Wah", "Rock the filter by hand with freq, or let it follow your picking.",
            stack(control("wah_freq"), control("wah_q"), control("wah_mix")),
            "Auto Wah (Wah Wah)", stack(control("autowah"), control("aw_sens"), control("aw_range"), control("aw_q"), control("aw_mix")))
pitch = pedal(3, "pedal-pitch", "Pitch", "Octaves up or down, before the amp distorts them.",
              stack(control("octave_down"), octave_btn, control("crowd_octave"), crowd_btns),
              "Laser, swell, harmonizer", stack(control("crowd_sustain"), control("volume_swell"), control("harmonize_scale")))
drive = pedal(4, "pedal-drive", "Drive", "How hard the amp is pushed.", control("drive"))
eq = pedal(5, "pedal-eq", "Amp tone", "Bass, mid, treble, presence.",
           '          <div class="tone-eq">' + stack(control("bass"), control("mid"), control("treble"), control("presence")) + '</div>')
cab = pedal(6, "pedal-cab", "Cabinet", "Speaker model. Cab off sounds raw.", body_of(section("card-cab")))
mod = pedal(7, "pedal-mod", "Modulation", "Chorus and phaser, after the amp.", stack(control("chorus_mix"), control("phaser_mix")))
delay = pedal(8, "pedal-delay", "Delay", "Echo time, repeats, and how loud they are.", stack(control("delay_ms"), control("feedback"), control("mix")))
meters = section("card-meters")

def stage(cls, title, cards):
    head = '<h2 class="stage-title">%s</h2>' % title if title else ""
    return '      <div class="pedal-stage %s">%s<div class="pedal-row">\n%s      </div></div>\n' % (cls, head, cards)

new = ('<div class="pedalboard" aria-label="Pedalboard">\n'
       '      <p class="pedalboard-flow">Signal flows top to bottom: <strong>before the amp</strong> \u2192 <strong>amp</strong> \u2192 <strong>after the amp</strong>.</p>\n'
       + stage("stage-pre", "Before the amp", gate + wah + pitch)
       + stage("stage-amp", "Amp", drive + eq + cab)
       + stage("stage-post", "After the amp", mod + delay)
       + stage("stage-meters", "", meters + "\n")
       + '    </div>')

def tokens(s):
    out = []
    for key in ('id="', 'data-param="'):
        i = s.find(key)
        while i >= 0:
            j = s.find('"', i + len(key))
            out.append(s[i + len(key):j])
            i = s.find(key, j)
    return sorted(out)

if tokens(old) != tokens(new):
    sys.exit("reorganize_pedalboard: id/data-param mismatch, nothing written: %s" % sorted(set(tokens(old)) ^ set(tokens(new))))

css = """/* Pedalboard: signal-chain layout. */
.pedalboard { display: grid; gap: 1.25rem; margin: 1rem 0; }
.pedalboard-flow { margin: 0; opacity: .8; font-size: .95rem; }
.pedal-stage { border-left: 4px solid var(--accent, #8a6df0); padding-left: .85rem; }
.stage-title { margin: 0 0 .6rem; font-size: .8rem; letter-spacing: .12em; text-transform: uppercase; opacity: .75; }
.pedal-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: .9rem; align-items: start; }
.pedal-head { display: flex; gap: .65rem; align-items: flex-start; margin-bottom: .6rem; }
.pedal-head h3 { margin: 0; font-size: 1.05rem; }
.pedal-head p { margin: .15rem 0 0; font-size: .82rem; opacity: .75; }
.pedal-step { flex: none; width: 1.7rem; height: 1.7rem; border-radius: 50%; display: grid; place-items: center; font-weight: 700; font-size: .85rem; background: var(--accent, #8a6df0); color: #fff; }
.pedal-more { margin-top: .75rem; border-top: 1px solid rgba(128,128,128,.35); padding-top: .5rem; }
.pedal-more > summary { cursor: pointer; font-size: .85rem; opacity: .85; min-height: 44px; display: flex; align-items: center; }
.pedal .tone-eq { display: grid; grid-template-columns: 1fr 1fr; gap: .5rem .9rem; }
@media (max-width: 560px) { .pedal-row { grid-template-columns: 1fr; } }
"""
shutil.copyfile(HTML, HTML + ".bak")
html = html[:start] + new + html[end:]
link = '<link rel="stylesheet" href="static/brand-chess.css'
tag = '<link rel="stylesheet" href="static/pedalboard.css?v=1">\n  '
if link in html:
    html = html.replace(link, tag + link, 1)
else:
    html = html.replace("</head>", "  " + tag + "</head>", 1)
open(HTML, "w", encoding="utf-8").write(html)
open(CSS, "w", encoding="utf-8").write(css)
print("Pedalboard rebuilt: %d ids/params preserved" % len(tokens(new)))
