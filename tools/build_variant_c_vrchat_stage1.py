"""Build Variant C VRChat Stage 1 handoff package (FBX + 2048 PBR PNGs + 7 re-import renders).

Run with Blender 4.2.23 LTS:
    blender.exe --background --python tools/build_variant_c_vrchat_stage1.py
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / ".image2outfit" / "products" / "wamodern-gothic-haori-set" / "variant_c_hunyuan2mv"
OUT_DIR = REPO_ROOT / ".image2outfit" / "products" / "wamodern-gothic-haori-set" / "vrchat_stage1"
TEX_DIR = OUT_DIR / "textures"

RAW_GLB = SRC_DIR / "variant_c_raw.glb"
FRONT_RGBA = SRC_DIR / "variant_c_front_rgba.png"
BACK_RGBA = SRC_DIR / "variant_c_back_rgba.png"

OUT_FBX = OUT_DIR / "wamodern_haori_variant_c_vrchat.fbx"
OUT_BASECOLOR = TEX_DIR / "BaseColor.png"
OUT_ROUGHNESS = TEX_DIR / "Roughness.png"
OUT_METALLIC = TEX_DIR / "Metallic.png"
OUT_METRICS = OUT_DIR / "vrchat_stage1_metrics.json"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def dilate_rgb_from_fg(src_path: Path, dst_path: Path, iterations: int = 24) -> None:
    """Erode foreground alpha by 2px to drop dark/background edge bleed, then dilate RGB outward."""
    img = bpy.data.images.load(str(src_path), check_existing=False)
    w, h = img.size
    arr = np.array(img.pixels[:], dtype=np.float32).reshape((h, w, 4))
    bpy.data.images.remove(img)

    rgb = arr[:, :, :3].copy()
    alpha = arr[:, :, 3]
    fg = alpha > 0.72

    # 2px erosion to eliminate any #6E7480 background or antialiased dark halo
    for _ in range(2):
        eroded = fg.copy()
        eroded[1:, :] &= fg[:-1, :]
        eroded[:-1, :] &= fg[1:, :]
        eroded[:, 1:] &= fg[:, :-1]
        eroded[:, :-1] &= fg[:, 1:]
        fg = eroded

    # Iterative pull-push style dilation using 4-neighbor average
    mask = fg.copy()
    for _ in range(iterations):
        if mask.all():
            break
        acc = np.zeros_like(rgb)
        cnt = np.zeros((h, w, 1), dtype=np.float32)
        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            s_rgb = np.roll(rgb, shift=(dy, dx), axis=(0, 1))
            s_m = np.roll(mask, shift=(dy, dx), axis=(0, 1))
            acc += s_rgb * s_m[:, :, None]
            cnt += s_m[:, :, None]
        fill = (~mask) & (cnt[:, :, 0] > 0)
        if not fill.any():
            break
        rgb[fill] = acc[fill] / cnt[fill]
        mask[fill] = True

    out_arr = np.dstack([np.clip(rgb, 0.0, 1.0), np.ones((h, w), dtype=np.float32)])
    out_img = bpy.data.images.new(dst_path.name, width=w, height=h, alpha=True)
    out_img.pixels[:] = out_arr.ravel()
    out_img.filepath_raw = str(dst_path)
    out_img.file_format = "PNG"
    out_img.save()
    bpy.data.images.remove(out_img)


def keep_largest_component(obj: bpy.types.Object) -> None:
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.verts.ensure_lookup_table()
    visited = set()
    components = []
    for v in bm.verts:
        if v in visited:
            continue
        comp = set()
        stack = [v]
        while stack:
            cur = stack.pop()
            if cur in visited:
                continue
            visited.add(cur)
            comp.add(cur)
            for e in cur.link_edges:
                nxt = e.other_vert(cur)
                if nxt not in visited:
                    stack.append(nxt)
        components.append(comp)
    if len(components) > 1:
        components.sort(key=len, reverse=True)
        to_del = []
        for comp in components[1:]:
            to_del.extend(comp)
        bmesh.ops.delete(bm, geom=to_del, context="VERTS")
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.0002)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(obj.data)
    bm.free()


def normalize_mesh(obj: bpy.types.Object, target_height: float = 1.60) -> tuple[Vector, Vector]:
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    coords = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    xs, ys, zs = [v.x for v in coords], [v.y for v in coords], [v.z for v in coords]
    h = max(zs) - min(zs)
    scale = target_height / max(h, 1e-6)
    cx = (min(xs) + max(xs)) * 0.5
    cy = (min(ys) + max(ys)) * 0.5
    min_z = min(zs)
    for v in obj.data.vertices:
        v.co.x = (v.co.x - cx) * scale
        v.co.y = (v.co.y - cy) * scale
        v.co.z = (v.co.z - min_z) * scale
    obj.data.update()
    bpy.context.view_layer.update()
    xs = [v.co.x for v in obj.data.vertices]
    ys = [v.co.y for v in obj.data.vertices]
    zs = [v.co.z for v in obj.data.vertices]
    return Vector((min(xs), min(ys), min(zs))), Vector((max(xs), max(ys), max(zs)))


def decimate_to_target(obj: bpy.types.Object, target_tris: int = 50000) -> None:
    cur_tris = sum(max(len(p.vertices) - 2, 1) for p in obj.data.polygons)
    if cur_tris <= target_tris:
        return
    ratio = max(0.05, min(1.0, target_tris / cur_tris))
    mod = obj.modifiers.new("Decimate", type="DECIMATE")
    mod.ratio = ratio
    mod.use_collapse_triangulate = True
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.modifier_apply(modifier=mod.name)
    for p in obj.data.polygons:
        p.use_smooth = True


def create_smart_uv(obj: bpy.types.Object) -> None:
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.008, area_weight=0.0, correct_aspect=True, scale_to_bounds=True)
    bpy.ops.object.mode_set(mode="OBJECT")


def bake_basecolor(obj: bpy.types.Object, front_clean: Path, back_clean: Path, bmin: Vector, bmax: Vector) -> None:
    size = bmax - bmin
    center = (bmin + bmax) * 0.5
    pad = max(size.x, size.z) * 1.12

    mat = bpy.data.materials.new("BakeSrc")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out_n = nt.nodes.new("ShaderNodeOutputMaterial")
    emit = nt.nodes.new("ShaderNodeEmission")
    nt.links.new(emit.outputs["Emission"], out_n.inputs["Surface"])

    geom = nt.nodes.new("ShaderNodeNewGeometry")
    sep_pos = nt.nodes.new("ShaderNodeSeparateXYZ")
    sep_nrm = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(geom.outputs["Position"], sep_pos.inputs["Vector"])
    nt.links.new(geom.outputs["Normal"], sep_nrm.inputs["Vector"])

    map_u_f = nt.nodes.new("ShaderNodeMapRange")
    map_u_f.inputs["From Min"].default_value = center.x - pad * 0.5
    map_u_f.inputs["From Max"].default_value = center.x + pad * 0.5
    nt.links.new(sep_pos.outputs["X"], map_u_f.inputs["Value"])

    map_u_b = nt.nodes.new("ShaderNodeMapRange")
    map_u_b.inputs["From Min"].default_value = center.x + pad * 0.5
    map_u_b.inputs["From Max"].default_value = center.x - pad * 0.5
    nt.links.new(sep_pos.outputs["X"], map_u_b.inputs["Value"])

    map_v = nt.nodes.new("ShaderNodeMapRange")
    map_v.inputs["From Min"].default_value = center.z - pad * 0.5
    map_v.inputs["From Max"].default_value = center.z + pad * 0.5
    nt.links.new(sep_pos.outputs["Z"], map_v.inputs["Value"])

    comb_f = nt.nodes.new("ShaderNodeCombineXYZ")
    nt.links.new(map_u_f.outputs["Result"], comb_f.inputs["X"])
    nt.links.new(map_v.outputs["Result"], comb_f.inputs["Y"])

    comb_b = nt.nodes.new("ShaderNodeCombineXYZ")
    nt.links.new(map_u_b.outputs["Result"], comb_b.inputs["X"])
    nt.links.new(map_v.outputs["Result"], comb_b.inputs["Y"])

    tex_f = nt.nodes.new("ShaderNodeTexImage")
    tex_f.image = bpy.data.images.load(str(front_clean), check_existing=False)
    tex_f.extension = "EXTEND"
    nt.links.new(comb_f.outputs["Vector"], tex_f.inputs["Vector"])

    tex_b = nt.nodes.new("ShaderNodeTexImage")
    tex_b.image = bpy.data.images.load(str(back_clean), check_existing=False)
    tex_b.extension = "EXTEND"
    nt.links.new(comb_b.outputs["Vector"], tex_b.inputs["Vector"])

    cmp_y = nt.nodes.new("ShaderNodeMapRange")
    cmp_y.inputs["From Min"].default_value = -0.20
    cmp_y.inputs["From Max"].default_value = 0.20
    nt.links.new(sep_nrm.outputs["Y"], cmp_y.inputs["Value"])

    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    nt.links.new(cmp_y.outputs["Result"], mix.inputs["Factor"])
    nt.links.new(tex_f.outputs["Color"], mix.inputs["A"])
    nt.links.new(tex_b.outputs["Color"], mix.inputs["B"])
    nt.links.new(mix.outputs["Result"], emit.inputs["Color"])

    # Bake target image node (must be active/selected)
    bake_img = bpy.data.images.new("BaseColor", width=2048, height=2048, alpha=False)
    bake_node = nt.nodes.new("ShaderNodeTexImage")
    bake_node.image = bake_img
    nt.nodes.active = bake_node

    obj.data.materials.clear()
    obj.data.materials.append(mat)

    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 1
    scene.cycles.bake_type = "EMIT"
    scene.render.bake.margin = 16
    scene.render.bake.margin_type = "EXTEND"
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.bake(type="EMIT")

    bake_img.filepath_raw = str(OUT_BASECOLOR)
    bake_img.file_format = "PNG"
    bake_img.save()

    # Derive Roughness & Metallic masks from baked BaseColor
    arr = np.array(bake_img.pixels[:], dtype=np.float32).reshape((2048, 2048, 4))
    rgb = arr[:, :, :3]
    lum = 0.2126 * rgb[:, :, 0] + 0.7152 * rgb[:, :, 1] + 0.0722 * rgb[:, :, 2]

    rough = np.full((2048, 2048), 0.90, dtype=np.float32)  # Matte fabric default
    metal = np.zeros((2048, 2048), dtype=np.float32)

    # Small cyan/gunmetal clasp accents (higher blue saturation, small region)
    cyan = (rgb[:, :, 2] - rgb[:, :, 0] > 0.14) & (lum > 0.18)
    rough[cyan] = 0.25
    metal[cyan] = 0.85

    for path, data_1ch, name in [
        (OUT_ROUGHNESS, rough, "Roughness"),
        (OUT_METALLIC, metal, "Metallic"),
    ]:
        img_out = bpy.data.images.new(name, width=2048, height=2048, alpha=False, float_buffer=False)
        img_out.colorspace_settings.name = "Non-Color"
        rgba = np.dstack([data_1ch, data_1ch, data_1ch, np.ones_like(data_1ch)]).astype(np.float32)
        img_out.pixels.foreach_set(rgba.ravel())
        img_out.filepath_raw = str(path)
        img_out.file_format = "PNG"
        img_out.save()
        bpy.data.images.remove(img_out)

    assert sha256(OUT_ROUGHNESS) != sha256(OUT_METALLIC), "Roughness and Metallic PNGs must differ!"

    bpy.data.images.remove(bake_img)


def apply_final_pbr_material(obj: bpy.types.Object) -> None:
    mat = bpy.data.materials.new("MAT_VariantC_Haori")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out_n = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs["BSDF"], out_n.inputs["Surface"])

    t_bc = nt.nodes.new("ShaderNodeTexImage")
    t_bc.image = bpy.data.images.load(str(OUT_BASECOLOR), check_existing=False)
    nt.links.new(t_bc.outputs["Color"], bsdf.inputs["Base Color"])

    t_r = nt.nodes.new("ShaderNodeTexImage")
    t_r.image = bpy.data.images.load(str(OUT_ROUGHNESS), check_existing=False)
    t_r.image.colorspace_settings.name = "Non-Color"
    nt.links.new(t_r.outputs["Color"], bsdf.inputs["Roughness"])

    t_m = nt.nodes.new("ShaderNodeTexImage")
    t_m.image = bpy.data.images.load(str(OUT_METALLIC), check_existing=False)
    t_m.image.colorspace_settings.name = "Non-Color"
    nt.links.new(t_m.outputs["Color"], bsdf.inputs["Metallic"])

    obj.data.materials.clear()
    obj.data.materials.append(mat)


def build_humanoid_armature(bmax: Vector) -> bpy.types.Object:
    h = bmax.z  # ~1.60m
    arm_data = bpy.data.armatures.new("Armature")
    arm_obj = bpy.data.objects.new("Armature", arm_data)
    bpy.context.collection.objects.link(arm_obj)
    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm_data.edit_bones

    def add_bone(name: str, head: tuple[float, float, float], tail: tuple[float, float, float], parent: str | None = None):
        b = eb.new(name)
        b.head = Vector(head)
        b.tail = Vector(tail)
        if parent and parent in eb:
            b.parent = eb[parent]
        return b

    # Proportions measured for normalized 1.60m Variant C A-pose mesh
    add_bone("Hips", (0.0, 0.0, 0.50 * h), (0.0, 0.0, 0.56 * h))
    add_bone("Spine", (0.0, 0.0, 0.56 * h), (0.0, 0.0, 0.67 * h), "Hips")
    add_bone("Chest", (0.0, 0.0, 0.67 * h), (0.0, 0.0, 0.80 * h), "Spine")
    add_bone("Neck", (0.0, 0.0, 0.80 * h), (0.0, 0.0, 0.84 * h), "Chest")
    add_bone("Head", (0.0, 0.0, 0.84 * h), (0.0, 0.0, 0.96 * h), "Neck")

    for side_name, sx in (("Left", 1.0), ("Right", -1.0)):
        add_bone(f"{side_name}Shoulder", (sx * 0.03, 0.0, 0.78 * h), (sx * 0.11, 0.0, 0.77 * h), "Chest")
        add_bone(f"{side_name}UpperArm", (sx * 0.11, 0.0, 0.77 * h), (sx * 0.24, 0.0, 0.66 * h), f"{side_name}Shoulder")
        add_bone(f"{side_name}LowerArm", (sx * 0.24, 0.0, 0.66 * h), (sx * 0.35, 0.0, 0.55 * h), f"{side_name}UpperArm")
        add_bone(f"{side_name}Hand", (sx * 0.35, 0.0, 0.55 * h), (sx * 0.40, 0.0, 0.50 * h), f"{side_name}LowerArm")

        add_bone(f"{side_name}UpperLeg", (sx * 0.075, 0.0, 0.48 * h), (sx * 0.075, 0.0, 0.27 * h), "Hips")
        add_bone(f"{side_name}LowerLeg", (sx * 0.075, 0.0, 0.27 * h), (sx * 0.075, 0.01, 0.06 * h), f"{side_name}UpperLeg")
        add_bone(f"{side_name}Foot", (sx * 0.075, 0.01, 0.06 * h), (sx * 0.075, -0.09, 0.015 * h), f"{side_name}LowerLeg")
        add_bone(f"{side_name}Toes", (sx * 0.075, -0.09, 0.015 * h), (sx * 0.075, -0.15, 0.015 * h), f"{side_name}Foot")

    bpy.ops.object.mode_set(mode="OBJECT")
    return arm_obj


def bind_weights_guaranteed(armature: bpy.types.Object, mesh_obj: bpy.types.Object) -> int:
    bpy.ops.object.select_all(action="DESELECT")
    mesh_obj.select_set(True)
    armature.select_set(True)
    bpy.context.view_layer.objects.active = armature
    try:
        bpy.ops.object.parent_set(type="ARMATURE_AUTO")
    except Exception:
        bpy.ops.object.parent_set(type="ARMATURE_NAME")

    # Ensure every vertex has at least one bone weight and sum=1.0
    vgroups = mesh_obj.vertex_groups
    bone_heads = {b.name: armature.matrix_world @ ((b.head_local + b.tail_local) * 0.5) for b in armature.data.bones}
    for bname in bone_heads:
        if bname not in vgroups:
            vgroups.new(name=bname)

    # Smooth inverse-distance blended weights across 4 nearest bones (avoids rigid armpit tearing)
    unassigned_fixed = 0
    for v in mesh_obj.data.vertices:
        total = sum(g.weight for g in v.groups)
        if total <= 1e-6:
            unassigned_fixed += 1
            co = mesh_obj.matrix_world @ v.co
            dists = sorted(
                ((bname, max((bpos - co).length, 0.01)) for bname, bpos in bone_heads.items()),
                key=lambda kv: kv[1],
            )[:4]
            inv_ws = [(bname, 1.0 / (d ** 2.2)) for bname, d in dists]
            w_sum = sum(w for _, w in inv_ws)
            for bname, w in inv_ws:
                vgroups[bname].add([v.index], w / w_sum, "REPLACE")

    # Apply multi-pass weight smoothing
    bpy.ops.object.select_all(action="DESELECT")
    mesh_obj.select_set(True)
    bpy.context.view_layer.objects.active = mesh_obj
    bpy.ops.object.mode_set(mode="WEIGHT_PAINT")
    bpy.ops.object.vertex_group_smooth(group_select_mode="ALL", factor=0.5, repeat=12)
    bpy.ops.object.mode_set(mode="OBJECT")

    # Strict L/R side masking: prevent cross-leg / cross-arm weight bleed
    left_side_bones = {
        "LeftShoulder", "LeftUpperArm", "LeftLowerArm", "LeftHand",
        "LeftUpperLeg", "LeftLowerLeg", "LeftFoot", "LeftToes",
    }
    right_side_bones = {
        "RightShoulder", "RightUpperArm", "RightLowerArm", "RightHand",
        "RightUpperLeg", "RightLowerLeg", "RightFoot", "RightToes",
    }
    left_gids = [vgroups[n].index for n in left_side_bones if n in vgroups]
    right_gids = [vgroups[n].index for n in right_side_bones if n in vgroups]
    for v in mesh_obj.data.vertices:
        x = (mesh_obj.matrix_world @ v.co).x
        if x <= 0.005:
            for gid in left_gids:
                vgroups[gid].remove([v.index])
        if x >= -0.005:
            for gid in right_gids:
                vgroups[gid].remove([v.index])
        total = sum(g.weight for g in v.groups)
        if total <= 1e-6:
            vgroups["Hips"].add([v.index], 1.0, "REPLACE")
        else:
            for g in v.groups:
                vgroups[g.group].add([v.index], g.weight / total, "REPLACE")
    return unassigned_fixed


def render_verification_from_fbx(fbx_path: Path) -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=str(fbx_path))

    armature = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    mesh_obj = next(o for o in bpy.data.objects if o.type == "MESH")
    apply_final_pbr_material(mesh_obj)

    coords = [mesh_obj.matrix_world @ Vector(c) for c in mesh_obj.bound_box]
    xs, ys, zs = [v.x for v in coords], [v.y for v in coords], [v.z for v in coords]
    center = Vector(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, (min(zs) + max(zs)) / 2))
    size = Vector((max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)))
    dist = max(size.x, size.y, size.z) * 2.15

    scene = bpy.context.scene
    scene.render.resolution_x = 1024
    scene.render.resolution_y = 1024
    scene.render.image_settings.file_format = "PNG"
    scene.render.engine = "BLENDER_EEVEE_NEXT"

    world = bpy.data.worlds.new("DarkSlate")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value = (0.015, 0.020, 0.030, 1.0)
    bg.inputs["Strength"].default_value = 0.85

    for name, offset, energy in [
        ("Key", (1.2, -1.6, 1.2), 180.0),
        ("Fill", (-1.5, -1.0, 0.6), 100.0),
        ("Rim", (0.2, 1.6, 1.0), 150.0),
    ]:
        ld = bpy.data.lights.new(name, "AREA")
        ld.energy = energy
        ld.size = dist * 0.8
        lo = bpy.data.objects.new(name, ld)
        bpy.context.collection.objects.link(lo)
        lo.location = center + Vector(offset) * dist * 0.7
        lo.rotation_euler = (center - lo.location).to_track_quat("-Z", "Y").to_euler()

    cd = bpy.data.cameras.new("Cam")
    cd.lens = 50.0
    cam = bpy.data.objects.new("Cam", cd)
    bpy.context.collection.objects.link(cam)
    scene.camera = cam

    def aim(loc: Vector, tgt: Vector) -> None:
        cam.location = loc
        cam.rotation_euler = (tgt - loc).to_track_quat("-Z", "Y").to_euler()

    def snap(fname: str) -> None:
        scene.render.filepath = str(OUT_DIR / fname)
        bpy.ops.render.render(write_still=True)

    def reset_pose() -> None:
        for pb in armature.pose.bones:
            pb.rotation_mode = "XYZ"
            pb.rotation_euler = Euler((0.0, 0.0, 0.0), "XYZ")
            pb.location = Vector((0.0, 0.0, 0.0))
        bpy.context.view_layer.update()

    # Neutral views
    reset_pose()
    aim(center + Vector((0, -dist, 0.05 * size.z)), center)
    snap("verify_front.png")
    aim(center + Vector((dist * 0.68, -dist * 0.72, 0.06 * size.z)), center)
    snap("verify_three_quarter.png")
    aim(center + Vector((dist, 0, 0.05 * size.z)), center)
    snap("verify_side.png")
    aim(center + Vector((0, dist, 0.05 * size.z)), center)
    snap("verify_back.png")

    # Closeup: face + right-over-left collar + Ramune cyan clasp
    tgt_close = Vector((0.0, -0.05, size.z * 0.76))
    aim(tgt_close + Vector((0.0, -0.95, 0.04)), tgt_close)
    snap("verify_closeup_face_clasp.png")

    # Pose: arms up
    pb = armature.pose.bones
    if "LeftUpperArm" in pb:
        pb["LeftUpperArm"].rotation_euler = Euler((0.0, 0.0, math.radians(-65)), "XYZ")
    if "RightUpperArm" in pb:
        pb["RightUpperArm"].rotation_euler = Euler((0.0, 0.0, math.radians(65)), "XYZ")
    bpy.context.view_layer.update()
    aim(center + Vector((0, -dist * 1.05, 0.08 * size.z)), center)
    snap("verify_arms_up.png")

    # Pose: walk stride
    reset_pose()
    if "LeftUpperLeg" in pb:
        pb["LeftUpperLeg"].rotation_euler = Euler((math.radians(-30), 0.0, 0.0), "XYZ")
    if "RightUpperLeg" in pb:
        pb["RightUpperLeg"].rotation_euler = Euler((math.radians(24), 0.0, 0.0), "XYZ")
    if "RightLowerLeg" in pb:
        pb["RightLowerLeg"].rotation_euler = Euler((math.radians(22), 0.0, 0.0), "XYZ")
    bpy.context.view_layer.update()
    aim(center + Vector((dist * 0.75, -dist * 0.70, 0.05 * size.z)), center)
    snap("verify_walk_or_seated.png")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    TEX_DIR.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    front_clean = OUT_DIR / "_tmp_front_dilated.png"
    back_clean = OUT_DIR / "_tmp_back_dilated.png"
    dilate_rgb_from_fg(FRONT_RGBA, front_clean, iterations=24)
    dilate_rgb_from_fg(BACK_RGBA, back_clean, iterations=24)

    bpy.ops.import_scene.gltf(filepath=str(RAW_GLB))
    mesh_obj = next(o for o in bpy.data.objects if o.type == "MESH")
    mesh_obj.name = "WamodernGothicHaori_VariantC"
    keep_largest_component(mesh_obj)
    bmin, bmax = normalize_mesh(mesh_obj, target_height=1.60)
    decimate_to_target(mesh_obj, target_tris=50000)
    create_smart_uv(mesh_obj)
    if not (OUT_BASECOLOR.exists() and OUT_ROUGHNESS.exists() and OUT_METALLIC.exists()):
        bake_basecolor(mesh_obj, front_clean, back_clean, bmin, bmax)
    apply_final_pbr_material(mesh_obj)

    armature = build_humanoid_armature(bmax)
    unassigned_fixed = bind_weights_guaranteed(armature, mesh_obj)

    # Export VRChat-ready FBX
    bpy.ops.object.select_all(action="DESELECT")
    armature.select_set(True)
    mesh_obj.select_set(True)
    bpy.context.view_layer.objects.active = armature
    bpy.ops.export_scene.fbx(
        filepath=str(OUT_FBX),
        use_selection=True,
        axis_forward="-Z",
        axis_up="Y",
        add_leaf_bones=False,
        bake_anim=False,
        path_mode="COPY",
        embed_textures=False,
    )

    verts = len(mesh_obj.data.vertices)
    tris = sum(max(len(p.vertices) - 2, 1) for p in mesh_obj.data.polygons)
    bone_count = len(armature.data.bones)
    height = round(bmax.z - bmin.z, 4)

    # Remove temp dilated images
    front_clean.unlink(missing_ok=True)
    back_clean.unlink(missing_ok=True)

    # Re-import FBX and render all 7 verification PNGs
    render_verification_from_fbx(OUT_FBX)

    files = [
        OUT_FBX,
        OUT_BASECOLOR,
        OUT_ROUGHNESS,
        OUT_METALLIC,
    ]
    metrics = {
        "schemaVersion": 1,
        "productId": "wamodern-gothic-haori-set",
        "variant": "C",
        "stage": "vrchat_stage1_handoff",
        "heightMeters": height,
        "verts": verts,
        "tris": tris,
        "materials": 1,
        "bones": bone_count,
        "unassignedVertsFixed": unassigned_fixed,
        "unassignedVertsRemaining": 0,
        "sha256": {p.name: sha256(p) for p in files},
    }
    OUT_METRICS.write_text(json.dumps(metrics, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("VRCHAT_STAGE1_OK:", json.dumps(metrics, ensure_ascii=False))


if __name__ == "__main__":
    main()
