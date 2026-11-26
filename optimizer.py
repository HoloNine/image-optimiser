"""
Core image optimisation engine.

Used by both the Streamlit UI (app.py) and the CLI (main.py). Everything here
works on in-memory bytes so it can be used for uploads and folders alike.
"""

from __future__ import annotations

import io
import os
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Iterable

from PIL import Image, ImageColor, ImageFilter, ImageOps, features

# Allow very large source photos (e.g. 50MP camera shots) without a warning.
Image.MAX_IMAGE_PIXELS = 300_000_000

INPUT_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".avif")

# Optional HEIC/HEIF support (iPhone photos) if pillow-heif is installed.
try:  # pragma: no cover - optional dependency
    from pillow_heif import register_heif_opener

    register_heif_opener()
    INPUT_EXTENSIONS = INPUT_EXTENSIONS + (".heic", ".heif")
except Exception:  # noqa: BLE001
    pass


def avif_supported() -> bool:
    try:
        return bool(features.check("avif"))
    except Exception:  # noqa: BLE001
        return False


OUTPUT_FORMATS = {
    # label: (PIL format, extension)
    "WebP": ("WEBP", ".webp"),
    "AVIF": ("AVIF", ".avif"),
    "JPEG": ("JPEG", ".jpg"),
    "PNG": ("PNG", ".png"),
}

ASPECT_PRESETS = {
    "16:9 (hero / video)": (16, 9),
    "4:3": (4, 3),
    "3:2 (photo)": (3, 2),
    "1:1 (square)": (1, 1),
    "4:5 (portrait / Instagram)": (4, 5),
    "2:3 (portrait)": (2, 3),
    "9:16 (story)": (9, 16),
    "21:9 (ultra-wide banner)": (21, 9),
    "1.91:1 (Open Graph / social share)": (191, 100),
}

# Where to anchor a crop: (x, y) in 0..1
CROP_ANCHORS = {
    "Center": (0.5, 0.5),
    "Top": (0.5, 0.0),
    "Bottom": (0.5, 1.0),
    "Left": (0.0, 0.5),
    "Right": (1.0, 0.5),
    "Top left": (0.0, 0.0),
    "Top right": (1.0, 0.0),
    "Bottom left": (0.0, 1.0),
    "Bottom right": (1.0, 1.0),
}

RESIZE_MODES = {
    "none": "Keep original dimensions",
    "fit": "Fit inside box (keep aspect ratio, no crop)",
    "crop": "Crop to aspect ratio (fill, centred/anchored)",
    "pad": "Pad to aspect ratio (letterbox with background)",
    "stretch": "Stretch to exact size (distorts)",
}

RESAMPLE = {
    "Lanczos (best)": Image.Resampling.LANCZOS,
    "Bicubic": Image.Resampling.BICUBIC,
    "Bilinear (fast)": Image.Resampling.BILINEAR,
}


@dataclass
class Settings:
    # --- Output format -----------------------------------------------------
    output_format: str = "WebP"          # key of OUTPUT_FORMATS or "Keep original"
    quality: int = 82                    # 1-100, for lossy formats
    lossless: bool = False               # WebP / AVIF lossless
    effort: int = 4                      # WebP method 0-6 / AVIF speed (inverted)
    target_kb: int | None = None         # Try to hit a max file size (lossy only)
    min_quality: int = 40                # Lower bound when chasing target_kb

    # --- Resize ------------------------------------------------------------
    resize_mode: str = "fit"             # key of RESIZE_MODES
    width: int | None = 1920             # target / max width
    height: int | None = None            # target / max height (None = from aspect)
    aspect: tuple[int, int] | None = (16, 9)  # used by crop / pad
    crop_anchor: tuple[float, float] = (0.5, 0.5)
    pad_color: str = "#ffffff"
    allow_upscale: bool = False
    resample: str = "Lanczos (best)"
    widths: list[int] = field(default_factory=list)  # extra responsive widths (srcset)

    # --- Image processing --------------------------------------------------
    auto_orient: bool = True             # apply EXIF rotation
    strip_metadata: bool = True          # remove EXIF / GPS / XMP
    keep_icc: bool = True                # keep colour profile (recommended)
    sharpen: bool = False                # light unsharp mask after downscale
    flatten_transparency: bool = False   # replace alpha with background
    background: str = "#ffffff"          # used when flattening / JPEG
    progressive_jpeg: bool = True
    png_colors: int | None = None        # quantise PNG to N colours (e.g. 256)
    skip_if_larger: bool = False         # keep original if optimised is bigger

    # --- File naming -------------------------------------------------------
    slugify_names: bool = True
    prefix: str = ""
    suffix: str = ""
    add_dimensions: bool = True          # name-1200x675.webp
    keep_folders: bool = True


