"""Teen bedroom set: window with a real garden view on the left, a made bed behind the actor, bookshelf and
nightstand on the right, framed prints and string lights on the back wall.  Lighting variants: day (soft overcast
window light plus flat front fill, matches a phone take lit from the front) and evening (dusk, warm lamp and string
lights).

    blender -b --python sets/bedroom.py -- --out backgrounds/bedroom.png [--light evening] [--seed 2]

Materials, garden view and props are CC0 assets from Poly Haven in sets/assets/polyhaven (see sources.json).
Wall prints are local Z-Image renders in sets/assets/art. Bedding is cloth-simulated, so it drapes over the edges.
The actor stands about 1 m in front of the camera; the bed's foot is about 1.2 m away and the back wall 3.2 m.
"""
import math, os, random, sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import _setlib as S

a = S.parse()
evening = a.light == "evening"
ART = os.path.join(HERE, "assets", "art")

# ---------------------------------------------------------------- room shell
BACK = 3.2          # back wall plane (y)
XL, XR = -2.6, 2.6  # side walls
CEIL = 2.6
WIN = (-2.15, -1.05, 0.95, 2.15)   # window opening x0, x1, z0, z1 in the back wall

wall = S.noisy_mat("wall", (0.60, 0.565, 0.665), (0.645, 0.61, 0.70), scale=55, rough=0.8, bump=0.04)  # lavender paint
trim = S.mat("trim", (0.84, 0.83, 0.80), rough=0.35)
floor = S.pbr("floor", "laminate_floor_02", tile=2.2, rot=90)

S.box("floor", XL, XR, -1.6, BACK, -0.05, 0, floor, bevel=0)
S.box("ceiling", XL, XR, -1.6, BACK, CEIL, CEIL + 0.05, S.mat("ceiling", (0.85, 0.85, 0.85), rough=0.9), bevel=0)
S.box("wall_L", XL - 0.1, XL, -1.6, BACK, 0, CEIL, wall, bevel=0)
S.box("wall_R", XR, XR + 0.1, -1.6, BACK, 0, CEIL, wall, bevel=0)
S.box("wall_behind_cam", XL, XR, -1.7, -1.6, 0, CEIL, wall, bevel=0)
wx0, wx1, wz0, wz1 = WIN
S.box("back_left", XL, wx0, BACK, BACK + 0.12, 0, CEIL, wall, bevel=0)
S.box("back_right", wx1, XR, BACK, BACK + 0.12, 0, CEIL, wall, bevel=0)
S.box("back_under", wx0, wx1, BACK, BACK + 0.12, 0, wz0, wall, bevel=0)
S.box("back_over", wx0, wx1, BACK, BACK + 0.12, wz1, CEIL, wall, bevel=0)
S.box("baseboard", XL, XR, BACK - 0.015, BACK, 0, 0.1, trim)

# window frame, mullions, sill (the opening shows the HDRI garden)
S.box("sill", wx0 - 0.06, wx1 + 0.06, BACK - 0.08, BACK + 0.02, wz0 - 0.03, wz0, trim)
for i, (x0, x1, z0, z1) in enumerate([(wx0, wx0 + 0.05, wz0, wz1), (wx1 - 0.05, wx1, wz0, wz1),
                                      (wx0, wx1, wz1 - 0.05, wz1), (wx0, wx1, wz0, wz0 + 0.05),
                                      ((wx0 + wx1) / 2 - 0.02, (wx0 + wx1) / 2 + 0.02, wz0, wz1),
                                      (wx0, wx1, (wz0 + wz1) / 2 - 0.02, (wz0 + wz1) / 2 + 0.02)]):
    S.box(f"window_frame{i}", x0, x1, BACK + 0.04, BACK + 0.08, z0, z1, trim)


def curtain(name, x0, x1, y, z0, z1, folds, m, amp=0.035):
    """Pleated curtain: a sheet with sine folds that get deeper toward the floor."""
    import bmesh
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    nx, nz = 80, 30
    vs = [[bm.verts.new((x0 + (x1 - x0) * i / nx,
                         y - amp * (0.6 + 0.4 * (1 - k / nz)) * (1 + math.sin(2 * math.pi * folds * i / nx)),
                         z0 + (z1 - z0) * k / nz)) for k in range(nz + 1)] for i in range(nx + 1)]
    for i in range(nx):
        for k in range(nz):
            bm.faces.new((vs[i][k], vs[i + 1][k], vs[i + 1][k + 1], vs[i][k + 1]))
    bm.to_mesh(me)
    o = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(o)
    o.data.materials.append(m)
    for p in o.data.polygons:
        p.use_smooth = True
    o.modifiers.new("solid", "SOLIDIFY").thickness = 0.004
    return o


