# qr2gcode

Turn any URL or text into a **QR code PNG** and **printable FDM G-code**.

The G-code prints a flat base plate with the dark QR modules raised on top. With
`--swap`, an `M600` pause is inserted between the base and the modules so you can
switch to a contrasting filament — dark modules on a light base scan reliably.

Built for printing scannable menu QR codes (e.g. for KefaloniaMenus table tents),
but works for any URL or text.

## Install

```sh
pip install -r requirements.txt
```

## Usage

```sh
# Basic — 60mm QR, single color
python qr2gcode.py "https://taverna-nikos.kefaloniamenus.eu"

# Recommended for scannability — bigger, low error correction, color swap
python qr2gcode.py "https://taverna-nikos.kefaloniamenus.eu" --size 90 --error l --swap -o taverna
```

This writes `taverna.png` (preview) and `taverna.gcode` (ready to print).

## Two-color printing (recommended)

1. Load your **base** color (e.g. white PLA)
2. Print with `--swap`
3. The printer pauses (`M600`) after the base plate finishes
4. Swap to your **module** color (e.g. black PLA)
5. Resume — the dark modules print on top

If your firmware doesn't support `M600`, most slicers/printers let you insert a
manual pause at a layer height; the base finishes at `--base-height` mm.

## Key options

| Flag | Default | Meaning |
|---|---|---|
| `--size` | 60 | Printed width in mm |
| `--error` | m | QR error correction: `l` (smallest) → `h` (most robust) |
| `--base-height` | 1.2 | Base plate thickness (mm) |
| `--module-height` | 0.8 | Raised dark-module thickness (mm) |
| `--swap` | off | Insert M600 pause for a second color |
| `--layer-height` | 0.2 | Print layer height (mm) |
| `--line-width` | 0.4 | Extrusion width (nozzle diameter) |
| `--nozzle-temp` | 210 | Hotend temp (PLA) |
| `--bed-temp` | 60 | Bed temp (PLA) |
| `--bed-x` / `--bed-y` | 220 | Bed size, for centering |

Run `python qr2gcode.py --help` for the full list.

## Scannability tips

- The tool warns if the **module pitch drops below 2 mm** — small modules print
  mushy and phones struggle to read them.
- To increase pitch: raise `--size`, or lower `--error` (fewer modules), or shorten
  the URL (a subdomain like `nikos.kefaloniamenus.eu` encodes smaller than a long path).
- Always print with a color swap for real-world use. A single-color QR (raised but
  same color as base) relies purely on shadow and is unreliable under flat lighting.

## How it works

1. `segno` generates the QR matrix (pure Python, no external services).
2. The base plate is printed as perimeters + raster infill.
3. Each dark module is a small raster-filled square, printed on top for
   `--module-height` mm across the needed layers.
4. Extrusion is computed from bead volume ÷ filament cross-section, so the
   filament estimate and flow are physically grounded.
