"""Рисует иконку Джарвиса (дуговой реактор на тёмном фоне в стиле приложений Winter): assets/icon/icon.png + icon.ico."""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

S = 2048  # рисуем в 2× и уменьшаем — так края гладкие
OUT = Path(__file__).resolve().parent.parent / "assets" / "icon"


def bg():
    img = Image.new("RGB", (S, S))
    px = img.load()
    c = S / 2
    for y in range(S):
        for x in range(0, S):
            d = math.hypot(x - c, y - c) / (S * 0.72)
            t = min(1.0, d)
            px[x, y] = (int(43 - 30 * t), int(47 - 31 * t), int(68 - 30 * t))
    return img


def reactor(size):
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    c = size / 2
    ice = (235, 245, 255, 255)
    cyan = (120, 220, 255, 255)
    deep = (30, 75, 105, 255)

    def ring(r, w, col):
        d.ellipse([c - r, c - r, c + r, c + r], outline=col, width=int(w))

    ring(size * 0.31, size * 0.022, ice)
    # сегменты
    r1, r2 = size * 0.205, size * 0.27
    for i in range(10):
        a0 = math.radians(i * 36 + 4)
        a1 = math.radians(i * 36 + 30)
        pts = [(c + r1 * math.cos(a0), c + r1 * math.sin(a0)), (c + r2 * math.cos(a0), c + r2 * math.sin(a0))]
        steps = 12
        for k in range(steps + 1):
            a = a0 + (a1 - a0) * k / steps
            pts.append((c + r2 * math.cos(a), c + r2 * math.sin(a)))
        for k in range(steps, -1, -1):
            a = a0 + (a1 - a0) * k / steps
            pts.append((c + r1 * math.cos(a), c + r1 * math.sin(a)))
        d.polygon(pts, fill=ice)
    ring(size * 0.175, size * 0.012, cyan)
    # центр
    r = size * 0.135
    d.ellipse([c - r, c - r, c + r, c + r], fill=ice)
    tri = [(c + size * 0.085 * math.cos(math.radians(-90 + 120 * i)), c + size * 0.085 * math.sin(math.radians(-90 + 120 * i)))
           for i in range(3)]
    d.polygon(tri, outline=deep, width=int(size * 0.02))
    return layer


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    base = bg().convert("RGBA")
    r = reactor(int(S * 0.88)).resize((int(S * 0.88),) * 2)
    pad = (S - r.width) // 2
    full = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    full.paste(r, (pad, pad))
    r = full
    glow = r.copy().filter(ImageFilter.GaussianBlur(S * 0.02))
    tint = Image.new("RGBA", (S, S), (90, 200, 255, 0))
    tint.putalpha(glow.getchannel("A").point(lambda a: int(a * 0.55)))
    base.alpha_composite(tint)
    base.alpha_composite(r)
    icon = base.resize((1024, 1024), Image.LANCZOS)
    icon.save(OUT / "icon.png")
    icon.save(OUT / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("ok", OUT)


if __name__ == "__main__":
    main()