linen = S.pbr("curtain", "rough_linen", tile=0.5, tint=(0.80, 0.76, 0.70), recolor=True)
curtain("curtain_L", wx0 - 0.4, wx0 + 0.08, BACK - 0.09, 0.7, 2.36, 4.5, linen)
curtain("curtain_R", wx1 - 0.08, wx1 + 0.35, BACK - 0.09, 0.7, 2.36, 4, linen)
S.box("curtain_rod", wx0 - 0.45, wx1 + 0.4, BACK - 0.105, BACK - 0.085, 2.365, 2.385,
      S.mat("brass", (0.7, 0.55, 0.3), rough=0.3, metal=1.0), bevel=0.008)

# ---------------------------------------------------------------- desk under the window
desk = S.noisy_mat("desk", (0.82, 0.80, 0.76), (0.86, 0.84, 0.80), scale=3, rough=0.35)
dx0, dx1 = -2.45, -0.95
S.box("desk_top", dx0, dx1, BACK - 0.6, BACK - 0.02, 0.72, 0.75, desk)
for x in (dx0 + 0.03, dx1 - 0.06):
    for y in (BACK - 0.57, BACK - 0.08):
        S.box("desk_leg", x, x + 0.03, y, y + 0.03, 0, 0.72, desk)
S.model("potted_plant_04", (-1.22, BACK - 0.2, 0.75), rot_z=30, height=0.42)
for i, c in enumerate([(0.2, 0.3, 0.55), (0.75, 0.3, 0.35), (0.9, 0.8, 0.5)]):  # stacked notebooks
    S.box(f"notebook{i}", -2.2 + i * 0.01, -1.92 + i * 0.01, BACK - 0.48, BACK - 0.24, 0.75 + i * 0.022, 0.77 + i * 0.022,
          S.mat(f"nb{i}", c, rough=0.5), rot=(0, 0, 4 - 5 * i))
S.box("laptop", -1.85, -1.5, BACK - 0.5, BACK - 0.27, 0.75, 0.768, S.mat("alu", (0.62, 0.63, 0.66), rough=0.3, metal=0.9),
      bevel=0.004, rot=(0, 0, -8))
S.cyl("mug", -1.42, BACK - 0.48, 0.75, 0.85, 0.04, S.mat("mug", (0.95, 0.72, 0.62), rough=0.25), bevel=0.003)
S.model("painted_wooden_chair_01", (-1.62, BACK - 0.78, 0), rot_z=180, height=0.88)

# ---------------------------------------------------------------- bed behind the actor
bx0, bx1 = -0.6, 0.85
by0 = 1.25
boucle = S.pbr("headboard", "wool_boucle", tile=0.35, tint=(0.72, 0.64, 0.56), relief_only=True, normal=1.0)
S.box("headboard", bx0 - 0.06, bx1 + 0.06, BACK - 0.1, BACK - 0.01, 0.15, 1.2, boucle, bevel=0.05, smooth=1)
frame = S.mat("bedframe", (0.78, 0.72, 0.64), rough=0.6)
S.box("bed_frame", bx0, bx1, by0, BACK - 0.1, 0.1, 0.3, frame, bevel=0.015)
mattress = S.box("mattress", bx0 + 0.02, bx1 - 0.02, by0 + 0.02, BACK - 0.11, 0.3, 0.52,
                 S.mat("sheet", (0.92, 0.92, 0.9), rough=0.9), bevel=0.04)
