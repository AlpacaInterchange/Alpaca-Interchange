"""Application branding.

The logo is a file you own. Drop a square image at the app root as logo.png
and everything downstream - the browser tab icon, the mark in the header, and
the Windows shortcut icon - is regenerated from it on the next launch.
"""

from pathlib import Path

from PIL import Image, ImageDraw

APP_NAME = "Alpaca Interchange"

# Stamped into the launcher banner and the release archive name, so a bug
# report can say which build it came from. Kept here rather than in a separate
# file because this module is already imported everywhere the name is needed.
VERSION = "0.5.2"

ROOT = Path(__file__).resolve().parent.parent
IMG_DIR = ROOT / "web" / "img"

# Accepted source names, in preference order. Any of these at the app root is
# picked up automatically on the next launch.
SOURCE_NAMES = (
    "AlpacaInterchange.png",
    "AlpacaInterchange.jpg",
    "logo.png",
    "logo.jpg",
    "logo.jpeg",
    "logo.webp",
)

LOGO_PATH = IMG_DIR / "logo.png"
MARK_PATH = IMG_DIR / "mark.png"
ICON_PATH = IMG_DIR / "favicon.ico"
STAMP_PATH = IMG_DIR / ".source"

ICON_SIZES = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]

# A whole scene turns to mush at 16 pixels, so the icon and the 32px header
# mark are cut from a smaller region of the artwork - by default the upper
# middle, where a portrait's face sits. Fractions of the square edge, as
# (left, top, size). Override with "icon_crop" in config.json.
DEFAULT_CROP = (0.28, 0.02, 0.50)


def find_source() -> Path | None:
    for name in SOURCE_NAMES:
        candidate = ROOT / name
        if candidate.is_file():
            return candidate
    return None


def _fallback() -> Image.Image:
    """A plain mark, used only until a real logo.png is supplied."""
    size = 512
    image = Image.new("RGBA", (size, size), (30, 30, 36, 255))
    draw = ImageDraw.Draw(image)
    draw.ellipse((48, 48, size - 48, size - 48), fill=(201, 138, 94, 255))
    draw.ellipse((150, 150, size - 150, size - 150), fill=(30, 30, 36, 255))
    return image


def _square(image: Image.Image) -> Image.Image:
    """Centre-crop to a square so the icon is never stretched."""
    width, height = image.size
    edge = min(width, height)
    left = (width - edge) // 2
    top = (height - edge) // 2
    return image.crop((left, top, left + edge, top + edge))


def _crop_for_icon(image: Image.Image) -> Image.Image:
    """Cut the region that has to survive being shrunk to 16 pixels."""
    from . import config

    values = config.load().get("icon_crop") or DEFAULT_CROP
    try:
        left, top, size = (float(v) for v in values)
    except (TypeError, ValueError):
        left, top, size = DEFAULT_CROP

    edge = image.width
    size = min(max(size, 0.05), 1.0)
    left = min(max(left, 0.0), 1.0 - size)
    top = min(max(top, 0.0), 1.0 - size)

    box = (
        int(left * edge),
        int(top * edge),
        int((left + size) * edge),
        int((top + size) * edge),
    )
    return image.crop(box)


def refresh(force: bool = False) -> bool:
    """Regenerate the logo and icon. Returns True when work was done."""
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    source = find_source()

    # A stamp of the source path and mtime, so a swapped logo is picked up but
    # an unchanged one costs nothing on every launch.
    from . import config

    crop = config.load().get("icon_crop") or DEFAULT_CROP
    origin = f"{source}:{source.stat().st_mtime_ns}" if source else "fallback"
    stamp = f"{origin}:{tuple(crop)}"
    if not force and STAMP_PATH.exists() and ICON_PATH.exists() and MARK_PATH.exists():
        if STAMP_PATH.read_text(encoding="utf-8").strip() == stamp:
            return False

    image = _square(Image.open(source).convert("RGBA")) if source else _fallback()

    display = image.copy()
    display.thumbnail((512, 512), Image.LANCZOS)
    display.save(LOGO_PATH, format="PNG")

    mark = _crop_for_icon(image)
    mark.thumbnail((256, 256), Image.LANCZOS)
    mark.save(MARK_PATH, format="PNG")
    mark.save(ICON_PATH, format="ICO", sizes=ICON_SIZES)

    STAMP_PATH.write_text(stamp, encoding="utf-8")
    return True