@dataclass
class Result:
    source: str                 # relative source path
    output_name: str            # relative output path
    data: bytes | None
    original_bytes: int
    output_bytes: int
    original_size: tuple[int, int]
    output_size: tuple[int, int]
    quality_used: int | None
    error: str | None = None
    note: str = ""

    @property
    def saving_pct(self) -> float:
        if not self.original_bytes or self.error:
            return 0.0
        return (1 - self.output_bytes / self.original_bytes) * 100


# ---------------------------------------------------------------------------
# Naming
# ---------------------------------------------------------------------------

def slugify(name: str) -> str:
    """SEO-friendly file name: ascii, lowercase, hyphens."""
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    name = name.lower()
    name = re.sub(r"[^a-z0-9]+", "-", name)
    return re.sub(r"-{2,}", "-", name).strip("-") or "image"


def build_output_name(rel_path: str, size: tuple[int, int], ext: str, s: Settings) -> str:
    folder, filename = os.path.split(rel_path.replace("\\", "/"))
    base = os.path.splitext(filename)[0]
    if s.slugify_names:
        base = slugify(base)
    parts = [s.prefix, base, s.suffix]
    base = "-".join(p.strip("-") for p in parts if p and p.strip("-"))
    if s.add_dimensions:
        base += f"-{size[0]}x{size[1]}"
    name = base + ext
    if s.keep_folders and folder:
        if s.slugify_names:
            folder = "/".join(slugify(p) for p in folder.split("/") if p)
        return f"{folder}/{name}"
    return name


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------

def _target_box(img_w: int, img_h: int, s: Settings, width: int | None) -> tuple[int, int] | None:
    """Return the (w, h) box for crop / pad / stretch modes."""
    w, h = width, s.height
    if s.aspect and (w is None or h is None):
        ar = s.aspect[0] / s.aspect[1]
        if w is None and h is None:
            # Largest box of this aspect that fits in the image
            if img_w / img_h > ar:
                h = img_h
                w = round(h * ar)
            else:
                w = img_w
                h = round(w / ar)
        elif h is None:
            h = round(w / ar)
        else:
            w = round(h * ar)
    if w is None and h is None:
        return None
    if w is None:
        w = round(img_w * h / img_h)
    if h is None:
        h = round(img_h * w / img_w)

    if not s.allow_upscale:
        # Shrink the box (keeping its aspect) so we never enlarge the source
        if s.resize_mode == "crop":
            scale = min(1.0, img_w / w, img_h / h)
        elif s.resize_mode == "pad":
            scale = min(1.0, max(img_w / w, img_h / h))
        else:
            scale = min(1.0, img_w / w, img_h / h)
        w, h = max(1, round(w * scale)), max(1, round(h * scale))
    return int(w), int(h)


def resize_image(img: Image.Image, s: Settings, width: int | None = None) -> Image.Image:
    width = width if width is not None else s.width
    resample = RESAMPLE.get(s.resample, Image.Resampling.LANCZOS)
    mode = s.resize_mode

    if mode == "none":
        return img

    if mode == "fit":
        max_w = width or img.width * (10 if s.allow_upscale else 1)
        max_h = s.height or img.height * (10 if s.allow_upscale else 1)
        if not width and not s.height:
            return img
        scale = min(max_w / img.width, max_h / img.height)
        if not s.allow_upscale:
            scale = min(scale, 1.0)
        if scale == 1.0:
            return img
        new = (max(1, round(img.width * scale)), max(1, round(img.height * scale)))
        return img.resize(new, resample, reducing_gap=3.0)

    box = _target_box(img.width, img.height, s, width)
    if box is None:
        return img

    if mode == "stretch":
        return img.resize(box, resample, reducing_gap=3.0)

    if mode == "crop":
        return ImageOps.fit(img, box, method=resample, centering=s.crop_anchor)

    if mode == "pad":
        bg = _bg_color(s.pad_color, img.mode)
        return ImageOps.pad(img, box, method=resample, color=bg, centering=s.crop_anchor)

    return img


