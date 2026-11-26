# Web Image Optimiser

Bulk resize, crop and compress images for websites. Drop in a batch of photos and get back small, web-ready files (WebP, AVIF, JPEG or PNG) with consistent sizes, SEO-friendly file names and responsive variants. You can also get ready-to-paste `<img srcset>` HTML.

It comes with a **browser interface** (Streamlit) for day-to-day use and a **command-line tool** for scripted batches.

---

## 1. Install (one time)

### Requirements
- **Python 3.10 or newer**. Check it with `py --version` (Windows) or `python3 --version` (macOS/Linux).
  If you don't have it, download it from [python.org](https://www.python.org/downloads/). On Windows, tick **"Add python.exe to PATH"** during setup.
- **Git** (optional). Without it, download the repo as a ZIP and unzip it.

### Steps

**Windows: easiest way**

Clone or unzip the repo, then **double-click `run.bat`**. The first time, it sets everything up (takes about a minute). After that it opens the app straight away.

**Windows: manual (PowerShell)**
```powershell
git clone https://github.com/WagadaDigital/image-optimiser.git image-optimiser
cd image-optimiser
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

**macOS / Linux**
```bash
git clone https://github.com/WagadaDigital/image-optimiser.git image-optimiser
cd image-optimiser
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

**Optional: iPhone HEIC photos.** To open `.heic` files, also run `pip install pillow-heif`.

---

## 2. Run the app

**Windows:** double-click **`run.bat`**, or open a terminal in the project folder and run:
```powershell
.venv\Scripts\python -m streamlit run app.py
```

> ⚠️ **On Windows, use `python -m streamlit`, not plain `streamlit run`.**
> Windows Smart App Control / Defender often blocks the unsigned `streamlit.exe` launcher that pip creates. You get an **"Action blocked"** or "Access denied" error. Running it through Python (which is signed) avoids this.

**macOS / Linux**
```bash
source .venv/bin/activate
streamlit run app.py
```

Your browser opens at **http://localhost:8501**. To stop the app, press `Ctrl+C` in the terminal.

---

## 3. How to use it

1. **Pick a preset** in the left sidebar. It gives you a starting point:

   | Preset | Result |
   |---|---|
   | Hero / banner | 1920×1080, cropped to 16:9, plus 768 and 1280 variants |
   | Blog / content image | Max 1200 px wide, aspect kept, plus 480 and 800 variants |
   | Social share / Open Graph | 1200×630 JPEG (for LinkedIn, Facebook, X previews) |
   | Product | 1000×1000 square, padded with white (nothing cropped) |
   | Thumbnail | 400×400 square crop |
   | Compress only | Same size and format, just smaller files |

2. **Fine-tune** any setting in the sidebar (see the next section).
3. **Add images.** You can either:
   - **Upload files:** drag and drop images or a `.zip` of images.
   - **Local folder:** point to a folder on your machine. Subfolders are included. By default this is the `input/` folder.
4. **Check the preview.** It shows the original and the optimised version side by side, with file sizes and the % saved. It updates live when you change settings. Use the dropdown to preview a different image.
5. **Click "Optimise".** When the batch finishes you can:
   - Download everything as a **ZIP**.
   - Turn on **"Also save to output folder"** to write the files straight to `output/` (or a folder you choose).
   - Download a **CSV report** of the savings for each file.
   - Copy the **HTML `<img>` snippets** with `srcset`, `width`, `height` and lazy loading already filled in.

---

## 4. Settings explained

### Format & quality
| Setting | What it does | Tip |
|---|---|---|
| Output format | WebP, AVIF, JPEG, PNG or keep original | **WebP** is the best default. **AVIF** is 20–30% smaller but slower to encode. Use **JPEG** for social/OG images. |
| Quality | 1–100 | **75–85** is the sweet spot for photos. |
| Lossless | Pixel-perfect WebP/AVIF | For logos, icons and UI screenshots. |
| Compression effort | 0–6 | Higher means smaller files but slower processing. 4 is a good balance. |
| Target max file size | Lowers quality per image until it fits under X KB | Set a minimum quality so images never look bad. |
| Reduce colours (PNG) | Palette PNG, up to 256 colours | Very large savings for flat graphics. Can show banding on photos. |

