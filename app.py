"""
Streamlit UI for the bulk web image optimiser.

Run with:  streamlit run app.py
"""

from __future__ import annotations

import io
import os
import time
import zipfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import streamlit as st
from PIL import Image

import optimizer as opt

APP_DIR = os.path.dirname(os.path.abspath(__file__))

st.set_page_config(page_title="Web Image Optimiser", page_icon="🖼️", layout="wide")

# ---------------------------------------------------------------------------
# Presets - each one just sets widget values in session_state
# ---------------------------------------------------------------------------
PRESETS = {
    "Custom": {},
    "Hero / banner (1920×1080, 16:9 crop)": dict(
        resize_mode="crop", aspect="16:9 (hero / video)", width=1920, quality=80,
        widths="768, 1280", fmt="WebP"),
    "Blog / content image (max 1200 wide)": dict(
        resize_mode="fit", width=1200, height=0, quality=80, widths="480, 800", fmt="WebP"),
    "Social share / Open Graph (1200×630)": dict(
        resize_mode="crop", aspect="1.91:1 (Open Graph / social share)", width=1200, quality=85,
        widths="", fmt="JPEG"),
    "Product (1000×1000 square, padded)": dict(
        resize_mode="pad", aspect="1:1 (square)", width=1000, quality=85, widths="400, 600", fmt="WebP"),
    "Thumbnail (400×400 square crop)": dict(
        resize_mode="crop", aspect="1:1 (square)", width=400, quality=75, widths="", fmt="WebP"),
    "Compress only (keep size & format)": dict(
        resize_mode="none", quality=82, widths="", fmt="Keep original"),
}

DEFAULTS = dict(
    preset="Blog / content image (max 1200 wide)",
    fmt="WebP", quality=80, lossless=False, effort=4, use_target=False, target_kb=200, min_quality=45,
    resize_mode="fit", aspect="16:9 (hero / video)", aspect_w=16, aspect_h=9, width=1200, height=0,
    anchor="Center", pad_color="#ffffff", allow_upscale=False, resample="Lanczos (best)",
    widths="480, 800", auto_orient=True, strip_metadata=True, keep_icc=True, sharpen=False,
    flatten=False, background="#ffffff", progressive=True, png_quant=False, png_colors=256,
    skip_if_larger=True, slugify=True, prefix="", suffix="", add_dims=True, keep_folders=True,
)
for k, v in DEFAULTS.items():
    st.session_state.setdefault(k, v)


def apply_preset():
    for k, v in PRESETS.get(st.session_state.preset, {}).items():
        st.session_state[k] = v


def parse_widths(text: str) -> list[int]:
    out = []
    for part in text.replace(";", ",").split(","):
        part = part.strip().lower().rstrip("w")
        if part.isdigit() and int(part) > 0:
            out.append(int(part))
    return out