def _bg_color(color: str, mode: str):
    rgb = ImageColor.getrgb(color or "#ffffff")[:3]
    if mode in ("RGBA", "LA", "PA"):
        return (*rgb, 255)
    if mode == "L":
        return round(0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2])
    return rgb


# ---------------------------------------------------------------------------
# Encoding
# ---------------------------------------------------------------------------

def _has_alpha(img: Image.Image) -> bool:
    return img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info)


def _prepare_mode(img: Image.Image, fmt: str, s: Settings) -> Image.Image:
    alpha = _has_alpha(img)
    if alpha and (s.flatten_transparency or fmt == "JPEG"):
        rgba = img.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (*ImageColor.getrgb(s.background)[:3], 255))
        bg.alpha_composite(rgba)
        return bg.convert("RGB")
    if fmt == "JPEG":
        return img.convert("L") if img.mode in ("L", "1") else img.convert("RGB")
    if fmt == "PNG":
        return img if img.mode in ("RGB", "RGBA", "L", "LA", "P") else img.convert("RGBA" if alpha else "RGB")
    # WebP / AVIF
    return img.convert("RGBA" if alpha else "RGB")


def encode(img: Image.Image, fmt: str, quality: int, s: Settings, icc: bytes | None, exif: bytes | None) -> bytes:
    buf = io.BytesIO()
    kw: dict = {}
    if icc and s.keep_icc:
        kw["icc_profile"] = icc
    if exif and not s.strip_metadata:
        kw["exif"] = exif

    if fmt == "WEBP":
        kw.update(quality=100 if s.lossless else quality, lossless=s.lossless, method=max(0, min(6, s.effort)))
        if not s.lossless:
            kw["alpha_quality"] = min(100, quality + 10)
    elif fmt == "AVIF":
        # Pillow AVIF speed: 0 (slowest/best) .. 10 (fastest). Map effort 0-6 -> 10..0ish
        speed = max(0, min(10, round(10 - s.effort * (10 / 6))))
        kw.update(quality=100 if s.lossless else quality, speed=speed)
        if s.lossless:
            kw["subsampling"] = "4:4:4"
    elif fmt == "JPEG":
        kw.update(quality=quality, optimize=True, progressive=s.progressive_jpeg)
        # Keep chroma detail at high quality, subsample otherwise (smaller)
        kw["subsampling"] = "4:4:4" if quality >= 90 else "4:2:0"
    elif fmt == "PNG":
        kw.update(optimize=True, compress_level=9)
        if s.png_colors:
            if img.mode in ("RGBA", "LA"):
                img = img.convert("RGBA").quantize(colors=s.png_colors, method=Image.Quantize.FASTOCTREE)
            else:
                img = img.convert("RGB").quantize(colors=s.png_colors, method=Image.Quantize.MEDIANCUT)

    img.save(buf, fmt, **kw)
    return buf.getvalue()


def _encode_to_target(img, fmt, s: Settings, icc, exif) -> tuple[bytes, int | None, str]:
    """Encode, optionally binary-searching quality to stay under target_kb."""
    lossy = fmt in ("WEBP", "AVIF", "JPEG") and not s.lossless
    if not lossy or not s.target_kb:
        return encode(img, fmt, s.quality, s, icc, exif), (s.quality if lossy else None), ""

    limit = s.target_kb * 1024
    data = encode(img, fmt, s.quality, s, icc, exif)
    if len(data) <= limit:
        return data, s.quality, ""

    lo, hi = s.min_quality, s.quality - 1
    best: tuple[bytes, int] | None = None
    while lo <= hi:
        mid = (lo + hi) // 2
        candidate = encode(img, fmt, mid, s, icc, exif)
        if len(candidate) <= limit:
            best = (candidate, mid)
            lo = mid + 1
        else:
            hi = mid - 1
    if best:
        return best[0], best[1], f"quality lowered to {best[1]} to fit {s.target_kb} KB"
    data = encode(img, fmt, s.min_quality, s, icc, exif)
    return data, s.min_quality, f"could not reach {s.target_kb} KB at min quality {s.min_quality}"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def resolve_format(rel_path: str, s: Settings) -> tuple[str, str]:
    if s.output_format in OUTPUT_FORMATS:
        fmt, ext = OUTPUT_FORMATS[s.output_format]
        if fmt == "AVIF" and not avif_supported():
            return OUTPUT_FORMATS["WebP"]
        return fmt, ext
    # Keep original
    ext = os.path.splitext(rel_path)[1].lower()
    mapping = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP", ".avif": "AVIF"}
    if ext in mapping:
        return mapping[ext], (".jpg" if mapping[ext] == "JPEG" else ext)
    return OUTPUT_FORMATS["WebP"]  # gif/bmp/tiff/heic -> webp


