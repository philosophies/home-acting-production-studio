"""Shared helpers for Blender set scripts (run inside Blender: blender -b --python sets/<name>.py -- ARGS).

Every set script calls  args = setlib.parse()  first and  setlib.finish(args)  last.
Units are metres. The camera looks down +Y from the origin; floor is z = 0.
"""
import argparse, math, os, random, sys

import bpy


def parse(extra=None):
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="PNG to write")
    ap.add_argument("--blend", help="also save the scene here, for editing by hand")
    ap.add_argument("--width", type=int, default=1152)
    ap.add_argument("--height", type=int, default=640)
    ap.add_argument("--scale", type=int, default=2, help="render at this multiple of width/height")
    ap.add_argument("--samples", type=int, default=256)
    ap.add_argument("--light", default="day", help="lighting variant the set script understands (day / evening ...)")
    ap.add_argument("--cam-height", type=float, default=1.25, help="lens height in m (match the real phone)")
    ap.add_argument("--focal", type=float, default=26.0, help="full-frame equivalent focal length in mm")
    ap.add_argument("--tilt", type=float, default=-2.0, help="camera pitch in degrees (negative = looking down)")
    ap.add_argument("--focus", type=float, default=1.0, help="focus distance in m (where the actor stands)")
    ap.add_argument("--fstop", type=float, default=4.0, help="lower = blurrier background; 0 = no depth of field")
    ap.add_argument("--exposure", type=float, default=0.0)
    ap.add_argument("--seed", type=int, default=1)
    if extra:
        extra(ap)
    a = ap.parse_args(argv)
    random.seed(a.seed)
    reset()
    return a


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    for c in (bpy.data.materials, bpy.data.meshes, bpy.data.lights, bpy.data.cameras):
        for x in list(c):
            c.remove(x)


# ---------------------------------------------------------------- materials
_mats = {}


def mat(name, color, rough=0.6, metal=0.0, emit=None, strength=0.0, alpha=1.0):
    if name in _mats:
        return _mats[name]
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    b.inputs["Alpha"].default_value = alpha
    if emit:
        b.inputs["Emission Color"].default_value = (*emit, 1)
        b.inputs["Emission Strength"].default_value = strength
    _mats[name] = m
    return m


def noisy_mat(name, c1, c2, scale=8.0, rough=0.6, stretch=(1, 1, 1), bump=0.0):
    """Two-colour procedural material (wood, fabric, plaster). stretch elongates the grain."""
    if name in _mats:
        return _mats[name]
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    b.inputs["Roughness"].default_value = rough
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = stretch
    nz = nt.nodes.new("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = scale
    nz.inputs["Detail"].default_value = 8
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (*c1, 1)
    ramp.color_ramp.elements[1].color = (*c2, 1)
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
    nt.links.new(mp.outputs["Vector"], nz.inputs["Vector"])
    nt.links.new(nz.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], b.inputs["Base Color"])
    if bump:
        bp = nt.nodes.new("ShaderNodeBump")
        bp.inputs["Strength"].default_value = bump
        nt.links.new(nz.outputs["Fac"], bp.inputs["Height"])
        nt.links.new(bp.outputs["Normal"], b.inputs["Normal"])
    _mats[name] = m
    return m


# ---------------------------------------------------------------- geometry
def _finish(o, m, bevel, smooth):
    if m:
        o.data.materials.append(m)
    if bevel:
        bm = o.modifiers.new("bevel", "BEVEL")
        bm.width = bevel
        bm.segments = 3
    if smooth:
        sub = o.modifiers.new("subsurf", "SUBSURF")
        sub.levels = sub.render_levels = smooth
    if bevel or smooth:
        bpy.ops.object.shade_smooth()
    return o