# ---------------------------------------------------------------------------
# Sidebar - optimisation controls
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header("⚙️ Optimisation settings")
    st.selectbox("Preset", list(PRESETS), key="preset", on_change=apply_preset,
                 help="Pick a starting point, then fine-tune anything below.")

    # ---- Format & quality -------------------------------------------------
    with st.expander("📦 Format & quality", expanded=True):
        fmt_options = ["WebP", "AVIF", "JPEG", "PNG", "Keep original"]
        st.selectbox("Output format", fmt_options, key="fmt",
                     help="WebP is the best default for websites. AVIF is ~20-30% smaller but slower to encode.")
        if st.session_state.fmt == "AVIF" and not opt.avif_supported():
            st.warning("AVIF isn't supported by your Pillow build - WebP will be used instead. "
                       "Upgrade Pillow (`pip install -U pillow`) to enable AVIF.")
        fmt = st.session_state.fmt
        lossless_capable = fmt in ("WebP", "AVIF")
        if lossless_capable:
            st.toggle("Lossless", key="lossless", help="Pixel-perfect, larger files. Good for logos/UI screenshots.")
        lossy = fmt != "PNG" and not (lossless_capable and st.session_state.lossless)
        st.slider("Quality", 1, 100, key="quality", disabled=not lossy,
                  help="75-85 is the sweet spot for photos on the web.")
        if fmt in ("WebP", "AVIF", "Keep original"):
            st.slider("Compression effort", 0, 6, key="effort",
                      help="Higher = smaller files but slower encoding.")
        st.toggle("Target max file size", key="use_target", disabled=not lossy,
                  help="Automatically lowers quality per image until it fits under the limit.")
        if st.session_state.use_target and lossy:
            c1, c2 = st.columns(2)
            c1.number_input("Max KB", 5, 20000, step=10, key="target_kb")
            c2.number_input("Min quality", 1, 95, key="min_quality")
        if fmt == "JPEG":
            st.toggle("Progressive JPEG", key="progressive", help="Loads gradually; usually slightly smaller.")
        if fmt == "PNG":
            st.toggle("Reduce colours (palette PNG)", key="png_quant",
                      help="Huge savings for graphics/illustrations, can band on photos.")
            if st.session_state.png_quant:
                st.slider("Colours", 2, 256, key="png_colors")

    # ---- Size & aspect ratio ---------------------------------------------
    with st.expander("📐 Size & aspect ratio", expanded=True):
        st.radio("Resize mode", list(opt.RESIZE_MODES), key="resize_mode",
                 format_func=lambda m: opt.RESIZE_MODES[m])
        mode = st.session_state.resize_mode

        if mode in ("crop", "pad", "stretch"):
            aspect_opts = list(opt.ASPECT_PRESETS) + ["Custom ratio", "Exact width × height"]
            if st.session_state.aspect not in aspect_opts:
                st.session_state.aspect = aspect_opts[0]
            st.selectbox("Aspect ratio", aspect_opts, key="aspect")
            if st.session_state.aspect == "Custom ratio":
                c1, c2 = st.columns(2)
                c1.number_input("Ratio W", 1, 1000, key="aspect_w")
                c2.number_input("Ratio H", 1, 1000, key="aspect_h")

        if mode != "none":
            c1, c2 = st.columns(2)
            exact = mode in ("crop", "pad", "stretch") and st.session_state.aspect == "Exact width × height"
            w_label = "Max width" if mode == "fit" else "Width"
            c1.number_input(w_label + " (px)", 0, 10000, step=10, key="width", help="0 = no limit / auto")
            if mode == "fit" or exact:
                c2.number_input(("Max height" if mode == "fit" else "Height") + " (px)", 0, 10000,
                                step=10, key="height", help="0 = no limit / auto")
            else:
                if st.session_state.aspect == "Custom ratio":
                    ar = (st.session_state.aspect_w, st.session_state.aspect_h)
                else:
                    ar = opt.ASPECT_PRESETS.get(st.session_state.aspect)
                if ar and st.session_state.width:
                    c2.metric("Height", f"{round(st.session_state.width * ar[1] / ar[0])} px")

        if mode in ("crop", "pad"):
            st.selectbox("Anchor / focal point", list(opt.CROP_ANCHORS), key="anchor",
                         help="Which part of the image to keep when cropping (or where to place it when padding).")
        if mode == "pad":
            st.color_picker("Padding colour", key="pad_color")
        if mode != "none":
            st.toggle("Allow upscaling", key="allow_upscale",
                      help="Off = small images are never enlarged (recommended).")
            st.selectbox("Resampling filter", list(opt.RESAMPLE), key="resample")

    # ---- Responsive sizes -------------------------------------------------
    with st.expander("📱 Responsive sizes (srcset)"):
        st.text_input("Extra widths (comma separated)", key="widths",
                      help="Also export smaller variants, e.g. 480, 768, 1280. Used to build <img srcset>.",
                      disabled=mode == "none")
        st.caption("Each width keeps the same aspect / crop settings. Widths larger than the source are skipped "
                   "unless upscaling is allowed.")

    # ---- Processing -------------------------------------------------------
    with st.expander("🧪 Processing & metadata"):
        st.toggle("Auto-rotate from EXIF", key="auto_orient")
        st.toggle("Strip metadata (EXIF, GPS, camera)", key="strip_metadata",
                  help="Smaller files and protects privacy (removes GPS location).")
        st.toggle("Keep colour profile (ICC)", key="keep_icc",
                  help="Keeps colours accurate for wide-gamut photos. Adds a few KB.")
        st.toggle("Sharpen after downscale", key="sharpen", help="Light unsharp mask to restore crispness.")
        st.toggle("Flatten transparency", key="flatten",
                  help="Replace transparent areas with a solid colour (always done for JPEG).")
        if st.session_state.flatten or fmt == "JPEG":
            st.color_picker("Background colour", key="background")
        st.toggle("Keep original if optimised is larger", key="skip_if_larger",
                  help="Only applies when the image wasn't resized.")

    # ---- Naming -----------------------------------------------------------
    with st.expander("🏷️ File naming"):
        st.toggle("SEO-friendly names (lowercase-hyphens)", key="slugify")
        c1, c2 = st.columns(2)
        c1.text_input("Prefix", key="prefix")
        c2.text_input("Suffix", key="suffix")
        st.toggle("Append dimensions (name-1200x675)", key="add_dims")
        st.toggle("Keep folder structure", key="keep_folders")
        if not st.session_state.add_dims and st.session_state.widths.strip():
            st.warning("Responsive variants need dimensions in the name or they'll overwrite each other.")


