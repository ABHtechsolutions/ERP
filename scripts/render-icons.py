# Renders the portal's 3D icons with Blender (original models, no downloaded assets) into public/icons/<name>.png.
#
#   blender -b -P scripts/render-icons.py                # every icon
#   blender -b -P scripts/render-icons.py -- home search # only these
#
# Needs Blender 4.2 or newer and macOS (`sips` shrinks the 512px renders to 256px). Colours are the PALETTE below;
# change one and run the command again. Scratch renders go to $ICON_SCRATCH (default /tmp/portal-icon-renders).
import bpy, bmesh, math, os, subprocess, sys
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "public", "icons")
SCRATCH = os.environ.get("ICON_SCRATCH", "/tmp/portal-icon-renders")
SIZE = 512

PALETTE = dict(
    red="#e23b2a", orange="#f59a2e", green="#46b03a", blue="#2f66d9", white="#f7f3ec", cream="#efe6d4",
    kraft="#c9975a", ink="#241b19", pink="#ff5fa8", yellow="#ffc93c", grey="#c9cdd4", wood="#f0c48c",
)

def lin(c): return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
def rgba(h):
    h = PALETTE.get(h, h).lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return (lin(r), lin(g), lin(b), 1)

_mats = {}
def mat(color, rough=0.32, metal=0.0, coat=0.6, emit=0.0, alpha=1.0):
    key = (color, rough, metal, coat, emit, alpha)
    if key in _mats: return _mats[key]
    m = bpy.data.materials.new("m")
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = rgba(color)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    b.inputs["Coat Weight"].default_value = coat
    b.inputs["Coat Roughness"].default_value = 0.08
    b.inputs["Alpha"].default_value = alpha
    if emit:
        b.inputs["Emission Color"].default_value = rgba(color)
        b.inputs["Emission Strength"].default_value = emit
    _mats[key] = m
    return m

objs = []
def _finish(o, color, bevel, **kw):
    bpy.context.view_layer.objects.active = o
    o.select_set(True)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    o.select_set(False)
    if bevel:
        mod = o.modifiers.new("bevel", "BEVEL")
        mod.width = bevel; mod.segments = 5; mod.limit_method = "ANGLE"; mod.angle_limit = math.radians(35)
    for p in o.data.polygons: p.use_smooth = True
    o.data.materials.append(mat(color, **kw))
    objs.append(o)
    return o

def R(rot): return tuple(math.radians(a) for a in rot)

def box(loc, size, color, rot=(0, 0, 0), bevel=0.06, **kw):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc, rotation=R(rot))
    o = bpy.context.object; o.scale = size
    return _finish(o, color, min(bevel, min(size) * 0.45), **kw)

def cyl(loc, r, h, color, rot=(0, 0, 0), bevel=0.04, verts=64, **kw):
    bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=r, depth=h, location=loc, rotation=R(rot))
    return _finish(bpy.context.object, color, bevel, **kw)

def cone(loc, r1, r2, h, color, rot=(0, 0, 0), bevel=0.0, verts=64, **kw):
    bpy.ops.mesh.primitive_cone_add(vertices=verts, radius1=r1, radius2=r2, depth=h, location=loc, rotation=R(rot))
    return _finish(bpy.context.object, color, bevel, **kw)

def sph(loc, r, color, scale=(1, 1, 1), rot=(0, 0, 0), **kw):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=32, radius=r, location=loc, rotation=R(rot))
    o = bpy.context.object; o.scale = scale
    return _finish(o, color, 0, **kw)

def tor(loc, major, minor, color, rot=(0, 0, 0), scale=(1, 1, 1), **kw):
    bpy.ops.mesh.primitive_torus_add(major_segments=72, minor_segments=24, major_radius=major, minor_radius=minor, location=loc, rotation=R(rot))
    o = bpy.context.object; o.scale = scale
    return _finish(o, color, 0, **kw)

