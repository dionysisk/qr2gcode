# qr2gcode

Turn any URL or text into a **QR code PNG** plus a **printable model** — either
single-color G-code, or multi-body STL/3MF for AMS/MMU multi-color printing.

Every output is a flat base plate with the dark QR modules raised on top. Dark
modules on a light base scan reliably; a same-color raised QR does not.

Built for printing scannable menu QR codes (e.g. for KefaloniaMenus table tents),
but works for any URL or text.

## Install

```sh
pip install -r requirements.txt
```

## Which format?

| You have… | Use | Command |
|---|---|---|
| A basic printer, one color | `--format gcode` (default) | ready-to-print `.gcode` |
| A basic printer, willing to swap once | `--format gcode --swap` | `.gcode` with an M600 pause |
| **AMS / MMU (Bambu, Prusa, Orca)** | `--format 3mf` or `stl` | import + assign 2 filaments in slicer |

## Usage

```sh
# Single-color G-code (default)
python qr2gcode.py "https://taverna-nikos.kefaloniamenus.eu" --size 90 --error l -o taverna

# Manual one-time color swap via M600 pause
python qr2gcode.py "https://taverna-nikos.kefaloniamenus.eu" --swap -o taverna

# Multi-color for AMS/MMU — Bambu/Orca native 3MF
python qr2gcode.py "https://taverna-nikos.kefaloniamenus.eu" --size 90 --error l --format 3mf -o taverna

# Everything at once
python qr2gcode.py "https://taverna-nikos.kefaloniamenus.eu" --format all -o taverna
```

## AMS / MMU multi-color (recommended)

Raw G-code can't drive an AMS — tool changes need slicer-managed loading and
purge/flush volumes. So for multi-color, qr2gcode exports **geometry** and lets
your slicer do what it's good at.

The model has **two separate bodies**: the base plate and the raised modules.

**With 3MF (Bambu Studio / OrcaSlicer):**
1. `--format 3mf` → produces `taverna.3mf`
2. Open it in Bambu Studio or OrcaSlicer — both bodies load pre-aligned, with
   base and module colors already tagged (`--base-color` / `--module-color`)
3. Confirm/assign an AMS filament to each body
4. Slice — the slicer handles all tool changes and purging automatically

**With STL (any slicer, incl. PrusaSlicer / MMU):**
1. `--format stl` → produces `taverna_base.stl` + `taverna_modules.stl`
2. Import both; they share an origin so they drop in aligned (in PrusaSlicer,
   select both → right-click → "Assemble" or add as parts of one object)
3. Assign a different filament/extruder to each part
4. Slice

## Single-color / manual swap

1. Load your **base** color (e.g. white PLA)
2. Print with `--swap`
3. The printer pauses (`M600`) after the base plate finishes
4. Swap to your **module** color (e.g. black PLA)
5. Resume — the dark modules print on top

If your firmware doesn't support `M600`, most printers let you insert a manual
pause at a layer height; the base finishes at `--base-height` mm.

## Key options

| Flag | Default | Meaning |
|---|---|---|
| `--format` | gcode | `gcode`, `stl`, `3mf`, or `all` |
| `--size` | 60 | Printed width in mm |
| `--error` | m | QR error correction: `l` (smallest) → `h` (most robust) |
| `--base-height` | 1.2 | Base plate thickness (mm) |
| `--module-height` | 0.8 | Raised dark-module thickness (mm) |
| `--base-color` | #FFFFFF | Base body color tag in 3MF |
| `--module-color` | #000000 | Module body color tag in 3MF |
| `--swap` | off | G-code only: insert M600 pause for a second color |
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
2. **G-code path:** the base plate is printed as perimeters + raster infill;
   each dark module is a raster-filled square printed on top for `--module-height`
   mm. Extrusion is computed from bead volume ÷ filament cross-section, so the
   filament estimate and flow are physically grounded.
3. **Mesh path (STL/3MF):** two solid bodies are built — the base box and the
   union of module boxes. Adjacent modules overlap by a 0.01 mm epsilon so they
   union cleanly in the slicer (no coincident faces). The 3MF tags each body with
   a display color so Bambu Studio / OrcaSlicer show them ready to assign filaments.

## Notes / caveats

- The G-code is generated directly and not yet validated on hardware — preview it
  in your slicer or a viewer like [gcode.ws](https://gcode.ws) before a real run,
  and adjust temps/bed size for your machine.
- The STL base is watertight; the modules body is a set of individually-manifold
  boxes with epsilon overlap, which all tested slicers union without issue.