pillow_m = S.pbr("pillow", "rough_linen", tile=0.4, tint=(0.85, 0.85, 0.83), recolor=True)
S.box("pillow1", bx0 + 0.06, (bx0 + bx1) / 2 - 0.02, BACK - 0.42, BACK - 0.14, 0.52, 0.68, pillow_m, bevel=0.07, smooth=2, rot=(-20, 0, 0))
S.box("pillow2", (bx0 + bx1) / 2 + 0.02, bx1 - 0.06, BACK - 0.42, BACK - 0.14, 0.52, 0.68, pillow_m, bevel=0.07, smooth=2, rot=(-20, 0, 0))
duvet_m = S.pbr("duvet", "rough_linen", tile=0.45, tint=(0.36, 0.48, 0.62), recolor=True)   # dusty blue linen
floor_c = bpy.data.objects["floor"]
duvet = S.drape("duvet", bx0 - 0.28, bx1 + 0.28, by0 - 0.22, BACK - 0.5, 0.62, duvet_m, [mattress, floor_c], thickness=0.03)
throw_m = S.pbr("throw", "knitted_fleece", tile=0.5, tint=(0.78, 0.70, 0.62), recolor=True)
# folded knit throw across the visible middle of the bed
S.box("throw", bx0 + 0.15, bx1 - 0.1, 2.0, 2.42, 0.535, 0.6, throw_m, bevel=0.025, smooth=2, rot=(0, 0, -6))  # folded
S.box("sheet_fold", bx0 - 0.02, bx1 + 0.02, BACK - 0.58, BACK - 0.44, 0.5, 0.6, S.pbr("fold", "rough_linen", tile=0.4,
      tint=(0.86, 0.86, 0.84), recolor=True), bevel=0.04, smooth=2)
_, tp = S.model("throw_pillows_01", ((bx0 + bx1) / 2, BACK - 0.48, 0.55), width=0.95)
S.retint(tp, (0.85, 0.55, 0.55))   # dusty rose instead of the orange chevrons

# framed prints above the bed (Z-Image art swapped into a Poly Haven frame)
for x, z, h, img in ((-0.3, 1.66, 0.62, "poster_theatre.png"), (0.17, 1.7, 0.46, "poster_mountains.png"),
                     (0.6, 1.6, 0.4, "poster_flowers.png")):
    # the frame model is landscape: size it by its long side and stand it on end (portrait)
    root, objs = S.model("hanging_picture_frame_02", (x, BACK - 0.03, z), width=h, rot=(0, 90, 0), center=True)
    S.swap_image(objs, "artwork_diff", os.path.join(ART, img))

# string lights draped above the bed, on a thin dark wire
bulb = S.mat("bulb", (1, 0.9, 0.7), emit=(1.0, 0.75, 0.45), strength=7 if evening else 3)
pts = []
n = 22
for i in range(n):
    t = i / (n - 1)
    x = -0.75 + t * 1.75
    z = 2.12 - 0.12 * math.sin(t * math.pi * 2) ** 2
    S.sphere(f"bulb{i}", (x, BACK - 0.03, z), 0.013, bulb, sub=1)
    pts.append((x, BACK - 0.025, z + 0.016))
cu = bpy.data.curves.new("wire", "CURVE")
cu.dimensions = "3D"
cu.bevel_depth = 0.0015
sp = cu.splines.new("POLY")
sp.points.add(len(pts) - 1)
for p, c in zip(sp.points, pts):
    p.co = (*c, 1)
wo = bpy.data.objects.new("wire", cu)
bpy.context.collection.objects.link(wo)
wo.data.materials.append(S.mat("wire", (0.1, 0.1, 0.1), rough=0.5))

# ---------------------------------------------------------------- right side: nightstand + lamp, bookshelf
S.box("nightstand", 0.95, 1.4, BACK - 0.42, BACK - 0.02, 0, 0.55, desk, bevel=0.01)
S.box("drawer_line", 0.97, 1.38, BACK - 0.425, BACK - 0.42, 0.33, 0.335, S.mat("gap", (0.2, 0.2, 0.2)), bevel=0)
S.cyl("lamp_base", 1.25, BACK - 0.2, 0.55, 0.85, 0.06, S.mat("ceramic", (0.92, 0.88, 0.8), rough=0.25), r_top=0.035)
shade = S.pbr("shade", "rough_linen", tile=0.3, tint=(0.85, 0.80, 0.72), recolor=True)
S.cyl("lamp_shade", 1.25, BACK - 0.2, 0.82, 1.02, 0.14, shade, r_top=0.10)
S.model("alarm_clock_01", (1.05, BACK - 0.3, 0.55), rot_z=15, height=0.11)
root, objs = S.model("standing_picture_frame_01", (1.1, BACK - 0.12, 0.55), rot_z=-10, height=0.17)
S.swap_image(objs, "artwork_diff", os.path.join(ART, "photo_friends.png"))