def prism(points, depth, color, loc=(0, 0, 0), rot=(0, 0, 0), bevel=0.05, **kw):
    """A flat outline in the x-z plane (facing the camera), given thickness `depth` along y."""
    me = bpy.data.meshes.new("p"); bm = bmesh.new()
    bm.faces.new([bm.verts.new((x, 0, z)) for x, z in points]); bm.to_mesh(me); bm.free()
    o = bpy.data.objects.new("p", me); bpy.context.collection.objects.link(o)
    o.location = loc; o.rotation_euler = R(rot)
    s = o.modifiers.new("solid", "SOLIDIFY"); s.thickness = depth; s.offset = 0
    bpy.context.view_layer.objects.active = o
    bpy.ops.object.modifier_apply(modifier="solid")
    return _finish(o, color, bevel, **kw)

def tube(points, r, color, loc=(0, 0, 0), rot=(0, 0, 0), **kw):
    """A round rod following a path of (x, z) points in the x-z plane."""
    cu = bpy.data.curves.new("t", "CURVE"); cu.dimensions = "3D"; cu.bevel_depth = r; cu.bevel_resolution = 6; cu.use_fill_caps = True
    sp = cu.splines.new("POLY"); sp.points.add(len(points) - 1)
    for p, (x, z) in zip(sp.points, points): p.co = (x, 0, z, 1)
    o = bpy.data.objects.new("t", cu); bpy.context.collection.objects.link(o)
    o.location = loc; o.rotation_euler = R(rot)
    bpy.context.view_layer.objects.active = o
    o.select_set(True); bpy.ops.object.convert(target="MESH"); o = bpy.context.object; o.select_set(False)
    for p in o.data.polygons: p.use_smooth = True
    o.data.materials.append(mat(color, **kw)); objs.append(o)
    return o

def arc(cx, cz, r, a0, a1, n=24):
    return [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / n)), cz + r * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]

def rounded(w, h, r, n=8):
    """Outline of a rounded rectangle centred on the origin, for prism()."""
    pts = []
    for (cx, cz, a0) in ((w / 2 - r, h / 2 - r, 0), (-w / 2 + r, h / 2 - r, 90), (-w / 2 + r, -h / 2 + r, 180), (w / 2 - r, -h / 2 + r, 270)):
        pts += arc(cx, cz, r, a0, a0 + 90, n)
    return pts

# ---------------------------------------------------------------- the models (x right, y away from the camera, z up)

def m_home():  # the retro computer
    box((0, 0, 0.3), (2.5, 1.7, 0.6), "cream", bevel=0.12)
    for i in range(3): box((-0.95 + i * 0.2, -0.86, 0.3), (0.07, 0.04, 0.34), "#b8ab97", bevel=0.02)
    box((0.62, -0.86, 0.3), (0.62, 0.04, 0.17), "#6b5e50", bevel=0.03)
    cyl((0.34, -0.87, 0.3), 0.05, 0.04, "red", rot=(90, 0, 0), bevel=0.01, emit=2)
    box((-0.1, 0.05, 1.55), (1.95, 1.5, 1.75), "cream", rot=(0, 0, 0), bevel=0.3)
    box((-0.1, -0.76, 1.55), (1.5, 0.12, 1.3), "ink", bevel=0.2, rough=0.08, coat=1.0)
    for x in (-0.38, 0.22):
        box((x, -0.84, 1.55), (0.17, 0.06, 0.56), "#4dff2e", rot=(0, 7, 0), bevel=0.07, rough=0.2, coat=0, emit=7)
    sph((1.85, -0.2, 0.34), 0.38, "white", scale=(1, 1, 0.9))
    for a, s in ((-35, 0.55), (35, 0.55), (0, 0.65)):
        sph((1.85 + 0.38 * math.sin(math.radians(a)), -0.2, 0.9), 0.3, "#46b03a", scale=(0.45, 0.1, 1.0 * s / 0.55 * 0.9), rot=(0, a, 0))

