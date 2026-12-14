import shutil, sys
P = "amp_ui/static/index.html"
h = open(P, encoding="utf-8").read()
a = h.find('<section class="panel staff-lab" id="staff-lab"')
r = h.find('<div id="rig-panels">')
if a < 0 or r < 0:
    sys.exit("move_staff_lab: anchors not found")
if a < r:
    sys.exit("move_staff_lab: already moved")
b = h.find("</section>", a) + len("</section>")
blk = h[a:b]
h = h[:a] + h[b:]
blk = blk.replace('id="lab-tab">', 'id="lab-tab" checked>', 1)
blk = blk.replace('id="lab-frets">', 'id="lab-frets" checked>', 1)
blk = blk.replace('<details class="lab-more">', '<details class="lab-more" open>', 1)
h = h[:r] + blk + "\n\n    " + h[r:]
shutil.copyfile(P, P + ".bak")
open(P, "w", encoding="utf-8").write(h)
print("Staff Lab moved above the amp panels")
