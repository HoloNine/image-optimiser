"""
Command-line bulk image optimiser.

Examples:
  python main.py                                   # input/ -> output/, WebP, max 1200 wide
  python main.py --mode crop --aspect 16:9 --width 1920 --widths 768,1280
  python main.py --format avif --quality 60 --target-kb 150
  python main.py --mode none --format keep          # compress only

For the visual interface run:  streamlit run app.py
"""

from __future__ import annotations

import argparse
import os
from concurrent.futures import ThreadPoolExecutor

import optimizer as opt


def parse_args() -> argparse.Namespace:
    here = os.path.dirname(os.path.abspath(__file__))
    p = argparse.ArgumentParser(description="Bulk optimise images for the web.")
    p.add_argument("-i", "--input", default=os.path.join(here, "input"))
    p.add_argument("-o", "--output", default=os.path.join(here, "output"))
    p.add_argument("-f", "--format", default="webp", choices=["webp", "avif", "jpeg", "png", "keep"])
    p.add_argument("-q", "--quality", type=int, default=82)
    p.add_argument("--lossless", action="store_true")
    p.add_argument("--effort", type=int, default=4, help="0-6, higher = smaller/slower")
    p.add_argument("--target-kb", type=int, help="Lower quality until each file is under this size")
    p.add_argument("--mode", default="fit", choices=list(opt.RESIZE_MODES))
    p.add_argument("-W", "--width", type=int, default=1200)
    p.add_argument("-H", "--height", type=int)
    p.add_argument("--aspect", help="e.g. 16:9 (for crop/pad/stretch)")
    p.add_argument("--anchor", default="Center", choices=list(opt.CROP_ANCHORS))
    p.add_argument("--pad-color", default="#ffffff")
    p.add_argument("--widths", default="", help="Extra responsive widths, e.g. 480,768")
    p.add_argument("--upscale", action="store_true")
    p.add_argument("--sharpen", action="store_true")
    p.add_argument("--keep-metadata", action="store_true")
    p.add_argument("--no-dimensions", action="store_true", help="Don't append -WxH to names")
    return p.parse_args()


def main() -> None:
    a = parse_args()
    aspect = None
    if a.aspect:
        w, h = a.aspect.split(":")
        aspect = (int(float(w) * 100), int(float(h) * 100))
    s = opt.Settings(
        output_format={"webp": "WebP", "avif": "AVIF", "jpeg": "JPEG", "png": "PNG"}.get(a.format, "Keep original"),
        quality=a.quality, lossless=a.lossless, effort=a.effort, target_kb=a.target_kb,
        resize_mode=a.mode, width=a.width, height=a.height, aspect=aspect,
        crop_anchor=opt.CROP_ANCHORS[a.anchor], pad_color=a.pad_color, allow_upscale=a.upscale,
        widths=[int(x) for x in a.widths.split(",") if x.strip()], sharpen=a.sharpen,
        strip_metadata=not a.keep_metadata, add_dimensions=not a.no_dimensions,
    )

    os.makedirs(a.input, exist_ok=True)
    files = list(opt.iter_folder(a.input))
    if not files:
        print(f"No images found in {a.input}")
        return

    def job(item):
        full, rel = item
        with open(full, "rb") as f:
            return opt.process(f.read(), rel, s)

    before = after = 0
    with ThreadPoolExecutor() as pool:
        for results in pool.map(job, files):
            for r in results:
                if r.error:
                    print(f"FAILED  {r.source}: {r.error}")
                    continue
                path = os.path.join(a.output, r.output_name)
                os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
                with open(path, "wb") as f:
                    f.write(r.data)
                print(f"OK      {r.source} -> {r.output_name}  "
                      f"{opt.human_bytes(r.original_bytes)} -> {opt.human_bytes(r.output_bytes)} "
                      f"({r.saving_pct:.0f}% smaller) {r.note}")
            ok = [r for r in results if not r.error]
            if ok:
                before += ok[0].original_bytes
                after += ok[0].output_bytes

    if before:
        print(f"\nTotal (main size): {opt.human_bytes(before)} -> {opt.human_bytes(after)} "
              f"({(1 - after / before) * 100:.0f}% smaller)")


if __name__ == "__main__":
    main()