def m_search():
    c = Vector((-0.35, 0, 0.35))
    tor((c.x, 0, c.z), 1.0, 0.16, "#f2f3f5", rot=(90, 0, 0), metal=0.9, rough=0.3, coat=0.4)
    cyl((c.x, 0.02, c.z), 0.93, 0.06, "#ffffff", rot=(90, 0, 0), bevel=0, rough=0.05, coat=1, alpha=0.45)
    d = Vector((0.707, 0, -0.707))
    start = c + d * 1.2
    box((start.x + d.x * 0.5, 0, start.z + d.z * 0.5), (0.34, 0.34, 1.05), "#15110f", rot=(0, 135, 0), bevel=0.15, rough=0.18)

def m_book():  # notebook with a pencil
    box((0.05, 0.12, 0), (2.0, 0.3, 2.5), "blue", bevel=0.09)
    box((0.1, -0.08, 0.02), (1.9, 0.26, 2.4), "white", bevel=0.07, rough=0.4)
    for i, w in enumerate((1.0, 0.9, 0.7, 0.5)):
        box((0.05 + (w - 1.0) / 2 * 0.6, -0.22, 0.65 - i * 0.38), (w, 0.03, 0.13), "#c3c8d2", bevel=0.03, coat=0)
    for z in (0.85, 0.42, 0.0, -0.42, -0.85):
        tor((-0.88, -0.02, z), 0.17, 0.035, "#c9ccd2", scale=(1, 1.15, 1), metal=1.0, rough=0.25, coat=0)
    cyl((0.82, -0.36, 0.5), 0.13, 1.5, "orange", rot=(0, 35, 0), verts=6, bevel=0.015)
    cone((0.43, -0.36, -0.03), 0.13, 0.02, 0.36, "wood", rot=(0, 35, 0), verts=24)
    cyl((1.2, -0.36, 1.03), 0.135, 0.2, "grey", rot=(0, 35, 0), metal=1.0, rough=0.2, coat=0)
    cyl((1.29, -0.36, 1.16), 0.135, 0.22, "red", rot=(0, 35, 0), bevel=0.05)

def m_box():  # a cardboard box of folders
    k = "kraft"
    box((0, 0, 0.0), (2.4, 1.7, 0.08), k, bevel=0.02, coat=0.1)
    box((0, -0.82, 0.55), (2.4, 0.08, 1.1), k, bevel=0.03, coat=0.1)
    box((0, 0.82, 0.55), (2.4, 0.08, 1.1), k, bevel=0.03, coat=0.1)
    box((-1.16, 0, 0.55), (0.08, 1.7, 1.1), k, bevel=0.03, coat=0.1)
    box((1.16, 0, 0.55), (0.08, 1.7, 1.1), k, bevel=0.03, coat=0.1)
    for i, (c, ang, h) in enumerate((("white", -9, 1.9), ("green", -4, 1.7), ("pink", 2, 1.6), ("orange", 7, 1.5), ("white", 13, 1.4))):
        box((-0.75 + i * 0.38, 0.1 - i * 0.04, 0.35 + h / 2), (0.07, 1.25, h), c, rot=(0, ang, 0), bevel=0.025, rough=0.45, coat=0.2)
    box((-0.78, -0.87, 0.62), (0.4, 0.04, 0.16), "#4a3220", bevel=0.05, coat=0)
    box((0.2, -0.87, 0.3), (1.5, 0.04, 0.26), "#3a2a1e", bevel=0.03, coat=0)
    box((0.95, -0.87, 0.7), (0.18, 0.04, 0.36), "green", bevel=0.02, coat=0)

ICONS = dict(home=m_home, search=m_search, book=m_book, box=m_box)

def pencil(c, deg, length=1.5, r=0.13):
    th = math.radians(deg); d = Vector((math.sin(th), 0, math.cos(th))); c = Vector(c)
    cyl(c, r, length, "orange", rot=(0, deg, 0), verts=6, bevel=0.015)
    cone(c - d * (length / 2 + 0.17), r, 0.02, 0.34, "wood", rot=(0, deg, 0), verts=24)
    cyl(c + d * (length / 2 + 0.1), r + 0.005, 0.2, "grey", rot=(0, deg, 0), metal=1.0, rough=0.25, coat=0)
    cyl(c + d * (length / 2 + 0.28), r + 0.005, 0.22, "red", rot=(0, deg, 0), bevel=0.05)

