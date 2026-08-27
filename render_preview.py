from PIL import Image, ImageDraw, ImageFont

W, H = 1400, 820
im = Image.new("RGB", (W, H), "#0a1020")
d = ImageDraw.Draw(im)
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

def font(size, bold=False): return ImageFont.truetype(BOLD if bold else FONT, size)
def text(x, y, value, size=14, color="#e5e7eb", bold=False): d.text((x, y), value, font=font(size, bold), fill=color)
def box(x1, y1, x2, y2, fill, radius=6, outline=None): d.rounded_rectangle((x1,y1,x2,y2), radius, fill=fill, outline=outline)
def button(x, y, w, label, blue=False):
    box(x, y, x+w, y+38, "#2563eb" if blue else "#273449", 5)
    text(x+16, y+10, label, 14, "#ffffff" if blue else "#e5e7eb", blue)

text(42, 24, "Astro File Organizer", 29, "#f8fafc", True)
text(405, 34, "Preview-first file organization for your imaging sessions", 15, "#94a3b8")
box(38, 78, 1362, 204, "#172033", 9)
for y, label, value in [(91,"Incoming folder",r"D:\Astrophotography\NINA\2026-08-23"),(145,"Organized library",r"D:\Astrophotography\Organized Astrophotography")]:
    text(58, y+9, label, 14, "#94a3b8")
    box(196, y, 1216, y+34, "#0f172a", 4, "#344257")
    text(211, y+8, value, 14, "#dbe5f3")
    button(1227, y, 111, "Browse...")
button(38,220,140,"Scan & Preview",True); button(188,220,125,"Organize Files"); button(323,220,139,"Undo Last Batch")
button(472,220,223,"Prepare Multi-Session Stack")
box(710,220,836,258,"#111827",5,"#344257"); text(729,230,"Move files  v",14)
button(1245,220,117,"Export Report")

stats=[("184","Files"),("120","Lights"),("60","Calibration"),("4","Processed"),("7.8 GB","Total size")]
for i,(number,label) in enumerate(stats):
    x=38+i*267; w=255 if i<4 else 256
    box(x,274,x+w,350,"#172033",7); text(x+16,285,number,25,"#7dd3fc",True); text(x+16,321,label,13,"#94a3b8")

text(39,369,"Filter:",14,"#d3dce8"); box(88,365,423,397,"#111827",4,"#344257")
text(102,373,"Search target, filename, or folder",14,"#66758a")
box(433,365,573,397,"#111827",4,"#344257"); text(449,373,"All types  v",14)
text(1090,373,"Double-click a row to inspect metadata",13,"#94a3b8")

box(38,411,1362,751,"#111827",5,"#273449"); d.rectangle((39,411,1361,450),fill="#1e293b")
headers=[(52,"File"),(250,"Type"),(336,"Target"),(490,"Date"),(586,"Exposure"),(670,"Gain"),(730,"Filter"),(821,"Size"),(892,"Planned destination")]
for x,s in headers: text(x,423,s,12,"#e2e8f0",True)
rows=[
 ("CygnusLoop_001.fits","Lights","Cygnus Loop","2026-08-23","60.0","200","SV220","47.2 MB",r"...\Targets\Cygnus Loop\2026-08-23\Lights\CygnusLoop_001.fits"),
 ("CygnusLoop_002.fits","Lights","Cygnus Loop","2026-08-23","60.0","200","SV220","47.2 MB",r"...\Targets\Cygnus Loop\2026-08-23\Lights\CygnusLoop_002.fits"),
 ("Dark_60s_G200_001.fits","Darks","Calibration","2026-08-23","60.0","200","--","47.2 MB",r"...\Calibration Library\Darks\SV405CC - Gain 200 - Offset 50..."),
 ("Flat_SV220_001.fits","Flats","Calibration","2026-08-23","4.0","200","SV220","47.2 MB",r"...\Calibration Library\Flats\SV405CC - Gain 200 - Offset 50..."),
 ("CygnusLoop_stack.tif","Processed","Cygnus Loop","2026-08-23","--","--","SV220","512 MB",r"...\Targets\Cygnus Loop\2026-08-23\Processed\CygnusLoop_stack.tif"),
]
xs=[52,250,336,490,600,677,730,821,892]
for i,row in enumerate(rows):
    y=450+i*43
    if i==0: d.rectangle((39,y,1361,y+43),fill="#152441")
    for x,value in zip(xs,row): text(x,y+13,value,12,"#e5e7eb")
    d.line((39,y+43,1361,y+43),fill="#243149")
d.rectangle((39,715,1361,750),fill="#0d1423")
box(52,727,282,737,"#26364f",5); box(52,727,282,737,"#2563eb",5)
text(300,723,"Preview ready: 184 files. Nothing has been moved.",13,"#94a3b8")
text(40,780,"Faithful interface preview - Astro File Organizer v0.2.1",12,"#66758a")
im.save("AstroFileOrganizer/InterfacePreview.png", optimize=True)