shelf = S.mat("shelf", (0.9, 0.89, 0.86), rough=0.5)
sx0, sx1 = 1.6, 2.5
S.box("shelf_side_L", sx0, sx0 + 0.02, BACK - 0.32, BACK - 0.01, 0, 1.9, shelf)
S.box("shelf_side_R", sx1 - 0.02, sx1, BACK - 0.32, BACK - 0.01, 0, 1.9, shelf)
S.box("shelf_back", sx0, sx1, BACK - 0.02, BACK - 0.01, 0, 1.9, shelf)
book_cols = [(0.45, 0.12, 0.14), (0.13, 0.22, 0.38), (0.78, 0.68, 0.5), (0.17, 0.32, 0.25), (0.85, 0.84, 0.8),
             (0.62, 0.36, 0.2), (0.3, 0.22, 0.38), (0.85, 0.55, 0.55), (0.08, 0.08, 0.1), (0.55, 0.6, 0.62)]
for k, z in enumerate([0.02, 0.4, 0.78, 1.16, 1.54, 1.88]):
    S.box(f"shelf{k}", sx0 + 0.02, sx1 - 0.02, BACK - 0.32, BACK - 0.02, z, z + 0.02, shelf)
    if k == 5:
        break
    x = sx0 + 0.03
    end = sx1 - 0.03 - (random.uniform(0.18, 0.35) if k in (1, 3) else 0.02)
    while x < end:
        w = random.uniform(0.02, 0.05)
        h = random.uniform(0.19, 0.32)
        d = random.uniform(0.15, 0.24)
        c = random.randrange(len(book_cols))
        S.box("book", x, x + w, BACK - 0.03 - d, BACK - 0.03, z + 0.02, z + 0.02 + h,
              S.mat(f"book{c}", book_cols[c], rough=0.5), bevel=0.002)
        x += w + random.uniform(0.0005, 0.004)
    if k == 1:   # a stack lying flat in the gap
        for j in range(4):
            S.box("flatbook", end + 0.04, end + 0.27 - j * 0.02, BACK - 0.27, BACK - 0.06, z + 0.02 + j * 0.035,
                  z + 0.05 + j * 0.035, S.mat(f"book{j + 3}", book_cols[j + 3], rough=0.5), bevel=0.002,
                  rot=(0, 0, random.uniform(-6, 6)))
    if k == 3:
        S.model("alarm_clock_01", (end + 0.16, BACK - 0.17, z + 0.02), rot_z=-20, height=0.12, name="shelf_clock")
S.model("wicker_basket_01", (2.0, BACK - 0.6, 0), rot_z=10, height=0.36)

# rug (mostly hidden behind the actor, but it shows around her feet on wide takes)
S.box("rug", -1.2, 1.2, -0.3, 1.45, 0, 0.012, S.pbr("rug", "wool_boucle", tile=0.4, tint=(0.70, 0.66, 0.62), recolor=True), bevel=0)

# ---------------------------------------------------------------- lights
if evening:
    S.hdri("residential_garden", light=0.08, seen=0.12, rot_z=140)
    S.point_light("lamp", (1.25, BACK - 0.2, 0.95), 40, kelvin=2600, radius=0.08)
    S.area_light("fill", (0, -1.4, 2.3), (0, BACK, 1.0), 2.5, 110, kelvin=3200)
else:
    S.hdri("residential_garden", light=1.0, seen=0.9, rot_z=140)
    S.area_light("window_day", ((wx0 + wx1) / 2, BACK + 0.4, 1.55), (0.2, 0.8, 0.9), 1.2, 120, kelvin=6800, size_y=1.2)
    # big soft front fill from behind the camera, like the flat light on the actor in the phone take
    S.area_light("front_fill", (0.3, -1.4, 1.9), (0, BACK, 1.1), 3.0, 130, kelvin=6000, size_y=1.6)
    S.area_light("ceiling_bounce", (0, 1.6, CEIL - 0.05), (0, 1.6, 0), 3.0, 25, kelvin=6000)

S.camera(a)
S.finish(a)