def paper(loc, size, color="white", **kw): return box(loc, size, color, bevel=0.1, rough=0.4, **kw)
def lines(x, z0, widths, dz=0.34, y=-0.2, color="#c3c8d2"):
    for i, w in enumerate(widths): box((x + w / 2, y, z0 - i * dz), (w, 0.03, 0.12), color, bevel=0.03, coat=0)

def star_pts(ro, ri, n=5):
    return [((ro if i % 2 == 0 else ri) * math.cos(math.radians(90 + i * 180 / n)), (ro if i % 2 == 0 else ri) * math.sin(math.radians(90 + i * 180 / n))) for i in range(2 * n)]

def m_form():
    box((0, 0.1, 0), (2.1, 0.3, 2.5), "red", bevel=0.12)
    paper((0, -0.1, -0.05), (1.7, 0.2, 2.1)); lines(-0.65, 0.35, (1.3, 1.3, 0.8))
    box((0, -0.05, 1.28), (0.8, 0.28, 0.4), "orange", bevel=0.12)

def m_coin():
    cyl((0, 0, 0), 1.05, 0.3, "orange", rot=(90, 0, 0), bevel=0.08, metal=0.7, rough=0.28)
    tor((0, -0.17, 0), 0.76, 0.05, "#d9771a", rot=(90, 0, 0), metal=0.7, rough=0.3)
    g = "#a85a10"
    tube([(-0.3, 0.36), (-0.02, 0.36)] + arc(-0.02, 0.2, 0.16, 90, -90) + [(-0.3, 0.04), (0.25, -0.4)], 0.055, g, loc=(0, -0.2, 0), metal=0.3)
    tube([(-0.32, 0.2), (0.3, 0.2)], 0.055, g, loc=(0, -0.2, 0), metal=0.3)

def m_calendar():
    box((0, 0, 0), (2.2, 0.5, 2.2), "white", bevel=0.18, rough=0.4)
    box((0, -0.27, 0.8), (2.2, 0.08, 0.6), "red", bevel=0.04)
    for x in (-0.6, 0.6): tor((x, -0.05, 1.18), 0.17, 0.045, "#c9ccd2", rot=(90, 0, 0), metal=1.0, rough=0.25, coat=0)
    for ix, x in enumerate((-0.6, 0.0, 0.6)):
        for iz, z in enumerate((0.1, -0.4)): box((x, -0.27, z), (0.4, 0.05, 0.34), "orange" if (ix, iz) == (1, 0) else "#e3dccf", bevel=0.05, coat=0.2)

def m_building():
    box((0, 0, -0.7), (2.8, 1.5, 0.25), "white", bevel=0.06)
    for x in (-0.95, -0.32, 0.32, 0.95): cyl((x, -0.1, 0.1), 0.17, 1.2, "white", bevel=0.03)
    box((0, 0, 0.85), (2.7, 1.4, 0.3), "orange", bevel=0.08)
    box((0, 0, 1.2), (1.2, 1.1, 0.35), "red", bevel=0.08)

def m_hotel():
    box((-0.45, 0, 0.3), (1.3, 1.2, 2.4), "white", bevel=0.1, rough=0.4)
    box((0.85, 0.1, -0.15), (1.1, 1.1, 1.5), "red", bevel=0.1)
    for ix in (0, 1):
        for iz in range(4): box((-0.8 + ix * 0.7, -0.62, 1.05 - iz * 0.55), (0.3, 0.04, 0.3), "#ffd9a0", bevel=0.03, coat=0.9, emit=0.0)
    for iz in range(3): box((0.85, -0.46, 0.35 - iz * 0.5), (0.4, 0.04, 0.3), "#ffd9a0", bevel=0.03)

def m_mail():
    box((0, 0, 0), (2.5, 0.35, 1.7), "white", bevel=0.12, rough=0.4)
    prism([(-1.25, 0.85), (1.25, 0.85), (0, -0.15)], 0.1, "red", loc=(0, -0.2, 0), bevel=0.05)
    sph((1.15, -0.3, 0.85), 0.3, "orange")

