#!/usr/bin/env python3
"""
qr2gcode — turn a URL (or any text) into:
  1. a QR code PNG preview, and
  2. a printable model of it — flat base plate + raised dark modules — as either
     single-color FDM G-code, or multi-body STL / 3MF for AMS/MMU printing.

For single-color prints, --swap inserts an M600 pause between the base and the
modules so you can change to a contrasting filament. For AMS/MMU, export STL or
3MF and assign one filament to the base body and another to the modules body in
your slicer — the slicer handles tool changes and purging.

Pure-Python. Only dependency: segno  (pip install segno)

Examples:
  python qr2gcode.py "https://x.kefaloniamenus.eu"                    # G-code
  python qr2gcode.py "https://x.kefaloniamenus.eu" --swap             # + M600 pause
  python qr2gcode.py "https://x.kefaloniamenus.eu" --format 3mf       # AMS/Bambu
"""

import argparse
import math
import sys

try:
    import segno
except ImportError:
    sys.exit("Missing dependency. Run:  pip install segno")

import mesh_export


# ─────────────────────────────────────────────────────────────────────────────
# QR generation
# ─────────────────────────────────────────────────────────────────────────────

def build_matrix(data, error, border):
    """Return a 2D list of 0/1 ints for the QR code (1 = dark module)."""
    qr = segno.make(data, error=error)
    # segno yields rows of bools/ints; include the quiet-zone border.
    rows = [list(row) for row in qr.matrix_iter(scale=1, border=border)]
    return [[int(bool(v)) for v in row] for row in rows], qr


def save_png(qr, path, border, scale=10):
    qr.save(path, scale=scale, border=border, kind="png")


# ─────────────────────────────────────────────────────────────────────────────
# G-code helpers
# ─────────────────────────────────────────────────────────────────────────────

FILAMENT_DIAMETER = 1.75
FILAMENT_AREA = math.pi * (FILAMENT_DIAMETER / 2) ** 2


class GcodeWriter:
    def __init__(self, layer_height, line_width, feed_print, feed_travel, flow):
        self.lines = []
        self.layer_height = layer_height
        self.line_width = line_width
        self.feed_print = feed_print          # mm/min
        self.feed_travel = feed_travel        # mm/min
        self.flow = flow                      # multiplier
        self.e = 0.0                          # absolute extruder position
        self.x = 0.0
        self.y = 0.0
        self.z = 0.0

    def cmd(self, line):
        self.lines.append(line)

    def comment(self, text):
        self.lines.append(f"; {text}")

    def _extrusion_for(self, dist):
        # Volume of the deposited bead / filament cross-section.
        vol = dist * self.line_width * self.layer_height
        return (vol / FILAMENT_AREA) * self.flow

    def travel(self, x, y):
        self.cmd(f"G0 F{self.feed_travel:.0f} X{x:.3f} Y{y:.3f}")
        self.x, self.y = x, y

    def extrude_to(self, x, y):
        dist = math.hypot(x - self.x, y - self.y)
        if dist <= 1e-9:
            return
        self.e += self._extrusion_for(dist)
        self.cmd(f"G1 F{self.feed_print:.0f} X{x:.3f} Y{y:.3f} E{self.e:.5f}")
        self.x, self.y = x, y

    def lift_to(self, z):
        self.z = z
        self.cmd(f"G0 Z{z:.3f}")

    def retract(self, amount=1.0, speed=2400):
        self.e -= amount
        self.cmd(f"G1 F{speed} E{self.e:.5f}")

    def unretract(self, amount=1.0, speed=2400):
        self.e += amount
        self.cmd(f"G1 F{speed} E{self.e:.5f}")


def raster_fill(g, x0, y0, x1, y1, line_width, retract_before_travel=True):
    """Fill an axis-aligned rectangle [x0,x1]x[y0,y1] with parallel X lines."""
    if x1 <= x0 or y1 <= y0:
        return
    # Inset by half a line so the deposited beads stay inside the region.
    half = line_width / 2.0
    x0i, x1i = x0 + half, x1 - half
    y0i, y1i = y0 + half, y1 - half
    if x1i < x0i:
        x0i = x1i = (x0 + x1) / 2.0
    if y1i < y0i:
        y0i = y1i = (y0 + y1) / 2.0

    # Number of passes needed to cover the height with the given line width.
    span = y1i - y0i
    passes = max(1, int(math.ceil(span / line_width)) + 1)
    if passes == 1:
        ys = [y0i]
    else:
        step = span / (passes - 1)
        ys = [y0i + i * step for i in range(passes)]

    g.travel(x0i, ys[0])
    if retract_before_travel:
        g.unretract()
    left_to_right = True
    for y in ys:
        if left_to_right:
            g.extrude_to(x0i, y)
            g.extrude_to(x1i, y)
        else:
            g.extrude_to(x1i, y)
            g.extrude_to(x0i, y)
        left_to_right = not left_to_right
    if retract_before_travel:
        g.retract()


