#!/usr/bin/env python3
"""Generate FritzBox theme v2 background - bigger text + graph areas."""

from PIL import Image, ImageDraw

W, H = 480, 320
BG = (14, 14, 22)
PANEL = (22, 22, 34)
DIM = (50, 50, 68)
ACCENT = (0, 160, 240)

img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)

def rrect(x0, y0, x1, y1, r, fill):
    d.rectangle([x0+r, y0, x1-r, y1], fill=fill)
    d.rectangle([x0, y0+r, x1, y1-r], fill=fill)
    d.pieslice([x0, y0, x0+2*r, y0+2*r], 180, 270, fill=fill)
    d.pieslice([x1-2*r, y0, x1, y0+2*r], 270, 360, fill=fill)
    d.pieslice([x0, y1-2*r, x0+2*r, y1], 90, 180, fill=fill)
    d.pieslice([x1-2*r, y1-2*r, x1, y1], 0, 90, fill=fill)

# Header bar
d.rectangle([0, 0, W-1, 34], fill=(20, 20, 30))
d.rectangle([0, 34, W-1, 35], fill=ACCENT)

# LEFT: Download section
rrect(8, 42, 238, 165, 8, PANEL)

# LEFT: Upload section
rrect(8, 172, 238, 295, 8, PANEL)

# RIGHT top: External IP
rrect(248, 42, 472, 112, 8, PANEL)

# RIGHT mid: DHCP + Hosts
rrect(248, 120, 472, 205, 8, PANEL)

# RIGHT bottom: Status + Uptime
rrect(248, 213, 472, 295, 8, PANEL)

# Subtle grid in download graph area
for gx in range(40, 235, 30):
    d.line([gx, 80, gx, 155], fill=DIM, width=1)
for gy in range(85, 160, 15):
    d.line([18, gy, 234, gy], fill=DIM, width=1)

# Subtle grid in upload graph area
for gx in range(40, 235, 30):
    d.line([gx, 210, gx, 285], fill=DIM, width=1)
for gy in range(215, 290, 15):
    d.line([18, gy, 234, gy], fill=DIM, width=1)

img.save("res/themes/FritzBox/background.png")
print("Saved background.png (v2)")