def box(name, x0, x1, y0, y1, z0, z1, m=None, bevel=0.004, smooth=0, rot=(0, 0, 0)):
    """Axis-aligned box from min/max corners (easier to place furniture against walls)."""
    bpy.ops.mesh.primitive_cube_add(size=1, location=((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2),
                                    rotation=[math.radians(r) for r in rot])
    o = bpy.context.object
    o.name = name
    o.scale = (x1 - x0, y1 - y0, z1 - z0)
    bpy.ops.object.transform_apply(scale=True)
    return _finish(o, m, bevel, smooth)


def cyl(name, x, y, z0, z1, r, m=None, verts=32, r_top=None, bevel=0.0):
    if r_top is None:
        bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=r, depth=z1 - z0, location=(x, y, (z0 + z1) / 2))
    else:
        bpy.ops.mesh.primitive_cone_add(vertices=verts, radius1=r, radius2=r_top, depth=z1 - z0, location=(x, y, (z0 + z1) / 2))
    o = bpy.context.object
    o.name = name
    return _finish(o, m, bevel, 0)


def sphere(name, loc, r, m=None, scale=(1, 1, 1), sub=2):
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=sub, radius=r, location=loc)
    o = bpy.context.object
    o.name = name
    o.scale = scale
    bpy.ops.object.shade_smooth()
    if m:
        o.data.materials.append(m)
    return o


def plane(name, loc, size, rot=(90, 0, 0), m=None):
    """Vertical plane facing the camera by default (rot 90 about X). size = (w, h)."""
    bpy.ops.mesh.primitive_plane_add(size=1, location=loc, rotation=[math.radians(r) for r in rot])
    o = bpy.context.object
    o.name = name
    o.scale = (size[0], size[1], 1)
    if m:
        o.data.materials.append(m)
    return o


def area_light(name, loc, target, size, power, kelvin=6500, size_y=None):
    bpy.ops.object.light_add(type="AREA", location=loc)
    o = bpy.context.object
    o.name = name
    L = o.data
    L.shape = "RECTANGLE"
    L.size = size
    L.size_y = size_y or size
    L.energy = power
    L.color = kelvin_rgb(kelvin)
    aim(o, target)
    return o


def point_light(name, loc, power, kelvin=2700, radius=0.05):
    bpy.ops.object.light_add(type="POINT", location=loc)
    o = bpy.context.object
    o.name = name
    o.data.energy = power
    o.data.shadow_soft_size = radius
    o.data.color = kelvin_rgb(kelvin)
    return o


def aim(o, target):
    from mathutils import Vector
    d = Vector(target) - o.location
    o.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()


def kelvin_rgb(k):
    """Approximate blackbody colour (Tanner Helland), normalised to max 1."""
    t = k / 100.0
    r = 255 if t <= 66 else 329.7 * (t - 60) ** -0.1332
    g = 99.47 * math.log(t) - 161.1 if t <= 66 else 288.1 * (t - 60) ** -0.0755
    b = 255 if t >= 66 else (0 if t <= 19 else 138.5 * math.log(t - 10) - 305.0)
    c = [max(0.0, min(255.0, v)) / 255.0 for v in (r, g, b)]
    mx = max(c)
    return tuple(v / mx for v in c)


def world(color=(0.05, 0.05, 0.06), strength=1.0):
    w = bpy.data.worlds.new("world")
    bpy.context.scene.world = w
    w.use_nodes = True
    bg = w.node_tree.nodes["Background"]
    bg.inputs["Color"].default_value = (*color, 1)
    bg.inputs["Strength"].default_value = strength


# ---------------------------------------------------------------- camera + render
def camera(a):
    bpy.ops.object.camera_add(location=(0, 0, a.cam_height), rotation=(math.radians(90 + a.tilt), 0, 0))
    cam = bpy.context.object
    cam.name = "phone"
    cam.data.sensor_fit = "HORIZONTAL"
    cam.data.sensor_width = 36
    cam.data.lens = a.focal
    if a.fstop > 0:
        cam.data.dof.use_dof = True
        cam.data.dof.focus_distance = a.focus
        cam.data.dof.aperture_fstop = a.fstop
    bpy.context.scene.camera = cam
    return cam