def m_grid():
    for x, z, c in ((-0.58, 0.58, "red"), (0.58, 0.58, "white"), (-0.58, -0.58, "white"), (0.58, -0.58, "orange")):
        box((x, 0, z), (1.0, 0.45, 1.0), c, bevel=0.26, rough=0.35)

def m_lifebuoy():
    tor((0, 0, 0), 0.95, 0.38, "white", rot=(90, 0, 0))
    for a in (45, 135, 225, 315):
        box((0.95 * math.cos(math.radians(a)), 0, 0.95 * math.sin(math.radians(a))), (0.7, 0.82, 0.84), "red", rot=(0, -(a + 90), 0), bevel=0.12)

def m_gear():
    cyl((0, 0, 0), 0.85, 0.5, "red", rot=(90, 0, 0), bevel=0.08)
    for a in range(0, 360, 45):
        box((1.0 * math.cos(math.radians(a)), 0, 1.0 * math.sin(math.radians(a))), (0.42, 0.5, 0.4), "red", rot=(0, -a, 0), bevel=0.08)
    cyl((0, -0.27, 0), 0.36, 0.1, "cream", rot=(90, 0, 0), bevel=0.03)

def m_person():
    sph((0, 0, -0.75), 1.0, "red", scale=(1.05, 0.7, 0.72))
    sph((0, 0, 0.7), 0.62, "#e9a35f")

def m_bell():
    cone((0, 0, -0.35), 1.1, 0.8, 0.5, "yellow", bevel=0.0)
    sph((0, 0, 0.1), 0.8, "yellow", scale=(1, 1, 1.15))
    sph((0, 0, -0.85), 0.26, "white"); sph((0, 0, 1.12), 0.17, "orange")

def m_check():
    cyl((0, 0, 0), 1.05, 0.34, "green", rot=(90, 0, 0), bevel=0.1)
    tube([(-0.45, 0.0), (-0.1, -0.36), (0.5, 0.4)], 0.13, "white", loc=(0, -0.2, 0), coat=0.3)

def m_medal():
    prism([(-0.75, 1.3), (-0.2, 1.3), (0.35, 0.1), (-0.2, 0.1)], 0.07, "red", loc=(0, 0.05, 0), bevel=0.02)
    prism([(0.75, 1.3), (0.2, 1.3), (-0.35, 0.1), (0.2, 0.1)], 0.07, "white", loc=(0, 0.02, 0), bevel=0.02)
    cyl((0, 0, -0.35), 0.78, 0.28, "orange", rot=(90, 0, 0), bevel=0.07, metal=0.7, rough=0.28)
    prism(star_pts(0.44, 0.18), 0.06, "white", loc=(0, -0.2, -0.35), bevel=0.02)

def m_megaphone():
    cone((0, 0, 0.1), 0.34, 0.98, 1.5, "red", rot=(0, 78, 0), bevel=0.0)
    tor((0.72, -0.15, 0.25), 0.98, 0.07, "white", rot=(0, 78, 0), scale=(1, 1, 1))
    cyl((-0.65, 0, -0.02), 0.34, 0.5, "white", rot=(0, 78, 0), bevel=0.05)
    box((-0.45, 0, -0.65), (0.4, 0.4, 0.75), "orange", rot=(0, 15, 0), bevel=0.1)

def m_quiz():
    paper((0, 0, 0), (2.0, 0.35, 2.4))
    tube(arc(0, 0.45, 0.42, 200, -75) + [(0, -0.2)], 0.1, "red", loc=(0, -0.22, 0))
    sph((0, -0.22, -0.6), 0.14, "red")

def m_exam():
    paper((-0.15, 0, 0), (1.9, 0.3, 2.4)); lines(-0.7, 0.7, (1.3, 1.3, 0.8, 0.5)); pencil((0.8, -0.3, -0.35), 38, 1.3)