def build_settings() -> opt.Settings:
    ss = st.session_state
    mode = ss.resize_mode
    aspect = None
    height = ss.height or None
    if mode in ("crop", "pad", "stretch"):
        if ss.aspect == "Custom ratio":
            aspect = (int(ss.aspect_w), int(ss.aspect_h))
            height = None
        elif ss.aspect == "Exact width × height":
            aspect = None
        else:
            aspect = opt.ASPECT_PRESETS[ss.aspect]
            height = None
    fmt = ss.fmt
    lossless = ss.lossless and fmt in ("WebP", "AVIF")
    return opt.Settings(
        output_format=fmt,
        quality=int(ss.quality),
        lossless=lossless,
        effort=int(ss.effort),
        target_kb=int(ss.target_kb) if ss.use_target else None,
        min_quality=int(ss.min_quality),
        resize_mode=mode,
        width=int(ss.width) or None,
        height=height,
        aspect=aspect,
        crop_anchor=opt.CROP_ANCHORS[ss.anchor],
        pad_color=ss.pad_color,
        allow_upscale=ss.allow_upscale,
        resample=ss.resample,
        widths=parse_widths(ss.widths) if mode != "none" else [],
        auto_orient=ss.auto_orient,
        strip_metadata=ss.strip_metadata,
        keep_icc=ss.keep_icc,
        sharpen=ss.sharpen,
        flatten_transparency=ss.flatten,
        background=ss.background,
        progressive_jpeg=ss.progressive,
        png_colors=int(ss.png_colors) if (fmt == "PNG" and ss.png_quant) else None,
        skip_if_larger=ss.skip_if_larger,
        slugify_names=ss.slugify,
        prefix=ss.prefix,
        suffix=ss.suffix,
        add_dimensions=ss.add_dims,
        keep_folders=ss.keep_folders,
    )


settings = build_settings()

# ---------------------------------------------------------------------------
# Main area - inputs
# ---------------------------------------------------------------------------
st.title("🖼️ Web Image Optimiser")
st.caption("Bulk resize, crop and compress images for fast websites. "
           "Configure everything in the sidebar, preview a file, then process the batch.")

tab_upload, tab_folder = st.tabs(["⬆️ Upload files", "📁 Local folder"])

sources: list[tuple[str, bytes]] = []
with tab_upload:
    uploads = st.file_uploader(
        "Drop images or a .zip of images",
        type=[e.lstrip(".") for e in opt.INPUT_EXTENSIONS] + ["zip"],
        accept_multiple_files=True,
    )
    for up in uploads or []:
        data = up.getvalue()
        if up.name.lower().endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                for info in zf.infolist():
                    n = info.filename
                    if info.is_dir() or "__MACOSX" in n or os.path.basename(n).startswith("."):
                        continue
                    if n.lower().endswith(opt.INPUT_EXTENSIONS):
                        sources.append((n, zf.read(info)))
        else:
            sources.append((up.name, data))

with tab_folder:
    c1, c2 = st.columns(2)
    in_dir = c1.text_input("Input folder", os.path.join(APP_DIR, "input"))
    out_dir = c2.text_input("Output folder (files are written here)", os.path.join(APP_DIR, "output"))
    use_folder = st.toggle("Use this folder instead of uploads", value=not uploads)
    if use_folder:
        if os.path.isdir(in_dir):
            found = list(opt.iter_folder(in_dir))
            st.caption(f"Found **{len(found)}** supported image(s) in the folder.")
            if found:
                sources = [(rel, open(full, "rb").read()) for full, rel in found]
        else:
            st.error("Input folder does not exist.")

if not sources:
    st.info("Upload some images (or a zip), or point to a local folder to get started.")
    st.stop()

# ---------------------------------------------------------------------------
# Live preview of one image
# ---------------------------------------------------------------------------
st.subheader(f"🔍 Preview  ·  {len(sources)} image(s) queued")
names = [n for n, _ in sources]
sel = st.selectbox("Preview image", names, label_visibility="collapsed")
src_bytes = dict(sources)[sel]
preview = opt.process(src_bytes, sel, settings)
main_res = preview[0] if preview else None

if main_res and main_res.error:
    st.error(f"{sel}: {main_res.error}")
elif main_res:
    c1, c2 = st.columns(2)
    with c1:
        st.markdown(f"**Original** · {main_res.original_size[0]}×{main_res.original_size[1]} · "
                    f"{opt.human_bytes(main_res.original_bytes)}")
        st.image(src_bytes, width="stretch")
    with c2:
        delta = main_res.saving_pct
        st.markdown(f"**Optimised** · {main_res.output_size[0]}×{main_res.output_size[1]} · "
                    f"{opt.human_bytes(main_res.output_bytes)} · "
                    f"{'🟢' if delta > 0 else '🔴'} {abs(delta):.0f}% {'smaller' if delta >= 0 else 'larger'}"
                    + (f" · q{main_res.quality_used}" if main_res.quality_used else ""))
        try:
            st.image(main_res.data, width="stretch")
        except Exception:  # browsers / Streamlit may not render AVIF
            st.image(Image.open(io.BytesIO(main_res.data)), width="stretch")
        if main_res.note:
            st.caption(f"ℹ️ {main_res.note}")
    if len(preview) > 1:
        st.caption("Responsive variants: " + " · ".join(
            f"{r.output_size[0]}×{r.output_size[1]} ({opt.human_bytes(r.output_bytes)})" for r in preview))