def finish(a):
    s = bpy.context.scene
    s.render.engine = "CYCLES"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for kind in ("OPTIX", "CUDA", "NONE"):
        try:
            prefs.compute_device_type = kind
            prefs.get_devices()
            gpus = [d for d in prefs.devices if d.type == kind]
            if gpus or kind == "NONE":
                for d in prefs.devices:
                    d.use = d.type == kind
                break
        except TypeError:
            continue
    s.cycles.device = "GPU" if prefs.compute_device_type != "NONE" else "CPU"
    s.cycles.samples = a.samples
    s.cycles.use_denoising = True
    s.cycles.seed = a.seed
    s.render.resolution_x = a.width * a.scale
    s.render.resolution_y = a.height * a.scale
    s.render.resolution_percentage = 100
    s.view_settings.view_transform = "AgX"
    s.view_settings.exposure = a.exposure
    s.render.image_settings.file_format = "PNG"
    s.render.image_settings.color_depth = "8"
    s.render.filepath = os.path.abspath(a.out)
    if a.blend:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(a.blend))
    print("SET device", s.cycles.device, prefs.compute_device_type, "res", s.render.resolution_x, s.render.resolution_y)
    bpy.ops.render.render(write_still=True)
    print("SET wrote", s.render.filepath)


# ---------------------------------------------------------------- downloaded assets (sets/assets/polyhaven, CC0)
ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "polyhaven")


def _tex(asset, *keys):
    import glob
    for k in keys:
        hits = [p for p in glob.glob(os.path.join(ASSETS, asset, "textures", f"*_{k}_*.jpg")) if "artwork" not in p]
        if hits:
            return hits[0]
    return None


def pbr(name, asset, tile=1.0, tint=None, normal=0.6, rot=0.0, recolor=False, relief_only=False):
    """Material from a Poly Haven texture set, box-projected in object space so it never stretches on scaled
    boxes. tile = metres covered by one repeat. tint multiplies the colour.
    recolor=True: drop the texture's own colour (Poly Haven fabrics come blue, plaid, brown...) and keep only its
    light/dark detail, normalised so the result averages to tint.  relief_only=True: flat tint, texture only
    supplies roughness and the normal map (weave without the pattern)."""
    if name in _mats:
        return _mats[name]
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (1 / tile, 1 / tile, 1 / tile)
    mp.inputs["Rotation"].default_value = (0, 0, math.radians(rot))
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])

    def img(path, colour):
        n = nt.nodes.new("ShaderNodeTexImage")
        n.image = bpy.data.images.load(path, check_existing=True)
        n.image.colorspace_settings.name = "sRGB" if colour else "Non-Color"
        n.projection = "BOX"
        n.projection_blend = 0.25
        nt.links.new(mp.outputs["Vector"], n.inputs["Vector"])
        return n

    d = img(_tex(asset, "diff", "diffuse"), True)
    col = d.outputs["Color"]
    if relief_only:
        rgb = nt.nodes.new("ShaderNodeRGB")
        rgb.outputs[0].default_value = (*(tint or (0.8, 0.8, 0.8)), 1)
        col, tint = rgb.outputs[0], None
    elif recolor:
        import numpy as np
        im = d.image
        px = np.empty(len(im.pixels), dtype=np.float32)
        im.pixels.foreach_get(px)
        px = px.reshape(-1, 4)[::7, :3]
        mean = float((px @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)).mean()) or 0.5
        bw = nt.nodes.new("ShaderNodeRGBToBW")
        nt.links.new(col, bw.inputs["Color"])
        gain = nt.nodes.new("ShaderNodeMath")
        gain.operation = "MULTIPLY"
        gain.inputs[1].default_value = 1.0 / mean
        nt.links.new(bw.outputs["Val"], gain.inputs[0])
        col = gain.outputs["Value"]
    if tint:
        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        mix.blend_type = "MULTIPLY"
        mix.inputs["Factor"].default_value = 1.0
        mix.inputs["B"].default_value = (*tint, 1)
        nt.links.new(col, mix.inputs["A"])
        col = mix.outputs["Result"]
    nt.links.new(col, b.inputs["Base Color"])
    r = _tex(asset, "rough", "roughness")
    if r:
        nt.links.new(img(r, False).outputs["Color"], b.inputs["Roughness"])
    else:
        arm = _tex(asset, "arm")
        if arm:
            sep = nt.nodes.new("ShaderNodeSeparateColor")
            nt.links.new(img(arm, False).outputs["Color"], sep.inputs["Color"])
            nt.links.new(sep.outputs["Green"], b.inputs["Roughness"])
    nrm = _tex(asset, "nor_gl")
    if nrm and normal:
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nm.inputs["Strength"].default_value = normal
        nt.links.new(img(nrm, False).outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], b.inputs["Normal"])
    _mats[name] = m
    return m