def m_request():
    paper((0, 0, 0), (2.0, 0.3, 2.5)); lines(-0.65, 0.5, (1.3, 0.8))
    prism([(0.5, 1.25), (1.0, 0.75), (0.5, 0.75)], 0.1, "red", loc=(0, -0.2, 0), bevel=0.02)
    cyl((0.7, -0.35, -0.7), 0.5, 0.2, "orange", rot=(90, 0, 0), bevel=0.05)
    tube([(-0.25, 0), (0.25, 0)], 0.07, "white", loc=(0.7, -0.5, -0.7)); tube([(0, -0.25), (0, 0.25)], 0.07, "white", loc=(0.7, -0.5, -0.7))

def m_folder():
    box((0, 0.1, 0.1), (2.5, 0.3, 1.8), "orange", bevel=0.1)
    box((-0.7, 0.1, 1.05), (1.0, 0.3, 0.3), "orange", bevel=0.08)
    paper((0, -0.02, 0.2), (2.2, 0.12, 1.5), "white")
    box((0, -0.25, -0.15), (2.5, 0.3, 1.5), "#ffb347", bevel=0.1)

def m_chat():
    box((-0.35, 0.25, 0.4), (1.9, 0.5, 1.3), "red", bevel=0.3)
    prism([(-0.9, -0.05), (-0.4, -0.05), (-0.9, -0.55)], 0.45, "red", loc=(0, 0.25, 0.1), bevel=0.03)
    box((0.45, -0.2, -0.35), (1.9, 0.5, 1.2), "white", bevel=0.28)
    for x in (-0.8, -0.35, 0.1): sph((x, -0.0, 0.42), 0.12, "white")

def m_camera():
    box((-0.2, 0, 0), (1.8, 1.0, 1.3), "red", bevel=0.25)
    prism([(0.7, 0.2), (1.4, 0.65), (1.4, -0.65), (0.7, -0.2)], 0.9, "orange", bevel=0.07, rot=(0, 0, 0))
    cyl((-0.4, -0.55, 0.15), 0.28, 0.1, "ink", rot=(90, 0, 0), rough=0.1, coat=1)

def m_books():
    box((-0.2, 0, -0.78), (2.7, 1.2, 0.18), "white", bevel=0.06)
    box((-0.8, 0, 0.2), (0.62, 1.1, 1.8), "red", bevel=0.08)
    box((-0.12, 0, 0.35), (0.62, 1.1, 2.1), "orange", bevel=0.08)
    box((0.62, 0, 0.1), (0.62, 1.1, 1.7), "green", rot=(0, 9, 0), bevel=0.08)
    for x, z in ((-0.8, 0.8), (-0.12, 1.0)): box((x, -0.56, z), (0.5, 0.03, 0.1), "white", bevel=0.02, coat=0)

def m_bus():
    box((0, 0, 0.1), (2.7, 1.25, 1.4), "orange", bevel=0.35)
    for x in (-0.75, 0.05, 0.85): box((x, -0.64, 0.4), (0.6, 0.04, 0.5), "#2a2230", bevel=0.08, rough=0.08, coat=1)
    box((0, -0.64, -0.2), (2.7, 0.04, 0.2), "red", bevel=0.03)
    for x in (-0.85, 0.85): cyl((x, -0.5, -0.68), 0.3, 0.3, "ink", rot=(90, 0, 0), bevel=0.04)

def m_ticket():
    prism(rounded(2.6, 1.5, 0.3), 0.3, "orange", bevel=0.07)
    for i in range(6): box((0.62, -0.2, 0.55 - i * 0.22), (0.07, 0.03, 0.11), "white", bevel=0.01, coat=0)
    box((-0.5, -0.2, 0.2), (1.0, 0.03, 0.2), "red", bevel=0.04); box((-0.7, -0.2, -0.2), (0.6, 0.03, 0.2), "white", bevel=0.04)

def m_case():
    box((0, 0, -0.15), (2.5, 1.0, 1.6), "red", bevel=0.25)
    tube(arc(0, 0.0, 0.5, 15, 165, 20), 0.09, "ink", loc=(0, 0, 0.55))
    box((0, -0.52, -0.15), (2.5, 0.04, 0.12), "#a82a1d", bevel=0.01)
    box((0, -0.55, -0.15), (0.5, 0.08, 0.35), "orange", bevel=0.08)