# ---------------------------------------------------------------------------
# Batch processing
# ---------------------------------------------------------------------------
st.divider()
c1, c2, c3 = st.columns([1, 1, 2])
run = c1.button(f"🚀 Optimise {len(sources)} image(s)", type="primary", width="stretch")
write_disk = c2.toggle("Also save to output folder", value=use_folder)

if run:
    started = time.time()
    progress = st.progress(0.0, text="Starting…")
    all_results: list[opt.Result] = []
    workers = min(8, (os.cpu_count() or 2))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(opt.process, data, name, settings) for name, data in sources]
        for i, fut in enumerate(futures, 1):
            all_results.extend(fut.result())
            progress.progress(i / len(futures), text=f"Processed {i}/{len(futures)}")
    progress.empty()

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_STORED) as zf:  # images are already compressed
        for r in all_results:
            if r.data:
                zf.writestr(r.output_name, r.data)

    saved_to = None
    if write_disk:
        for r in all_results:
            if r.data:
                path = os.path.join(out_dir, r.output_name)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as f:
                    f.write(r.data)
        saved_to = out_dir

    st.session_state.batch = dict(results=all_results, zip=zip_buf.getvalue(),
                                  seconds=time.time() - started, saved_to=saved_to)

batch = st.session_state.get("batch")
if batch:
    results: list[opt.Result] = batch["results"]
    ok = [r for r in results if not r.error]
    failed = [r for r in results if r.error]
    # Count originals once (an image can produce several variants)
    orig_total = sum({r.source: r.original_bytes for r in ok}.values())
    primary = {}
    for r in ok:
        primary.setdefault(r.source, r)  # first result = main size
    main_total = sum(r.output_bytes for r in primary.values())
    all_total = sum(r.output_bytes for r in ok)

    st.subheader("✅ Results")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Images", len(primary), f"{len(ok)} files written" if len(ok) != len(primary) else None,
              delta_color="off")
    m2.metric("Original size", opt.human_bytes(orig_total))
    m3.metric("Optimised (main size)", opt.human_bytes(main_total),
              f"-{(1 - main_total / orig_total) * 100:.0f}%" if orig_total else None, delta_color="inverse")
    m4.metric("Time", f"{batch['seconds']:.1f}s")

    st.download_button(f"⬇️ Download all ({opt.human_bytes(all_total)} zip)", batch["zip"],
                       file_name="optimised-images.zip", mime="application/zip", type="primary")
    if batch["saved_to"]:
        st.success(f"Saved to `{batch['saved_to']}`")
    if failed:
        st.error(f"{len(failed)} file(s) failed:\n\n" + "\n".join(f"- {r.source}: {r.error}" for r in failed))

    df = pd.DataFrame([{
        "Source": r.source,
        "Output": r.output_name,
        "Original": f"{r.original_size[0]}×{r.original_size[1]}",
        "New": f"{r.output_size[0]}×{r.output_size[1]}",
        "Before KB": round(r.original_bytes / 1024, 1),
        "After KB": round(r.output_bytes / 1024, 1),
        "Saved %": round(r.saving_pct, 1),
        "Quality": r.quality_used,
        "Note": r.note,
    } for r in ok])
    st.dataframe(df, width="stretch", hide_index=True,
                 column_config={"Saved %": st.column_config.ProgressColumn(
                     "Saved %", min_value=0, max_value=100, format="%.0f%%")})
    st.download_button("⬇️ Report (CSV)", df.to_csv(index=False), "optimisation-report.csv", "text/csv")

    with st.expander("🧩 HTML `<img>` snippets (responsive srcset)"):
        c1, c2 = st.columns(2)
        url_prefix = c1.text_input("Image URL prefix", "/images/")
        sizes_attr = c2.text_input("sizes attribute", "(max-width: 768px) 100vw, 1200px")
        groups = defaultdict(list)
        for r in ok:
            groups[r.source].append(r)
        snippets = []
        for src, rs in groups.items():
            alt = os.path.splitext(os.path.basename(src))[0].replace("-", " ").replace("_", " ")
            snippets.append(opt.srcset_snippet(rs, url_prefix, alt, sizes_attr))
        st.code("\n\n".join(snippets), language="html")