def hdri(asset, light=1.0, seen=1.0, rot_z=0.0):
    """Environment from a Poly Haven HDRI. light = strength for lighting, seen = strength the camera sees
    (through windows), so the view outside can be exposed separately from the light it throws in."""
    import glob
    path = glob.glob(os.path.join(ASSETS, asset, "*.hdr"))[0]
    w = bpy.data.worlds.new("world")
    bpy.context.scene.world = w
    w.use_nodes = True
    nt = w.node_tree
    bg = nt.nodes["Background"]
    env = nt.nodes.new("ShaderNodeTexEnvironment")
    env.image = bpy.data.images.load(path)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Rotation"].default_value = (0, 0, math.radians(rot_z))
    nt.links.new(tc.outputs["Generated"], mp.inputs["Vector"])
    nt.links.new(mp.outputs["Vector"], env.inputs["Vector"])
    nt.links.new(env.outputs["Color"], bg.inputs["Color"])
    lp = nt.nodes.new("ShaderNodeLightPath")
    mx = nt.nodes.new("ShaderNodeMix")
    mx.data_type = "FLOAT"
    mx.inputs["A"].default_value = light
    mx.inputs["B"].default_value = seen
    nt.links.new(lp.outputs["Is Camera Ray"], mx.inputs["Factor"])
    nt.links.new(mx.outputs["Result"], bg.inputs["Strength"])


def model(asset, loc, rot_z=0.0, height=None, width=None, scale=1.0, name=None, rot=None, center=False, hide=("glass",)):
    """Import a Poly Haven glTF prop, rest its bottom on loc's z, centre it on loc's x/y.
    height / width (m) rescale it to a real size; otherwise its own (real-world) scale is kept."""
    import glob
    from mathutils import Vector
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=glob.glob(os.path.join(ASSETS, asset, "*.gltf"))[0])
    new = [o for o in bpy.data.objects if o not in before]
    root = bpy.data.objects.new(name or asset, None)
    bpy.context.collection.objects.link(root)
    for o in new:
        if o.parent is None:
            o.parent = root
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(c) for o in new if o.type == "MESH" for c in o.bound_box]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    s = scale
    if height:
        s = height / (hi.z - lo.z)
    elif width:
        s = width / max(hi.x - lo.x, hi.y - lo.y)
    for o in new:
        if o.parent is root:
            o.location -= Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, (lo.z + hi.z) / 2 if center else lo.z))
        for sl in getattr(o, "material_slots", []):
            if sl.material and any(h in sl.material.name.lower() for h in hide):
                sl.material = mat("clear", (1, 1, 1), alpha=0.0)   # e.g. picture-frame glass over swapped-in art
    root.scale = (s, s, s)
    root.rotation_euler = [math.radians(r) for r in rot] if rot else (0, 0, math.radians(rot_z))
    root.location = loc
    return root, new