def m_cap():
    cyl((0, 0, -0.25), 0.8, 0.9, "red", bevel=0.1)
    box((0, 0, 0.35), (2.5, 2.5, 0.16), "ink", rot=(0, 0, 45), bevel=0.05, rough=0.25)
    tube([(0, 0), (1.05, -0.15), (1.1, -0.7)], 0.04, "orange", loc=(0, -0.0, 0.5)); sph((1.1, -0.0, -0.18), 0.14, "orange")

def m_clock():
    cyl((0, 0, 0), 1.05, 0.4, "red", rot=(90, 0, 0), bevel=0.1)
    cyl((0, -0.21, 0), 0.82, 0.06, "white", rot=(90, 0, 0), bevel=0.01, rough=0.3)
    tube([(0, 0), (0, 0.55)], 0.06, "ink", loc=(0, -0.26, 0)); tube([(0, 0), (0.38, -0.2)], 0.06, "ink", loc=(0, -0.26, 0)); sph((0, -0.27, 0), 0.09, "red")

def m_sun():
    sph((0, 0, 0), 0.72, "orange")
    for a in range(0, 360, 45): box((1.05 * math.cos(math.radians(a)), 0, 1.05 * math.sin(math.radians(a))), (0.34, 0.3, 0.2), "yellow", rot=(0, -a, 0), bevel=0.07)

def m_moon():
    a = sph((0, 0, 0), 1.0, "yellow")
    b = sph((0.55, 0, 0.35), 0.88, "yellow", scale=(1, 3, 1)); objs.remove(b)
    md = a.modifiers.new("b", "BOOLEAN"); md.object = b; md.operation = "DIFFERENCE"; md.solver = "EXACT"
    bpy.context.view_layer.objects.active = a; bpy.ops.object.modifier_apply(modifier="b"); bpy.data.objects.remove(b)
    for p in a.data.polygons: p.use_smooth = True

def m_gift():
    box((0, 0, -0.35), (2.0, 2.0, 1.3), "white", bevel=0.08, rough=0.4)
    box((0, 0, 0.45), (2.25, 2.25, 0.5), "white", bevel=0.08, rough=0.4)
    box((0, 0, 0.0), (0.4, 2.02, 2.06), "red", bevel=0.03); box((0, 0, 0.0), (2.02, 0.4, 2.06), "red", bevel=0.03)
    for s in (-1, 1): tor((0.42 * s, 0, 0.95), 0.34, 0.13, "red", rot=(0, 0, 0))
    sph((0, 0, 0.78), 0.16, "red")

def m_idcard():
    box((0, 0, 0), (2.6, 0.22, 1.75), "white", bevel=0.14, rough=0.4)
    box((0, -0.12, 0.65), (2.6, 0.04, 0.45), "red", bevel=0.03)
    sph((-0.7, -0.15, 0.0), 0.3, "#f7b57a", scale=(1, 0.6, 1)); box((-0.7, -0.14, -0.55), (0.8, 0.04, 0.35), "orange", bevel=0.12)
    lines(0.1, 0.05, (0.9, 0.7, 0.5), dz=0.3, y=-0.13)

def m_star():
    prism(star_pts(1.2, 0.55), 0.45, "yellow", bevel=0.14, metal=0.2)

ICONS.update(form=m_form, coin=m_coin, calendar=m_calendar, building=m_building, hotel=m_hotel, mail=m_mail, grid=m_grid, lifebuoy=m_lifebuoy,
             gear=m_gear, person=m_person, bell=m_bell, check=m_check, medal=m_medal, megaphone=m_megaphone, quiz=m_quiz, exam=m_exam,
             request=m_request, folder=m_folder, chat=m_chat, camera=m_camera, books=m_books, bus=m_bus, ticket=m_ticket, case=m_case,
             cap=m_cap, clock=m_clock, sun=m_sun, moon=m_moon, gift=m_gift, idcard=m_idcard, star=m_star)


