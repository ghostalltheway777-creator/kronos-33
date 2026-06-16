"""
Kronos ikon v3 — maksimal klarhed, ingen fancy effekter.
Solid lilla firkant med runde hjørner + stort fed K i guld.
Fungerer skarpt fra 16x16 til 256x256.
"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).parent / "webui" / "static"

FONTS = [
    "C:/Windows/Fonts/Impact.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/Arial.ttf",
]

def get_font(px):
    for f in FONTS:
        try: return ImageFont.truetype(f, px)
        except: pass
    return ImageFont.load_default()

def draw(size):
    ss = 4
    W  = size * ss
    img = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    d   = ImageDraw.Draw(img)

    # Runde hjørner radius
    rad = W // 5

    # Solid mørk lilla baggrund med runde hjørner
    d.rounded_rectangle([0, 0, W-1, W-1], radius=rad, fill=(28, 12, 68, 255))

    # Tykt guld ramme
    bw = max(ss*3, W//22)
    d.rounded_rectangle([bw//2, bw//2, W-1-bw//2, W-1-bw//2],
                         radius=rad, outline=(245, 158, 11, 255), width=bw)

    # K i bold — fylder 70% af ikonet
    fsize = int(W * 0.68)
    font  = get_font(fsize)
    tmp   = ImageDraw.Draw(Image.new("RGBA", (1,1)))
    bb    = tmp.textbbox((0,0), "K", font=font)
    tw    = bb[2] - bb[0]
    th    = bb[3] - bb[1]
    tx    = (W - tw) // 2 - bb[0]
    ty    = (W - th) // 2 - bb[1] - int(W * 0.02)

    # Skygge
    d.text((tx + ss*2, ty + ss*2), "K", fill=(0, 0, 0, 140), font=font)
    # Guld K
    d.text((tx, ty), "K", fill=(250, 190, 30, 255), font=font)

    return img.resize((size, size), Image.LANCZOS)

def main():
    OUT.mkdir(parents=True, exist_ok=True)

    img256 = draw(256)
    img256.save(OUT / "icon.png")

    sizes = [256, 128, 64, 48, 32, 16]
    imgs  = [draw(s) for s in sizes]
    imgs[0].save(OUT / "icon.ico", format="ICO",
                 append_images=imgs[1:],
                 sizes=[(s,s) for s in sizes])

    print("Ikon OK — klar og skarp på alle størrelser")

if __name__ == "__main__":
    main()
