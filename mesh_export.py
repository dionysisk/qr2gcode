"""
mesh_export — build 3D geometry for the QR (base plate + raised modules)
and write it as STL (binary) and 3MF (multi-body, Bambu/Orca friendly).

Pure-Python, no dependencies. Coordinates are in millimeters, Z up, part
sitting on the bed (z=0 at the bottom of the base).

Two logical bodies:
  - base:    a single box, size x size x base_height
  - modules: one box per dark QR module, sitting on top of the base

For AMS/multi-color: assign one filament to the base body and another to the
modules body in your slicer. The slicer handles tool changes and purging.
"""

import struct


# ─────────────────────────────────────────────────────────────────────────────
# Geometry — a "mesh" is (vertices, triangles) where triangles index vertices.
# ─────────────────────────────────────────────────────────────────────────────

def _box(x0, y0, z0, x1, y1, z1):
    """Return (vertices, faces) for an axis-aligned box. Faces are CCW outward."""
    v = [
        (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),  # bottom 0-3
        (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),  # top 4-7
    ]
    f = [
        (0, 3, 2), (0, 2, 1),        # bottom (-Z)
        (4, 5, 6), (4, 6, 7),        # top (+Z)
        (0, 1, 5), (0, 5, 4),        # front (-Y)
        (1, 2, 6), (1, 6, 5),        # right (+X)
        (2, 3, 7), (2, 7, 6),        # back (+Y)
        (3, 0, 4), (3, 4, 7),        # left (-X)
    ]
    return v, f


def _merge(meshes):
    """Merge a list of (verts, faces) into one, reindexing faces."""
    all_v = []
    all_f = []
    offset = 0
    for verts, faces in meshes:
        all_v.extend(verts)
        for (a, b, c) in faces:
            all_f.append((a + offset, b + offset, c + offset))
        offset += len(verts)
    return all_v, all_f


# Adjacent modules are expanded by this much (mm) on each X/Y side so touching
# modules overlap slightly instead of sharing coincident faces. Overlapping
# solids union cleanly in every slicer; coincident faces sometimes don't.
MODULE_EPSILON = 0.01


def build_bodies(matrix, size, base_height, module_height,
                 bed_x=220.0, bed_y=220.0):
    """
    Build the base and modules meshes.

    Returns dict: { "base": (verts, faces), "modules": (verts, faces) }
    QR row 0 is at the top; Y is flipped so the printed part matches the
    on-screen QR when viewed from above (+Z looking down).

    Module boxes sit exactly on top of the base (z = base_height), sharing a
    planar interface — that boundary is where the slicer changes filament color.
    """
    n = len(matrix)
    module = size / n
    eps = MODULE_EPSILON

    ox = (bed_x - size) / 2.0
    oy = (bed_y - size) / 2.0

    # Base: single box.
    base = _box(ox, oy, 0.0, ox + size, oy + size, base_height)

    # Modules: one box per dark cell, stacked on top of the base.
    mod_meshes = []
    z0 = base_height
    z1 = base_height + module_height
    for row in range(n):
        for col in range(n):
            if not matrix[row][col]:
                continue
            cx0 = ox + col * module - eps
            cx1 = cx0 + module + 2 * eps
            cy0 = oy + (n - 1 - row) * module - eps   # flip Y
            cy1 = cy0 + module + 2 * eps
            mod_meshes.append(_box(cx0, cy0, z0, cx1, cy1, z1))

    modules = _merge(mod_meshes) if mod_meshes else ([], [])
    return {"base": base, "modules": modules}


# ─────────────────────────────────────────────────────────────────────────────
# STL (binary) writer
# ─────────────────────────────────────────────────────────────────────────────

def _face_normal(a, b, c):
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    nx = uy * vz - uz * vy
    ny = uz * vx - ux * vz
    nz = ux * vy - uy * vx
    length = (nx * nx + ny * ny + nz * nz) ** 0.5
    if length == 0:
        return (0.0, 0.0, 0.0)
    return (nx / length, ny / length, nz / length)


def write_stl_binary(path, verts, faces):
    with open(path, "wb") as f:
        f.write(b"\0" * 80)                       # 80-byte header
        f.write(struct.pack("<I", len(faces)))    # triangle count
        for (ia, ib, ic) in faces:
            a, b, c = verts[ia], verts[ib], verts[ic]
            nx, ny, nz = _face_normal(a, b, c)
            f.write(struct.pack("<3f", nx, ny, nz))
            f.write(struct.pack("<3f", *a))
            f.write(struct.pack("<3f", *b))
            f.write(struct.pack("<3f", *c))
            f.write(struct.pack("<H", 0))         # attribute byte count


# ─────────────────────────────────────────────────────────────────────────────
# 3MF writer (multi-body, one object per body with a color-assigned material)
# ─────────────────────────────────────────────────────────────────────────────

_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
 <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
 <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>
</Types>"""

_RELS = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
 <Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>
</Relationships>"""


def _mesh_xml(verts, faces):
    out = ["      <mesh>", "       <vertices>"]
    for (x, y, z) in verts:
        out.append(f'        <vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}"/>')
    out.append("       </vertices>")
    out.append("       <triangles>")
    for (a, b, c) in faces:
        out.append(f'        <triangle v1="{a}" v2="{b}" v3="{c}"/>')
    out.append("       </triangles>")
    out.append("      </mesh>")
    return "\n".join(out)


def write_3mf(path, bodies, colors):
    """
    bodies: dict name -> (verts, faces)
    colors: dict name -> "#RRGGBB"
    Writes a 3MF with one <object> per body, each referencing a base material
    color. Bodies share the same coordinate system (already aligned).
    """
    import zipfile

    names = [n for n in bodies if bodies[n][1]]   # skip empty meshes

    # Base materials group (color per body).
    mat_entries = []
    for i, name in enumerate(names):
        rgb = colors.get(name, "#808080")
        mat_entries.append(
            f'    <base name="{name}" displaycolor="{rgb}FF"/>'
        )
    materials = (
        '   <basematerials id="1">\n' + "\n".join(mat_entries) + "\n   </basematerials>"
    )

    # Objects (ids start at 2; material group is id 1).
    objects = []
    build_items = []
    for i, name in enumerate(names):
        oid = i + 2
        verts, faces = bodies[name]
        objects.append(
            f'   <object id="{oid}" type="model" pid="1" pindex="{i}">\n'
            f'{_mesh_xml(verts, faces)}\n'
            f'   </object>'
        )
        build_items.append(f'   <item objectid="{oid}"/>')

    model = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n'
        ' <resources>\n'
        f'{materials}\n'
        + "\n".join(objects) + "\n"
        ' </resources>\n'
        ' <build>\n'
        + "\n".join(build_items) + "\n"
        ' </build>\n'
        '</model>'
    )

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _CONTENT_TYPES)
        z.writestr("_rels/.rels", _RELS)
        z.writestr("3D/3dmodel.model", model)
