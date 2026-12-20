"""Build and GPU-render Stage 1 minimal 3D prototype for wamodern-gothic-haori-set.

Strict rules:
- 3D panel-pattern construction only (NO Shrinkwrap, NO body-surface offset, NO patched gussets).
- Large outputs (.blend / PNGs) go to .image2outfit/products/wamodern-gothic-haori-set/stage1/.
- Lightweight metrics JSON goes to config/products/wamodern-gothic-haori-set/stage1-metrics.json.
- Run with Blender 4.2.23 LTS bundled Python:
    blender.exe --background --python tools/build_wamodern_haori_stage1.py
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

REPO_ROOT = Path(__file__).resolve().parents[1]
FBX_PATH = REPO_ROOT / "Assets" / "SiroinoWorks" / "SiroinoSotai" / "FBX" / "SiroinoSotai_PC.fbx"
OUT_DIR = REPO_ROOT / ".image2outfit" / "products" / "wamodern-gothic-haori-set" / "stage1"
METRICS_PATH = REPO_ROOT / "config" / "products" / "wamodern-gothic-haori-set" / "stage1-metrics.json"
BLEND_PATH = OUT_DIR / "wamodern_gothic_haori_stage1.blend"


def hex_to_rgba(hex_color: str, alpha: float = 1.0) -> tuple[float, float, float, float]:
    h = hex_color.lstrip("#")
    r = int(h[0:2], 16) / 255.0
    g = int(h[2:4], 16) / 255.0
    b = int(h[4:6], 16) / 255.0
    # sRGB to linear approximation
    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return (lin(r), lin(g), lin(b), alpha)


def make_material(
    name: str,
    hex_color: str,
    roughness: float,
    metallic: float = 0.0,
    specular: float = 0.5,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = hex_to_rgba(hex_color)
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metallic
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = specular
    return mat


def make_magenta_probe_material() -> bpy.types.Material:
    mat = bpy.data.materials.new(name="MAT_MagentaProbe")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Color"].default_value = (1.0, 0.0, 1.0, 1.0)
    emit.inputs["Strength"].default_value = 1.5
    nt.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    return mat


def clear_scene_and_import_body() -> tuple[bpy.types.Object, bpy.types.Object]:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=str(FBX_PATH))
    armature = None
    body = None
    for obj in bpy.data.objects:
        if obj.type == "ARMATURE":
            armature = obj
        elif obj.type == "MESH" and "Siroino" in obj.name:
            body = obj
    if armature is None or body is None:
        raise RuntimeError("Could not find Armature and SiroinoSotai_PC mesh after FBX import")
    return armature, body


def finish_mesh(name: str, bm: bmesh.types.BMesh, mat: bpy.types.Material, solidify: float = 0.0) -> bpy.types.Object:
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    for poly in mesh.polygons:
        poly.use_smooth = True
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(mat)
    if solidify > 0.0:
        mod = obj.modifiers.new(name="Solidify", type="SOLIDIFY")
        mod.thickness = solidify
        mod.offset = 1.0
    return obj


def add_lofted_panel(
    bm: bmesh.types.BMesh,
    rows: list[list[Vector]],
    closed_u: bool = False,
) -> None:
    vert_rows = [[bm.verts.new(p) for p in row] for row in rows]
    for r in range(len(vert_rows) - 1):
        r0 = vert_rows[r]
        r1 = vert_rows[r + 1]
        n = len(r0)
        count = n if closed_u else n - 1
        for i in range(count):
            j = (i + 1) % n
            bm.faces.new((r0[i], r0[j], r1[j], r1[i]))


def build_inner_top(mat: bpy.types.Material) -> bpy.types.Object:
    """Build panel-sewn Inner Top with strict 右前 (migi-mae) overlap.

    Viewer looking from -Y toward +Y:
    - +X is character's left (viewer's RIGHT) -> OVER panel (more negative Y)
    - -X is character's right (viewer's LEFT) -> UNDER panel (closer to body)
    Crossing line runs from viewer's upper-right (+X, neck) to lower-left (-X, waist) forming a 'y'.
    """
    bm = bmesh.new()

    # Torso back panel (z from 0.69 waist to 1.03 shoulder)
    z_levels = [0.68, 0.75, 0.84, 0.94, 1.025]
    rx_levels = [0.105, 0.095, 0.102, 0.118, 0.108]
    ry_back = [0.052, 0.044, 0.048, 0.056, 0.046]
    back_rows = []
    segs = 10
    for z, rx, ry in zip(z_levels, rx_levels, ry_back):
        row = []
        for i in range(segs + 1):
            t = i / segs
            ang = t * math.pi  # 0 (+X) -> pi (-X) across back (+Y)
            x = rx * math.cos(ang)
            y = -0.025 + ry * math.sin(ang)
            row.append(Vector((x, y, z)))
        back_rows.append(row)
    add_lofted_panel(bm, back_rows)

    # Under front panel (character's right, -X, viewer's LEFT -> goes UNDER)
    under_rows = []
    for z, rx in zip(z_levels, rx_levels):
        t_z = (z - 0.68) / (1.025 - 0.68)
        # Right edge at -X wraps toward +X near waist
        x_right_outer = -rx
        x_inner = 0.042 * (1.0 - t_z) - 0.015 * t_z
        row = []
        for i in range(7):
            u = i / 6.0
            x = x_right_outer * (1.0 - u) + x_inner * u
            # Slight bust curve
            bust = 0.032 * math.exp(-((z - 0.945) / 0.085) ** 2) * math.sin(u * math.pi)
            y = -0.068 - 0.018 * (1.0 - abs(x) / max(rx, 0.01)) - bust
            row.append(Vector((x, y, z)))
        under_rows.append(row)
    add_lofted_panel(bm, under_rows)

    # Over front panel (character's left, +X, viewer's RIGHT -> goes OVER in front!)
    # Runs from (+X, neck) down to (-X, waist) = 右前 (y-shape)
    over_rows = []
    for z, rx in zip(z_levels, rx_levels):
        t_z = (z - 0.68) / (1.025 - 0.68)
        x_left_outer = rx
        # At neck (t_z=1): x_inner ~ +0.022; at waist (t_z=0): crosses over to -0.048
        x_inner = -0.048 * (1.0 - t_z) + 0.022 * t_z
        row = []
        for i in range(7):
            u = i / 6.0
            x = x_left_outer * (1.0 - u) + x_inner * u
            bust = 0.034 * math.exp(-((z - 0.945) / 0.085) ** 2) * math.sin(u * math.pi)
            # Always 0.010m further forward (-Y) than under panel
            y = -0.078 - 0.020 * (1.0 - abs(x) / max(rx, 0.01)) - bust
            row.append(Vector((x, y, z)))
        over_rows.append(row)
    add_lofted_panel(bm, over_rows)

    # Collar trim band on OVER panel to make 右前 (y) unmistakably readable
    collar_rows = []
    for s in range(9):
        t_z = s / 8.0
        z = 0.69 + t_z * (1.032 - 0.69)
        x_c = -0.048 * (1.0 - t_z) + 0.022 * t_z
        bust = 0.028 * math.exp(-((z - 0.945) / 0.085) ** 2)
        y_c = -0.098 - bust
        collar_rows.append([
            Vector((x_c - 0.008, y_c - 0.004, z)),
            Vector((x_c + 0.014, y_c - 0.002, z)),
        ])
    add_lofted_panel(bm, collar_rows)

    # Short fitted inner sleeves along T-pose arms
    for side in (1.0, -1.0):
        s_rows = []
        for x_abs, r_y, r_z in [(0.085, 0.056, 0.056), (0.16, 0.050, 0.050), (0.24, 0.045, 0.045)]:
            row = []
            for k in range(12):
                a = (k / 12.0) * math.tau
                y = 0.006 + r_y * math.cos(a)
                z = 1.015 + r_z * math.sin(a)
                row.append(Vector((side * x_abs, y, z)))
            s_rows.append(row)
        add_lofted_panel(bm, s_rows, closed_u=True)

    return finish_mesh("InnerTop", bm, mat, solidify=0.0035)


def build_haori(mat: bpy.types.Material) -> bpy.types.Object:
    """Build independent panel-sewn Haori with wide wa-modern collar and large squared sleeves."""
    bm = bmesh.new()

    # Haori body panels (open front, loose boxy drape from shoulder z=1.04 down to mid-thigh z=0.50)
    z_levels = [0.50, 0.62, 0.74, 0.86, 0.97, 1.038]
    # Wide front opening so the white right-over-left inner top & cyan clasp read clearly
    open_x = [0.072, 0.068, 0.062, 0.055, 0.052, 0.048]
    half_w = [0.168, 0.160, 0.152, 0.148, 0.148, 0.132]
    y_front = [-0.118, -0.114, -0.110, -0.114, -0.116, -0.095]
    y_back = [0.088, 0.084, 0.078, 0.074, 0.072, 0.058]

    # Back panel
    back_rows = []
    segs = 12
    for z, w, yb in zip(z_levels, half_w, y_back):
        row = []
        for i in range(segs + 1):
            t = i / segs
            x = w * (1.0 - 2.0 * t)
            # Subtle center-back fullness drape
            drape = 0.012 * math.sin(t * math.pi)
            row.append(Vector((x, yb + drape, z)))
        back_rows.append(row)
    add_lofted_panel(bm, back_rows)

    # Left & Right front panels
    for side in (1.0, -1.0):
        f_rows = []
        for z, ox, w, yf, yb in zip(z_levels, open_x, half_w, y_front, y_back):
            row = [
                Vector((side * ox, yf, z)),
                Vector((side * (ox + 0.032), yf - 0.008, z)),
                Vector((side * (w * 0.82), yf + 0.010, z)),
                Vector((side * w, (yf + yb) * 0.5, z)),
                Vector((side * w, yb, z)),
            ]
            if side < 0:
                row.reverse()
            f_rows.append(row)
        add_lofted_panel(bm, f_rows)

    # Wide wa-modern lapel/collar framing the front opening
    for side in (1.0, -1.0):
        c_rows = []
        for z, ox, yf in zip(z_levels, open_x, y_front):
            c_rows.append([
                Vector((side * (ox - 0.006), yf - 0.012, z)),
                Vector((side * (ox + 0.026), yf - 0.016, z)),
            ])
        add_lofted_panel(bm, c_rows)

    # Large squared haori sleeves (角袖〜大袖) hanging dramatically beneath T-pose arms
    for side in (1.0, -1.0):
        x_stations = [0.132, 0.21, 0.30, 0.39, 0.44]
        top_z = [1.045, 1.052, 1.050, 1.045, 1.038]
        bot_z = [0.760, 0.725, 0.715, 0.725, 0.745]
        half_y = [0.095, 0.098, 0.095, 0.088, 0.078]

        s_rows = []
        for xs, tz, bz, hy in zip(x_stations, top_z, bot_z, half_y):
            cy = 0.006
            # Squared-off profile (6 points around cross section)
            pts = [
                Vector((side * xs, cy - hy * 0.85, tz)),
                Vector((side * xs, cy + hy * 0.85, tz)),
                Vector((side * xs, cy + hy, (tz + bz) * 0.5)),
                Vector((side * xs, cy + hy * 0.92, bz)),
                Vector((side * xs, cy - hy * 0.92, bz)),
                Vector((side * xs, cy - hy, (tz + bz) * 0.5)),
            ]
            s_rows.append(pts)
        add_lofted_panel(bm, s_rows, closed_u=True)

    return finish_mesh("Haori", bm, mat, solidify=0.004)


def build_tapered_trousers(mat: bpy.types.Material) -> bpy.types.Object:
    """Build panel-sewn tapered trousers with continuous front-back crotch curve and waistband."""
    bm = bmesh.new()

    # Waistband + upper pelvis ring (z=0.66..0.775)
    waist_levels = [
        (0.775, 0.112, 0.074, -0.028),
        (0.730, 0.120, 0.080, -0.024),
        (0.665, 0.128, 0.088, -0.018),
    ]
    w_rows = []
    segs = 20
    for z, rx, ry, cy in waist_levels:
        row = []
        for i in range(segs):
            a = (i / segs) * math.tau
            row.append(Vector((rx * math.cos(a), cy + ry * math.sin(a), z)))
        w_rows.append(row)
    add_lofted_panel(bm, w_rows, closed_u=True)

    # Continuous leg tubes from hip/crotch junction (z=0.665) tapered cleanly to ankle (z=0.095)
    leg_levels = [
        (0.665, 0.064, 0.070, 0.080, -0.018),
        (0.600, 0.060, 0.064, 0.074, -0.016),
        (0.490, 0.058, 0.057, 0.064, -0.014),
        (0.390, 0.056, 0.052, 0.057, -0.010),
        (0.260, 0.056, 0.045, 0.049, 0.000),
        (0.160, 0.056, 0.039, 0.043, 0.006),
        (0.095, 0.056, 0.035, 0.039, 0.009),
    ]
    for side in (1.0, -1.0):
        l_rows = []
        for z, cx_abs, rx, ry, cy in leg_levels:
            row = []
            for i in range(segs):
                a = (i / segs) * math.tau
                x = side * cx_abs + rx * math.cos(a)
                y = cy + ry * math.sin(a)
                row.append(Vector((x, y, z)))
            l_rows.append(row)
        add_lofted_panel(bm, l_rows, closed_u=True)

    # Continuous crotch saddle bridge closing center gap between upper legs
    saddle_rows = []
    for k in range(7):
        t = k / 6.0  # front (-Y) to back (+Y)
        y = -0.085 + t * 0.145
        z = 0.615 - 0.020 * math.sin(t * math.pi)
        saddle_rows.append([
            Vector((-0.028, y, z)),
            Vector((0.0, y, z - 0.006)),
            Vector((0.028, y, z)),
        ])
    add_lofted_panel(bm, saddle_rows)

    return finish_mesh("TaperedTrousers", bm, mat, solidify=0.003)


def build_clasp(cyan_mat: bpy.types.Material, metal_mat: bpy.types.Material) -> list[bpy.types.Object]:
    """Single chest-center accent: Ramune cyan (#A8DDF4) kumihimo cord + gunmetal (#4A5260) clasp."""
    objs = []

    # Gunmetal clasp centerpiece
    bm_m = bmesh.new()
    bmesh.ops.create_cube(bm_m, size=1.0, matrix=Matrix.Diagonal((0.028, 0.012, 0.018, 1.0)))
    bmesh.ops.translate(bm_m, verts=bm_m.verts, vec=Vector((0.0, -0.132, 0.875)))
    clasp_metal = finish_mesh("Clasp_Hardware", bm_m, metal_mat)
    objs.append(clasp_metal)

    # Ramune cyan kumihimo cord linking left & right haori lapels through center clasp
    bm_c = bmesh.new()
    curve_pts = [
        Vector((-0.068, -0.122, 0.880)),
        Vector((-0.036, -0.130, 0.876)),
        Vector((0.0, -0.132, 0.875)),
        Vector((0.036, -0.130, 0.876)),
        Vector((0.068, -0.122, 0.880)),
    ]
    rings = []
    r = 0.0055
    for p in curve_pts:
        ring = []
        for i in range(8):
            a = (i / 8.0) * math.tau
            ring.append(Vector((p.x, p.y + r * math.cos(a), p.z + r * math.sin(a))))
        rings.append(ring)
    add_lofted_panel(bm_c, rings, closed_u=True)
    # Small hanging braided tassel tail
    t_rows = []
    for z, rad in [(0.868, 0.005), (0.835, 0.006), (0.800, 0.0045)]:
        ring = []
        for i in range(8):
            a = (i / 8.0) * math.tau
            ring.append(Vector((rad * math.cos(a), -0.132 + rad * math.sin(a), z)))
        t_rows.append(ring)
    add_lofted_panel(bm_c, t_rows, closed_u=True)
    cord = finish_mesh("Clasp_Kumihimo", bm_c, cyan_mat)
    objs.append(cord)

    return objs


def build_boots(mat: bpy.types.Material) -> bpy.types.Object:
    """Simple dark matte leather low boots."""
    bm = bmesh.new()
    for side in (1.0, -1.0):
        cx = side * 0.056
        levels = [
            (0.035, 0.044, 0.095, -0.055),
            (0.065, 0.043, 0.092, -0.052),
            (0.105, 0.040, 0.050, 0.006),
            (0.135, 0.039, 0.046, 0.008),
        ]
        rows = []
        segs = 14
        for z, rx, ry, cy in levels:
            row = []
            for i in range(segs):
                a = (i / segs) * math.tau
                row.append(Vector((cx + rx * math.cos(a), cy + ry * math.sin(a), z)))
            rows.append(row)
        add_lofted_panel(bm, rows, closed_u=True)
    return finish_mesh("DarkLowBoots", bm, mat, solidify=0.003)


def bind_to_armature(armature: bpy.types.Object, objs: list[bpy.types.Object]) -> None:
    for obj in objs:
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        armature.select_set(True)
        bpy.context.view_layer.objects.active = armature
        try:
            bpy.ops.object.parent_set(type="ARMATURE_AUTO")
        except Exception:
            bpy.ops.object.parent_set(type="ARMATURE_NAME")


def reset_pose(armature: bpy.types.Object) -> None:
    for pb in armature.pose.bones:
        pb.rotation_mode = "XYZ"
        pb.rotation_euler = Euler((0.0, 0.0, 0.0), "XYZ")
        pb.location = Vector((0.0, 0.0, 0.0))


def apply_pose(armature: bpy.types.Object, pose_name: str) -> None:
    reset_pose(armature)
    pb = armature.pose.bones
    if pose_name == "natural":
        # Gently lower arms from T-pose into relaxed natural standing
        if "UpperArm_L" in pb:
            pb["UpperArm_L"].rotation_euler = Euler((0.0, 0.0, math.radians(-58)), "XYZ")
        if "UpperArm_R" in pb:
            pb["UpperArm_R"].rotation_euler = Euler((0.0, 0.0, math.radians(58)), "XYZ")
    elif pose_name == "arms_up":
        if "UpperArm_L" in pb:
            pb["UpperArm_L"].rotation_euler = Euler((0.0, 0.0, math.radians(55)), "XYZ")
        if "UpperArm_R" in pb:
            pb["UpperArm_R"].rotation_euler = Euler((0.0, 0.0, math.radians(-55)), "XYZ")
    elif pose_name == "seated":
        if "Hips" in pb:
            pb["Hips"].location = Vector((0.0, 0.0, -0.26))
        if "UpperLeg_L" in pb:
            pb["UpperLeg_L"].rotation_euler = Euler((math.radians(-85), 0.0, 0.0), "XYZ")
        if "UpperLeg_R" in pb:
            pb["UpperLeg_R"].rotation_euler = Euler((math.radians(-85), 0.0, 0.0), "XYZ")
        if "LowerLeg_L" in pb:
            pb["LowerLeg_L"].rotation_euler = Euler((math.radians(85), 0.0, 0.0), "XYZ")
        if "LowerLeg_R" in pb:
            pb["LowerLeg_R"].rotation_euler = Euler((math.radians(85), 0.0, 0.0), "XYZ")
        if "UpperArm_L" in pb:
            pb["UpperArm_L"].rotation_euler = Euler((math.radians(-20), 0.0, math.radians(-55)), "XYZ")
        if "UpperArm_R" in pb:
            pb["UpperArm_R"].rotation_euler = Euler((math.radians(-20), 0.0, math.radians(55)), "XYZ")
    bpy.context.view_layer.update()


def setup_render_engine() -> str:
    scene = bpy.context.scene
    scene.render.resolution_x = 1024
    scene.render.resolution_y = 1024
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"

    # Dark slate world background
    world = bpy.data.worlds.new("DarkSlateWorld")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value = hex_to_rgba("#1E242E")
    bg.inputs["Strength"].default_value = 0.65

    # Lighting
    for name, loc, energy, size in [
        ("KeyLight", (1.6, -2.0, 1.9), 260.0, 1.8),
        ("FillLight", (-1.8, -1.6, 1.4), 120.0, 2.2),
        ("RimLight", (0.2, 2.2, 1.8), 180.0, 1.6),
    ]:
        ldata = bpy.data.lights.new(name=name, type="AREA")
        ldata.energy = energy
        ldata.size = size
        lobj = bpy.data.objects.new(name=name, object_data=ldata)
        bpy.context.collection.objects.link(lobj)
        lobj.location = loc
        direction = Vector((0.0, 0.0, 0.65)) - lobj.location
        lobj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()

    # Camera
    cdata = bpy.data.cameras.new("Cam")
    cdata.lens = 50.0
    cam = bpy.data.objects.new("Cam", cdata)
    bpy.context.collection.objects.link(cam)
    scene.camera = cam

    # Try Cycles GPU
    engine_label = "CYCLES_CPU"
    try:
        scene.render.engine = "CYCLES"
        scene.cycles.samples = 24
        scene.cycles.use_denoising = False
        prefs = bpy.context.preferences.addons["cycles"].preferences
        prefs.compute_device_type = "CUDA"
        prefs.get_devices()
        gpu_found = False
        for d in prefs.devices:
            if d.type in ("CUDA", "OPTIX"):
                d.use = True
                gpu_found = True
        if gpu_found:
            scene.cycles.device = "GPU"
            engine_label = "CYCLES_GPU_CUDA"
        else:
            scene.cycles.device = "CPU"
    except Exception:
        scene.render.engine = "BLENDER_EEVEE_NEXT"
        engine_label = "BLENDER_EEVEE_NEXT"

    return engine_label


def aim_camera(loc: tuple[float, float, float], target: tuple[float, float, float]) -> None:
    cam = bpy.context.scene.camera
    cam.location = Vector(loc)
    direction = Vector(target) - cam.location
    cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def measure_magenta_ratio(png_path: Path) -> float:
    img = bpy.data.images.load(str(png_path), check_existing=False)
    pixels = img.pixels[:]
    total = len(pixels) // 4
    magenta = 0
    for i in range(0, len(pixels), 4):
        r, g, b = pixels[i], pixels[i + 1], pixels[i + 2]
        if r > 0.55 and g < 0.30 and b > 0.55:
            magenta += 1
    bpy.data.images.remove(img)
    return round(magenta / max(total, 1), 6)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    METRICS_PATH.parent.mkdir(parents=True, exist_ok=True)

    armature, body = clear_scene_and_import_body()
    original_body_mats = list(body.data.materials)

    mat_haori = make_material("MAT_Haori_Dark", "#161B26", roughness=0.88, metallic=0.0, specular=0.25)
    mat_inner = make_material("MAT_Inner_White", "#F2F4F7", roughness=0.90, metallic=0.0, specular=0.20)
    mat_pants = make_material("MAT_Trousers_Dark", "#161B26", roughness=0.86, metallic=0.0, specular=0.25)
    mat_cyan = make_material("MAT_Accent_Ramune", "#A8DDF4", roughness=0.55, metallic=0.05, specular=0.45)
    mat_metal = make_material("MAT_Hardware_Gunmetal", "#4A5260", roughness=0.22, metallic=0.92, specular=0.80)
    mat_boot = make_material("MAT_Boots_Leather", "#1A1D24", roughness=0.68, metallic=0.0, specular=0.35)
    mat_magenta = make_magenta_probe_material()

    inner = build_inner_top(mat_inner)
    haori = build_haori(mat_haori)
    trousers = build_tapered_trousers(mat_pants)
    clasp_objs = build_clasp(mat_cyan, mat_metal)
    boots = build_boots(mat_boot)

    garments = [inner, haori, trousers, boots, *clasp_objs]
    bind_to_armature(armature, garments)

    engine_label = setup_render_engine()

    # Save blend file in natural pose
    apply_pose(armature, "natural")
    bpy.ops.wm.save_as_mainfile(filepath=str(BLEND_PATH))

    def render(filename: str) -> Path:
        out_path = OUT_DIR / filename
        bpy.context.scene.render.filepath = str(out_path)
        bpy.ops.render.render(write_still=True)
        return out_path

    # 1. front.png (Haori ON)
    haori.hide_render = False
    apply_pose(armature, "natural")
    aim_camera((0.0, -2.15, 0.68), (0.0, 0.0, 0.60))
    render("front.png")

    # 2. side_three_quarter.png
    aim_camera((1.45, -1.55, 0.72), (0.0, 0.0, 0.62))
    render("side_three_quarter.png")

    # 3. back.png
    aim_camera((0.0, 2.15, 0.68), (0.0, 0.0, 0.60))
    render("back.png")

    # 4. haori_off_front.png (verify 右前 y-overlap + trousers)
    haori.hide_render = True
    for obj in clasp_objs:
        obj.hide_render = True
    aim_camera((0.0, -1.95, 0.70), (0.0, 0.0, 0.62))
    render("haori_off_front.png")

    # 5. arms_up.png
    haori.hide_render = False
    for obj in clasp_objs:
        obj.hide_render = False
    apply_pose(armature, "arms_up")
    aim_camera((0.0, -2.35, 0.76), (0.0, 0.0, 0.66))
    render("arms_up.png")

    # 6. seated.png
    apply_pose(armature, "seated")
    aim_camera((1.15, -1.75, 0.68), (0.0, 0.0, 0.45))
    render("seated.png")

    # Magenta exposure probes
    body.data.materials.clear()
    body.data.materials.append(mat_magenta)

    apply_pose(armature, "natural")
    aim_camera((0.0, -2.15, 0.68), (0.0, 0.0, 0.60))
    p_mag_front = render("magenta_front.png")

    apply_pose(armature, "arms_up")
    aim_camera((0.0, -2.35, 0.76), (0.0, 0.0, 0.66))
    p_mag_arms = render("magenta_arms_up.png")

    apply_pose(armature, "seated")
    aim_camera((1.15, -1.75, 0.68), (0.0, 0.0, 0.45))
    p_mag_seated = render("magenta_seated.png")

    # Restore original body materials
    body.data.materials.clear()
    for m in original_body_mats:
        body.data.materials.append(m)

    metrics = {
        "schemaVersion": 1,
        "productId": "wamodern-gothic-haori-set",
        "stage": 1,
        "renderEngine": engine_label,
        "resolution": "1024x1024",
        "constructionMethod": "3d-panel-pattern-no-shrinkwrap-no-gusset",
        "blendPath": str(BLEND_PATH.relative_to(REPO_ROOT)).replace("\\", "/"),
        "outputDir": str(OUT_DIR.relative_to(REPO_ROOT)).replace("\\", "/"),
        "magentaExposureRatio": {
            "front": measure_magenta_ratio(p_mag_front),
            "arms_up": measure_magenta_ratio(p_mag_arms),
            "seated": measure_magenta_ratio(p_mag_seated),
        },
        "materialSeparation": {
            "haori": {"color": "#161B26", "roughness": 0.88, "metallic": 0.0},
            "innerTop": {"color": "#F2F4F7", "roughness": 0.90, "metallic": 0.0, "overlap": "migi-mae (right-over-left y-shape)"},
            "trousers": {"color": "#161B26", "roughness": 0.86, "metallic": 0.0},
            "kumihimo": {"color": "#A8DDF4", "roughness": 0.55, "metallic": 0.05},
            "claspHardware": {"color": "#4A5260", "roughness": 0.22, "metallic": 0.92},
        },
    }
    METRICS_PATH.write_text(json.dumps(metrics, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("STAGE1_METRICS_OK:", json.dumps(metrics, ensure_ascii=False))


if __name__ == "__main__":
    main()
