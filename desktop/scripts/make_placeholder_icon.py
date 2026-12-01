"""Draw the PLACEHOLDER app icon: build/icon.png (512 px) and build/icon.ico (16-256 px).
Replace both files with your own icon (same names) and rebuild; this script is only for the placeholder.
Run: ../.venv/bin/python -I scripts/make_placeholder_icon.py   (needs Pillow)
"""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "build"
S = 1024  # draw large, scale down


def draw() -> Image.Image:
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([40, 40, S - 40, S - 40], radius=220, fill=(37, 87, 214, 255))
    # an eye (vision) ...
    d.ellipse([200, 240, 824, 604], fill=(255, 255, 255, 255))
    d.ellipse([402, 312, 622, 532], fill=(20, 32, 64, 255))
    d.ellipse([470, 350, 530, 410], fill=(255, 255, 255, 255))
    # ... above voice level bars
    for i, h in enumerate((50, 95, 140, 95, 50)):
        x = 332 + i * 90
        d.rounded_rectangle([x - 22, 820 - h, x + 22, 820 + h], radius=22, fill=(255, 255, 255, 235))
    return im


def main() -> None:
    OUT.mkdir(exist_ok=True)
    big = draw()
    big.resize((512, 512), Image.LANCZOS).save(OUT / "icon.png")
    big.resize((256, 256), Image.LANCZOS).save(OUT / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("wrote", OUT / "icon.png", OUT / "icon.ico")


if __name__ == "__main__":
    main()