# ---------------------------------------------------------------- the shared studio

def reset_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    objs.clear(); _mats.clear()
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_EEVEE"
    sc.render.resolution_x = sc.render.resolution_y = SIZE
    sc.render.film_transparent = True
    sc.render.image_settings.file_format = "PNG"; sc.render.image_settings.color_mode = "RGBA"
    sc.view_settings.view_transform = "Standard"; sc.view_settings.look = "None"
    sc.eevee.taa_render_samples = 96
    for a in ("use_raytracing",):
        if hasattr(sc.eevee, a): setattr(sc.eevee, a, True)
    # a bright studio for reflections, plus one soft key light
    world = bpy.data.worlds.new("w"); sc.world = world
    nt = world.node_tree
    env = nt.nodes.new("ShaderNodeTexEnvironment")
    env.image = bpy.data.images.load(os.path.join(bpy.utils.system_resource("DATAFILES"), "studiolights", "world", "studio.exr"))
    nt.links.new(env.outputs["Color"], nt.nodes["Background"].inputs["Color"])
    nt.nodes["Background"].inputs["Strength"].default_value = 1.7
    bpy.ops.object.light_add(type="AREA", location=(-3.5, -4, 5.5))
    k = bpy.context.object; k.data.energy = 900; k.data.size = 5; k.rotation_euler = R((50, 0, -35))
    bpy.ops.object.light_add(type="AREA", location=(4, -2, 2))
    f = bpy.context.object; f.data.energy = 250; f.data.size = 4; f.rotation_euler = R((75, 0, 50))
    bpy.ops.object.camera_add()
    cam = bpy.context.object; cam.data.type = "ORTHO"; cam.data.ortho_scale = 3.5
    az, el, dist = math.radians(24), math.radians(22), 12
    cam.location = (dist * math.sin(az) * math.cos(el), -dist * math.cos(az) * math.cos(el), dist * math.sin(el))
    tr = cam.constraints.new("TRACK_TO"); tr.track_axis = "TRACK_NEGATIVE_Z"; tr.up_axis = "UP_Y"
    bpy.ops.object.empty_add(location=(0, 0, 0)); target = bpy.context.object; tr.target = target
    sc.camera = cam
    return target

def fit(span=2.7):
    lo = Vector((1e9, 1e9, 1e9)); hi = Vector((-1e9, -1e9, -1e9))
    for o in objs:
        for c in o.bound_box:
            w = o.matrix_world @ Vector(c)
            lo = Vector(map(min, lo, w)); hi = Vector(map(max, hi, w))
    ctr = (lo + hi) / 2; s = span / max(hi - lo)
    bpy.ops.object.empty_add(); root = bpy.context.object
    for o in objs: o.parent = root
    root.scale = (s, s, s); root.location = -ctr * s

def frame_tightly(fill=0.93):
    """Zoom the camera so each icon, wide or tall, fills the same share of the square."""
    sc = bpy.context.scene; cam = sc.camera
    bpy.context.view_layer.update()
    xs, ys = [], []
    for o in objs:
        for c in o.bound_box:
            v = world_to_camera_view(sc, cam, o.matrix_world @ Vector(c)); xs.append(v.x); ys.append(v.y)
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    old = cam.data.ortho_scale; new = old * max(w, h) / fill
    cam.data.ortho_scale = new; cam.data.shift_x = (cx - 0.5) * old / new; cam.data.shift_y = (cy - 0.5) * old / new

def render(name):
    target = reset_scene()
    ICONS[name]()
    fit()
    frame_tightly()
    os.makedirs(SCRATCH, exist_ok=True); os.makedirs(OUT, exist_ok=True)
    big = os.path.join(SCRATCH, f"{name}.png")
    bpy.context.scene.render.filepath = big
    bpy.ops.render.render(write_still=True)
    subprocess.run(["sips", "-Z", "256", big, "--out", os.path.join(OUT, f"{name}.png")], check=True, capture_output=True)

if __name__ == "__main__":
    want = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else list(ICONS)
    for n in want:
        render(n)
        print("rendered", n)