def swap_image(objs, contains, path):
    """Replace an image used by an imported prop (e.g. the artwork in a picture frame) with another file."""
    img = bpy.data.images.load(path, check_existing=True)
    for o in objs:
        for slot in getattr(o, "material_slots", []):
            if slot.material and slot.material.use_nodes:
                for n in slot.material.node_tree.nodes:
                    if n.type == "TEX_IMAGE" and n.image and contains in n.image.name:
                        print("SWAP", slot.material.name, n.image.name, "->", os.path.basename(path))
                        n.image = img


def retint(objs, tint):
    """Re-colour an imported prop: keep its texture's light/dark detail, replace the hue with tint."""
    done = set()
    for o in objs:
        for sl in getattr(o, "material_slots", []):
            m = sl.material
            if not m or m in done or not m.use_nodes:
                continue
            done.add(m)
            nt = m.node_tree
            b = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
            if not b or not b.inputs["Base Color"].links:
                continue
            src = b.inputs["Base Color"].links[0].from_socket
            bw = nt.nodes.new("ShaderNodeRGBToBW")
            mix = nt.nodes.new("ShaderNodeMix")
            mix.data_type = "RGBA"
            mix.blend_type = "MULTIPLY"
            mix.inputs["Factor"].default_value = 1.0
            mix.inputs["B"].default_value = (*tint, 1)
            nt.links.new(src, bw.inputs["Color"])
            nt.links.new(bw.outputs["Val"], mix.inputs["A"])
            nt.links.new(mix.outputs["Result"], b.inputs["Base Color"])


# ---------------------------------------------------------------- cloth (bedding, throws)
def drape(name, x0, x1, y0, y1, z, m, colliders, frames=45, cuts=48, thickness=0.01, pin_back=False, bending=0.8, friction=8):
    """Drop a cloth sheet from height z onto the colliders and freeze the result (real folds over edges)."""
    bpy.ops.mesh.primitive_plane_add(size=1, location=((x0 + x1) / 2, (y0 + y1) / 2, z))
    o = bpy.context.object
    o.name = name
    o.scale = (x1 - x0, y1 - y0, 1)
    bpy.ops.object.transform_apply(scale=True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.subdivide(number_cuts=cuts)
    bpy.ops.object.mode_set(mode="OBJECT")
    if pin_back:
        vg = o.vertex_groups.new(name="pin")
        vg.add([v.index for v in o.data.vertices if v.co.y > (y1 - y0) / 2 - 0.02], 1.0, "REPLACE")
    for c in colliders:
        if not c.collision:
            c.modifiers.new("collision", "COLLISION")
        c.collision.thickness_outer = 0.01
        c.collision.cloth_friction = friction
    cl = o.modifiers.new("cloth", "CLOTH")
    cs = cl.settings
    cs.quality = 8
    cs.mass = 0.4
    cs.tension_stiffness = cs.compression_stiffness = 12
    cs.bending_stiffness = bending
    cl.collision_settings.use_self_collision = True
    cl.collision_settings.distance_min = 0.006
    if pin_back:
        cs.vertex_group_mass = "pin"
    sc = bpy.context.scene
    cl.point_cache.frame_start = 1
    cl.point_cache.frame_end = frames
    for f in range(1, frames + 1):
        sc.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get()
    mesh = bpy.data.meshes.new_from_object(o.evaluated_get(dg))
    zs = [v.co.z for v in mesh.vertices]
    print(f"DRAPE {name}: z {min(zs) + o.location.z:.3f}..{max(zs) + o.location.z:.3f} (dropped from {z})")
    o.modifiers.clear()
    o.data = mesh
    sc.frame_set(1)
    sol = o.modifiers.new("thick", "SOLIDIFY")
    sol.thickness = thickness
    sub = o.modifiers.new("subsurf", "SUBSURF")
    sub.levels = sub.render_levels = 1
    o.data.materials.clear()
    o.data.materials.append(m)
    for p in o.data.polygons:
        p.use_smooth = True
    return o