def perimeter(g, x0, y0, x1, y1):
    g.travel(x0, y0)
    g.unretract()
    g.extrude_to(x1, y0)
    g.extrude_to(x1, y1)
    g.extrude_to(x0, y1)
    g.extrude_to(x0, y0)
    g.retract()


# ─────────────────────────────────────────────────────────────────────────────
# Main G-code assembly
# ─────────────────────────────────────────────────────────────────────────────

def generate_gcode(matrix, opts):
    n = len(matrix)
    module = opts.size / n                      # mm per module
    total = opts.size

    # Center on the bed.
    ox = (opts.bed_x - total) / 2.0
    oy = (opts.bed_y - total) / 2.0

    base_layers = max(1, round(opts.base_height / opts.layer_height))
    mod_layers = max(1, round(opts.module_height / opts.layer_height))

    g = GcodeWriter(opts.layer_height, opts.line_width,
                    opts.feed_print, opts.feed_travel, opts.flow)

    # ── Start sequence ──
    g.comment(f"qr2gcode - {n}x{n} modules, {opts.size}mm, "
              f"base {opts.base_height}mm + modules {opts.module_height}mm")
    g.comment(f"data: {opts.data}")
    g.cmd("M82")                                  # absolute extrusion
    g.cmd("G21")                                  # mm units
    g.cmd("G90")                                  # absolute positioning
    g.cmd(f"M104 S{opts.nozzle_temp}")
    g.cmd(f"M140 S{opts.bed_temp}")
    g.cmd(f"M190 S{opts.bed_temp}")
    g.cmd(f"M109 S{opts.nozzle_temp}")
    g.cmd("G28")                                  # home all
    g.cmd("G92 E0")                               # reset extruder
    g.e = 0.0

    # ── Base plate ──
    z = 0.0
    for layer in range(base_layers):
        z = round((layer + 1) * opts.layer_height, 4)
        g.comment(f"base layer {layer + 1}/{base_layers}  z={z}")
        g.lift_to(z)
        # two perimeter loops then raster fill
        perimeter(g, ox, oy, ox + total, oy + total)
        inset = opts.line_width
        perimeter(g, ox + inset, oy + inset,
                  ox + total - inset, oy + total - inset)
        raster_fill(g, ox + inset, oy + inset,
                    ox + total - inset, oy + total - inset, opts.line_width)

    base_top_z = z

    # ── Optional color swap ──
    if opts.swap:
        g.comment("filament swap for dark modules")
        g.retract()
        g.lift_to(base_top_z + 5)
        g.cmd("M600")                             # pause + change filament

    # ── Dark modules ──
    # QR convention: matrix[row][col], row 0 at top. Flip Y so the printed
    # part matches the on-screen orientation when read from above.
    for mlayer in range(mod_layers):
        z = round(base_top_z + (mlayer + 1) * opts.layer_height, 4)
        g.comment(f"module layer {mlayer + 1}/{mod_layers}  z={z}")
        g.lift_to(z)
        for row in range(n):
            for col in range(n):
                if not matrix[row][col]:
                    continue
                cx0 = ox + col * module
                cx1 = cx0 + module
                # flip Y
                cy0 = oy + (n - 1 - row) * module
                cy1 = cy0 + module
                raster_fill(g, cx0, cy0, cx1, cy1, opts.line_width)

    # ── End sequence ──
    g.comment("end")
    g.retract(amount=3)
    g.lift_to(z + 10)
    g.cmd(f"M104 S0")
    g.cmd(f"M140 S0")
    g.cmd("M84")                                  # motors off
    filament_mm = g.e
    filament_m = filament_mm / 1000.0
    filament_g = (filament_mm * FILAMENT_AREA / 1000.0) * opts.density
    g.comment(f"estimated filament: {filament_m:.2f} m  (~{filament_g:.1f} g)")

    return "\n".join(g.lines) + "\n", filament_m, filament_g


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────