### Size & aspect ratio
| Mode | Behaviour |
|---|---|
| Keep original dimensions | No resizing |
| Fit inside box | Shrinks the image to fit a max width/height. Aspect is kept and nothing is cropped. |
| Crop to aspect ratio | Fills the exact size and trims the edges. **Anchor** picks which part to keep (center, top, bottom-left…). |
| Pad to aspect ratio | Fits the whole image and fills the empty space with a colour. Nothing is cropped. |
| Stretch | Forces the exact size (distorts the image) |

- **Aspect ratio:** 16:9, 4:3, 3:2, 1:1, 4:5, 2:3, 9:16, 21:9, 1.91:1 (Open Graph), a custom ratio, or an exact width × height.
- **Allow upscaling:** off by default, so small images are never enlarged and blurred.

### Responsive sizes (srcset)
Add extra widths, e.g. `480, 768, 1280`. Each image is also exported at those widths with the same crop settings. Widths larger than the original image are skipped.

### Processing & metadata
- **Auto-rotate from EXIF:** fixes phone photos that would otherwise appear sideways.
- **Strip metadata:** removes camera data and **GPS location**. Keep this on for privacy and smaller files.
- **Keep colour profile (ICC):** keeps colours accurate. Adds a few KB.
- **Sharpen after downscale:** a light sharpen that restores crispness after shrinking.
- **Flatten transparency:** replaces transparent areas with a solid colour. This always happens for JPEG.
- **Keep original if optimised is larger:** a safety net for files that were already well optimised.

### File naming
- **SEO-friendly names:** `My Photo É.JPG` becomes `my-photo-e.webp`.
- **Prefix / suffix:** e.g. `acme-` gives `acme-my-photo-e.webp`.
- **Append dimensions:** `my-photo-e-1200x675.webp`. Keep this on when exporting responsive sizes, otherwise the files overwrite each other.
- **Keep folder structure:** subfolders in the input are recreated in the output.

---

## 5. Command line (optional)

`main.py` uses the same engine without the UI. It reads `input/` and writes `output/` by default. Activate the virtual environment first.

```bash
# Default: WebP, max 1200 px wide
python main.py

# Hero banners: 1920×1080 crop + responsive variants
python main.py --mode crop --aspect 16:9 --width 1920 --widths 768,1280

# AVIF, each file under 150 KB
python main.py --format avif --quality 60 --target-kb 150

# Open Graph images
python main.py --mode crop --aspect 1.91:1 --width 1200 --format jpeg

# Compress only, keep size and format
python main.py --mode none --format keep

# Custom folders
python main.py -i "C:\path\to\photos" -o "C:\path\to\web-ready"
```

Run `python main.py --help` to see all options.

---

## 6. Project structure

```
image-optimiser/
├── app.py              # Streamlit interface
├── optimizer.py        # Image processing engine (shared by app and CLI)
├── main.py             # Command-line tool
├── requirements.txt    # Python dependencies
├── .streamlit/         # App config (upload limit, theme)
├── input/              # Default folder for source images
└── output/             # Default folder for optimised images
```

---

## 7. Troubleshooting

| Problem | Fix |
|---|---|
| `py` / `python` not found | Install Python from python.org and tick "Add to PATH". Then open a new terminal. |
| **"Action blocked"** / "Access denied" when running `streamlit` (Windows) | Windows is blocking the unsigned `streamlit.exe`. Use `run.bat` or `.venv\Scripts\python -m streamlit run app.py` instead. |
| `streamlit` not recognised | Use `.venv\Scripts\python -m streamlit run app.py` (Windows). On macOS/Linux, activate the environment first: `source .venv/bin/activate`. |
| "running scripts is disabled" (PowerShell) | You don't need to activate the environment. Use the `.venv\Scripts\python -m ...` commands. Or run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once. |
| AVIF warning in the sidebar | Upgrade Pillow: `pip install -U pillow`. Until then, files are saved as WebP. |
| AVIF preview doesn't show | Some browsers can't display AVIF inline. The files themselves are fine. |
| Upload too large | The limit is 2 GB per upload (set in `.streamlit/config.toml`). For huge batches, use the **Local folder** tab instead. |
| Port 8501 already in use | Run `streamlit run app.py --server.port 8502` |
| `.heic` files are ignored | Run `pip install pillow-heif` |