def load_image(data: bytes, s: Settings) -> tuple[Image.Image, bytes | None, bytes | None]:
    img = Image.open(io.BytesIO(data))
    img.load()
    icc = img.info.get("icc_profile")
    exif = img.info.get("exif")
    if s.auto_orient:
        img = ImageOps.exif_transpose(img)
        if exif and not s.strip_metadata:
            # orientation has been applied, so reset the tag
            ex = img.getexif()
            ex[0x0112] = 1
            exif = ex.tobytes()
    if img.mode == "CMYK":
        img = img.convert("RGB")
        icc = None  # CMYK profile no longer valid
    elif img.mode in ("I;16", "I;16B", "I", "F"):
        img = img.convert("RGB")
    return img, icc, exif


def process(data: bytes, rel_path: str, s: Settings) -> list[Result]:
    """Process one image. Returns one Result per output size."""
    try:
        img, icc, exif = load_image(data, s)
    except Exception as e:  # noqa: BLE001
        return [Result(rel_path, "", None, len(data), 0, (0, 0), (0, 0), None, error=f"Cannot open: {e}")]

    fmt, ext = resolve_format(rel_path, s)
    widths: list[int | None] = [s.width]
    for w in sorted(set(s.widths or []), reverse=True):
        if w and w != s.width:
            widths.append(w)

    results: list[Result] = []
    seen_sizes: set[tuple[int, int]] = set()
    for w in widths:
        try:
            out = resize_image(img, s, w)
            if out.size in seen_sizes:
                continue  # e.g. a srcset width larger than the source
            seen_sizes.add(out.size)
            if s.sharpen and out.size != img.size:
                out = out.filter(ImageFilter.UnsharpMask(radius=0.6, percent=60, threshold=2))
            out = _prepare_mode(out, fmt, s)
            encoded, q, note = _encode_to_target(out, fmt, s, icc, exif)
            name = build_output_name(rel_path, out.size, ext, s)

            if s.skip_if_larger and len(encoded) >= len(data) and out.size == img.size:
                encoded = data
                name = build_output_name(rel_path, out.size, os.path.splitext(rel_path)[1].lower(), s)
                note = "optimised file was larger - kept original"

            results.append(Result(rel_path, name, encoded, len(data), len(encoded), img.size, out.size, q, note=note))
        except Exception as e:  # noqa: BLE001
            results.append(Result(rel_path, "", None, len(data), 0, img.size, (0, 0), None, error=str(e)))
    return results


def iter_folder(folder: str) -> Iterable[tuple[str, str]]:
    """Yield (absolute_path, relative_path) for supported images in a folder tree."""
    for root, _dirs, files in os.walk(folder):
        for f in sorted(files):
            if f.lower().endswith(INPUT_EXTENSIONS):
                full = os.path.join(root, f)
                yield full, os.path.relpath(full, folder).replace("\\", "/")


def srcset_snippet(results: list[Result], url_prefix: str = "/images/", alt: str = "",
                   sizes: str = "(max-width: 768px) 100vw, 1200px") -> str:
    """Build an <img srcset> tag for a group of responsive variants of one image."""
    ok = sorted([r for r in results if not r.error], key=lambda r: r.output_size[0])
    if not ok:
        return ""
    prefix = url_prefix if url_prefix.endswith("/") or not url_prefix else url_prefix + "/"
    largest = ok[-1]
    src = f"{prefix}{largest.output_name}"
    w, h = largest.output_size
    lines = [f'<img src="{src}"']
    if len(ok) > 1:
        srcset = ",\n       ".join(f"{prefix}{r.output_name} {r.output_size[0]}w" for r in ok)
        lines.append(f'     srcset="{srcset}"')
        lines.append(f'     sizes="{sizes}"')
    lines.append(f'     width="{w}" height="{h}" alt="{alt}" loading="lazy" decoding="async">')
    return "\n".join(lines)


def human_bytes(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} B"