def main():
    p = argparse.ArgumentParser(
        description="Generate a QR code PNG and printable FDM G-code.")
    p.add_argument("data", help="URL or text to encode")
    p.add_argument("-o", "--out", default="qr", help="output basename (default: qr)")

    # QR options
    p.add_argument("--error", default="m", choices=["l", "m", "q", "h"],
                   help="QR error correction: l/m/q/h (default: m)")
    p.add_argument("--border", type=int, default=4,
                   help="quiet-zone border in modules (default: 4)")

    # Physical size
    p.add_argument("--size", type=float, default=60.0,
                   help="printed QR width in mm (default: 60)")
    p.add_argument("--base-height", type=float, default=1.2,
                   help="base plate thickness in mm (default: 1.2)")
    p.add_argument("--module-height", type=float, default=0.8,
                   help="raised dark-module thickness in mm (default: 0.8)")

    # Printer / slicing
    p.add_argument("--layer-height", type=float, default=0.2)
    p.add_argument("--line-width", type=float, default=0.4)
    p.add_argument("--nozzle-temp", type=int, default=210)
    p.add_argument("--bed-temp", type=int, default=60)
    p.add_argument("--feed-print", type=float, default=1800, help="mm/min")
    p.add_argument("--feed-travel", type=float, default=6000, help="mm/min")
    p.add_argument("--flow", type=float, default=1.0)
    p.add_argument("--bed-x", type=float, default=220.0)
    p.add_argument("--bed-y", type=float, default=220.0)
    p.add_argument("--density", type=float, default=1.24,
                   help="filament density g/cm^3 (PLA ~1.24)")

    # Output formats
    p.add_argument("--format", default="gcode",
                   choices=["gcode", "stl", "3mf", "all"],
                   help="output format. gcode=single-color print; "
                        "stl/3mf=multi-body geometry for AMS/MMU (assign colors "
                        "in your slicer); all=everything (default: gcode)")

    # Colors for 3MF display (base plate + dark modules)
    p.add_argument("--base-color", default="#FFFFFF",
                   help="base plate color for 3MF (default: #FFFFFF)")
    p.add_argument("--module-color", default="#000000",
                   help="module color for 3MF (default: #000000)")

    # Behavior
    p.add_argument("--swap", action="store_true",
                   help="G-code only: insert M600 pause for a contrasting module color")
    p.add_argument("--no-png", action="store_true", help="skip PNG preview")

    opts = p.parse_args()

    matrix, qr = build_matrix(opts.data, opts.error, opts.border)
    n = len(matrix)
    module_mm = opts.size / n

    if not opts.no_png:
        png_path = f"{opts.out}.png"
        save_png(qr, png_path, opts.border)
        print(f"[ok] QR preview  -> {png_path}")

    want = {opts.format} if opts.format != "all" else {"gcode", "stl", "3mf"}
    fil_m = fil_g = None

    # G-code (single-color print path)
    if "gcode" in want:
        gcode, fil_m, fil_g = generate_gcode(matrix, opts)
        with open(f"{opts.out}.gcode", "w") as f:
            f.write(gcode)
        print(f"[ok] G-code      -> {opts.out}.gcode")

    # Mesh geometry (multi-body, for AMS/MMU via slicer)
    if want & {"stl", "3mf"}:
        bodies = mesh_export.build_bodies(
            matrix, opts.size, opts.base_height, opts.module_height,
            opts.bed_x, opts.bed_y)

        if "stl" in want:
            mesh_export.write_stl_binary(f"{opts.out}_base.stl", *bodies["base"])
            mesh_export.write_stl_binary(f"{opts.out}_modules.stl", *bodies["modules"])
            print(f"[ok] STL (base)  -> {opts.out}_base.stl")
            print(f"[ok] STL (mods)  -> {opts.out}_modules.stl")

        if "3mf" in want:
            mesh_export.write_3mf(
                f"{opts.out}.3mf", bodies,
                {"base": opts.base_color, "modules": opts.module_color})
            print(f"[ok] 3MF         -> {opts.out}.3mf")

    print()
    print(f"  modules       {n} x {n}")
    print(f"  printed size  {opts.size} x {opts.size} mm")
    print(f"  module pitch  {module_mm:.2f} mm  "
          f"({'OK' if module_mm >= 2.0 else 'WARNING: <2mm may not scan'})")
    print(f"  total height  {opts.base_height + opts.module_height:.2f} mm")
    if fil_m is not None:
        print(f"  color swap    {'yes (M600)' if opts.swap else 'no'}")
        print(f"  est filament  {fil_m:.2f} m  (~{fil_g:.1f} g)")
    if want & {"stl", "3mf"}:
        print(f"  bodies        base + modules (assign 2 filaments in slicer)")
    if module_mm < 2.0:
        print()
        print("  !  Modules are small. Increase --size or lower --error "
              "for a more scannable print.")


if __name__ == "__main__":
    main()
