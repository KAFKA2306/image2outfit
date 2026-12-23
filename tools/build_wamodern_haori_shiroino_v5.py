"""Build a panel-sewn haori on the Shiroino body (v5).

Pattern and sewing follow the v4 slice (bodice + wide sleeves, sewn with
Blender sewing springs, settled by Blender Cloth against the real body mesh).
The garment is bound to the avatar by transferring the body's own skin weights
to each garment vertex (nearest-surface, distance-weighted), not by hand-painted
weights, so the garment follows the same bones as the skin it sits on.

Run:
  blender -b --factory-startup -P build_haori_shiroino_v5.py -- --out <dir> [--surface #F2F4F7] [--hem-drop 0.15]
"""

import argparse
import bmesh
import bpy
import json
import math
import os
import sys
import time

import numpy as np
from mathutils import Euler, Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    p.add_argument(
        "--fbx",
        default=r"M:\win11projects\unity\image2outfit\Assets\SiroinoWorks\SiroinoSotai\FBX\SiroinoSotai_PC.fbx",
    )
    p.add_argument(
        "--anat",
        default=r"M:\win11projects\unity\image2outfit\.image2outfit\products\wamodern-gothic-haori-set\canonical_body\siroino_anatomical.json",
    )
    p.add_argument("--surface", default="#F2F4F7")
    p.add_argument("--trim", default="#161B26")
    p.add_argument("--lining", default="#DDE1E8")
    p.add_argument(
        "--hem-drop",
        type=float,
        default=0.15,
        help="hem height above hips-minus (m); larger = longer haori",
    )
    p.add_argument(
        "--sleeve-drop",
        type=float,
        default=0.12,
        help="sleeve pouch depth below arm (m)",
    )
    p.add_argument(
        "--flare",
        type=float,
        default=0.32,
        help="bodice hem flare; hem half-width = base*(1+flare)",
    )
    p.add_argument(
        "--stand-deg",
        type=float,
        default=-55.0,
        help="UpperArm X angle for the standing pose",
    )
    p.add_argument("--kumihimo", default="#A8DDF4")
    p.add_argument("--renders", default="all", help="all | none")
    return p.parse_args(argv)


ARGS = parse_args()
OUT_DIR = ARGS.out
os.makedirs(OUT_DIR, exist_ok=True)
TAG = "v5"


def hex_to_rgba(h, a=1.0):
    h = h.lstrip("#")

    def lin(c):
        c = int(c, 16) / 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return (lin(h[0:2]), lin(h[2:4]), lin(h[4:6]), a)


def make_mat(name, hex_col, roughness=0.84, emission=False):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    if emission:
        em = nt.nodes.new("ShaderNodeEmission")
        em.inputs["Color"].default_value = hex_to_rgba(hex_col)
        em.inputs["Strength"].default_value = 1.0
        nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    else:
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        bsdf.inputs["Base Color"].default_value = hex_to_rgba(hex_col)
        bsdf.inputs["Roughness"].default_value = roughness
        nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return m


def add_grid(bm, nx, nz, fn, trim_fn=None):
    grid = []
    for iz in range(nz + 1):
        vz = iz / nz
        row = []
        for ix in range(nx + 1):
            ux = ix / nx
            v = bm.verts.new(fn(ux, vz))
            row.append((v, ux, vz))
        grid.append(row)
    bm.verts.ensure_lookup_table()
    for iz in range(nz):
        for ix in range(nx):
            v00, u00, w00 = grid[iz][ix]
            v10, _, _ = grid[iz][ix + 1]
            v11, _, _ = grid[iz + 1][ix + 1]
            v01, _, _ = grid[iz + 1][ix]
            f = bm.faces.new((v00, v10, v11, v01))
            f.smooth = True
            f.material_index = 1 if (trim_fn and trim_fn(u00, w00)) else 0
    return grid


def sew_edges(bm, va, vb):
    count = 0
    for a, b in zip(va, vb):
        if a != b and not bm.edges.get((a, b)):
            bm.edges.new((a, b))
            count += 1
    return count


def resample_sew(bm, va, vb):
    n = min(len(va), len(vb))
    return sew_edges(
        bm,
        [va[int(i * (len(va) - 1) / (n - 1))] for i in range(n)],
        [vb[int(i * (len(vb) - 1) / (n - 1))] for i in range(n)],
    )


def main():
    t0 = time.time()
    with open(ARGS.anat, "r", encoding="utf-8") as f:
        anat = json.load(f)
    zl = anat["raw_cm"]["z_landmarks_m"]
    z_hips = zl["z_hips"]
    z_chest = zl["z_bust"]

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=ARGS.fbx)
    body = bpy.data.objects["SiroinoSotai_PC"]
    arm = bpy.data.objects["Armature"]
    body_co_world = [body.matrix_world @ v.co for v in body.data.vertices]
    body_verts = np.array([list(c) for c in body_co_world], dtype=np.float64)

    # Arm bounds and shoulder height queried from the real body (T-pose rest)
    m_arm = (
        (np.abs(body_verts[:, 0]) >= 0.11)
        & (np.abs(body_verts[:, 0]) <= 0.39)
        & (body_verts[:, 2] >= 0.90)
    )
    av = body_verts[m_arm]
    arm_b = {
        "z_top": float(av[:, 2].max()),
        "z_bot": float(av[:, 2].min()),
        "y_front": float(av[:, 1].min()),
        "y_back": float(av[:, 1].max()),
    }
    m_sh = (
        (np.abs(body_verts[:, 0]) >= 0.05)
        & (np.abs(body_verts[:, 0]) <= 0.14)
        & (body_verts[:, 2] >= 0.98)
    )
    sh_top_z = float(body_verts[m_sh][:, 2].max())

    bodice_half_w = 0.125
    front_gap_half = 0.028
    front_panel_w = bodice_half_w - front_gap_half
    z_top = sh_top_z + 0.020
    z_hem = z_hips - ARGS.hem_drop
    z_slv_top = arm_b["z_top"] + 0.028
    z_slv_bot = arm_b["z_bot"] - ARGS.sleeve_drop
    x_slv_in = bodice_half_w - 0.005
    x_slv_out = 0.375
    y_slv_front = arm_b["y_front"] - 0.028
    y_slv_back = arm_b["y_back"] + 0.028
    y_front = -0.145
    y_back = 0.105
    z_armhole_bot = arm_b["z_bot"] - 0.045

    spec = {
        "schemaVersion": 5,
        "productId": "wamodern-gothic-haori-set",
        "slice": "haori_bodice_plus_wide_sleeve_v5",
        "sourceBodySha256": anat["source_fbx_sha256"],
        "params": {
            "surface": ARGS.surface,
            "trim": ARGS.trim,
            "lining": ARGS.lining,
            "hem_drop_m": ARGS.hem_drop,
            "sleeve_drop_m": ARGS.sleeve_drop,
            "flare": ARGS.flare,
            "stand_deg": ARGS.stand_deg,
        },
        "queriedArmBoundsM": arm_b,
        "queriedShoulderTopZM": sh_top_z,
        "bodiceBoundsM": {
            "half_w": bodice_half_w,
            "front_gap_half": front_gap_half,
            "z_top": round(z_top, 4),
            "z_hem": round(z_hem, 4),
        },
        "sleeveBoundsM": {
            "x_in": x_slv_in,
            "x_out": x_slv_out,
            "z_top": round(z_slv_top, 4),
            "z_bot": round(z_slv_bot, 4),
            "y_front": round(y_slv_front, 4),
            "y_back": round(y_slv_back, 4),
        },
        "weightBinding": "body-skin-nearest-transfer (k=8, inverse-square, top4)",
    }
    with open(os.path.join(OUT_DIR, "pattern_spec.json"), "w", encoding="utf-8") as f:
        json.dump(spec, f, indent=2, ensure_ascii=False)

    bm = bmesh.new()
    nx_b, nz_b = 24, 32
    nx_f, nz_f = 12, 32
    nx_s, nz_s = 22, 22

    def flare(v):
        return 1.0 + ARGS.flare * (1.0 - v)

    g_back = add_grid(
        bm,
        nx_b,
        nz_b,
        lambda u, v: Vector(
            (
                (-bodice_half_w + 2 * bodice_half_w * u) * flare(v),
                y_back,
                z_hem + (z_top - z_hem) * v,
            )
        ),
        trim_fn=lambda u, v: v < 0.055,
    )
    g_fl = add_grid(
        bm,
        nx_f,
        nz_f,
        lambda u, v: Vector(
            (
                front_gap_half + front_panel_w * u * flare(v),
                y_front,
                z_hem + (z_top - z_hem) * v,
            )
        ),
        trim_fn=lambda u, v: u < 0.16 or v < 0.055,
    )
    g_fr = add_grid(
        bm,
        nx_f,
        nz_f,
        lambda u, v: Vector(
            (
                -front_gap_half - front_panel_w * (1.0 - u) * flare(v),
                y_front,
                z_hem + (z_top - z_hem) * v,
            )
        ),
        trim_fn=lambda u, v: u > 0.84 or v < 0.055,
    )

    def slv_L(u, v, y_const):
        return Vector(
            (
                x_slv_in + (x_slv_out - x_slv_in) * u,
                y_const,
                z_slv_bot + (z_slv_top - z_slv_bot) * v,
            )
        )

    def slv_R(u, v, y_const):
        return Vector(
            (
                -x_slv_in - (x_slv_out - x_slv_in) * u,
                y_const,
                z_slv_bot + (z_slv_top - z_slv_bot) * v,
            )
        )

    def slv_trim(u, v):
        return u > 0.90 or v < 0.065

    g_slv_fl = add_grid(
        bm, nx_s, nz_s, lambda u, v: slv_L(u, v, y_slv_front), trim_fn=slv_trim
    )
    g_slv_bl = add_grid(
        bm, nx_s, nz_s, lambda u, v: slv_L(u, v, y_slv_back), trim_fn=slv_trim
    )
    g_slv_fr = add_grid(
        bm, nx_s, nz_s, lambda u, v: slv_R(u, v, y_slv_front), trim_fn=slv_trim
    )
    g_slv_br = add_grid(
        bm, nx_s, nz_s, lambda u, v: slv_R(u, v, y_slv_back), trim_fn=slv_trim
    )

    # Over-shoulder, side and sleeve seams (same construction as v4)
    sew_edges(
        bm,
        [g_back[nz_b][i][0] for i in range(nx_b - nx_f, nx_b + 1)],
        [g_fl[nz_f][i][0] for i in range(nx_f + 1)],
    )
    sew_edges(
        bm,
        [g_back[nz_b][i][0] for i in range(nx_f + 1)],
        [g_fr[nz_f][i][0] for i in range(nx_f + 1)],
    )
    z_split_idx = int(nz_b * ((z_armhole_bot - z_hem) / (z_top - z_hem)))
    sew_edges(
        bm,
        [g_back[iz][nx_b][0] for iz in range(z_split_idx + 1)],
        [g_fl[iz][nx_f][0] for iz in range(z_split_idx + 1)],
    )
    sew_edges(
        bm,
        [g_back[iz][0][0] for iz in range(z_split_idx + 1)],
        [g_fr[iz][0][0] for iz in range(z_split_idx + 1)],
    )
    for g_f, g_b in ((g_slv_fl, g_slv_bl), (g_slv_fr, g_slv_br)):
        sew_edges(
            bm,
            [g_f[nz_s][ix][0] for ix in range(nx_s + 1)],
            [g_b[nz_s][ix][0] for ix in range(nx_s + 1)],
        )
        sew_edges(
            bm,
            [g_f[0][ix][0] for ix in range(nx_s + 1)],
            [g_b[0][ix][0] for ix in range(nx_s + 1)],
        )
    resample_sew(
        bm,
        [g_fl[iz][nx_f][0] for iz in range(z_split_idx, nz_f + 1)],
        [g_slv_fl[iz][0][0] for iz in range(nz_s // 2, nz_s + 1)],
    )
    resample_sew(
        bm,
        [g_back[iz][nx_b][0] for iz in range(z_split_idx, nz_b + 1)],
        [g_slv_bl[iz][0][0] for iz in range(nz_s // 2, nz_s + 1)],
    )
    resample_sew(
        bm,
        [g_fr[iz][0][0] for iz in range(z_split_idx, nz_f + 1)],
        [g_slv_fr[iz][0][0] for iz in range(nz_s // 2, nz_s + 1)],
    )
    resample_sew(
        bm,
        [g_back[iz][0][0] for iz in range(z_split_idx, nz_b + 1)],
        [g_slv_br[iz][0][0] for iz in range(nz_s // 2, nz_s + 1)],
    )

    bm.verts.index_update()
    pin_indices = list(
        set(
            [v[0].index for v in g_back[nz_b]]
            + [v[0].index for v in g_fl[nz_f]]
            + [v[0].index for v in g_fr[nz_f]]
            + [
                g[nz_s][ix][0].index
                for g in (g_slv_fl, g_slv_bl, g_slv_fr, g_slv_br)
                for ix in range(nx_s + 1)
            ]
        )
    )
    sleeve_idx = [
        v[0].index
        for g in (g_slv_fl, g_slv_bl, g_slv_fr, g_slv_br)
        for row in g
        for v in row
    ]

    mesh = bpy.data.meshes.new("Haori_Slice_v5_Mesh")
    bm.to_mesh(mesh)
    bm.free()
    haori = bpy.data.objects.new("Haori_Slice_v5", mesh)
    bpy.context.scene.collection.objects.link(haori)
    vg_pin = haori.vertex_groups.new(name="Pin_Shoulders")
    vg_pin.add(pin_indices, 0.90, "REPLACE")
    # Helper membership (removed before export): sleeve panels bind by arm position,
    # bodice panels bind to the body's own skin weights.
    vg_sleeve = haori.vertex_groups.new(name="vg_sleeve")
    vg_sleeve.add(sleeve_idx, 1.0, "REPLACE")

    mat_white = make_mat("Mat_Haori_Surface", ARGS.surface, roughness=0.86)
    mat_navy = make_mat("Mat_Haori_Trim", ARGS.trim, roughness=0.88)
    mat_lining = make_mat("Mat_Haori_Lining", ARGS.lining, roughness=0.90)
    mat_skin = make_mat("Mat_Skin_Neutral", "#F2DDD0", roughness=0.60)
    mat_mag = make_mat("Mat_Magenta_QA", "#FF00FF", emission=True)
    mat_blk = make_mat("Mat_Black_QA", "#000000", emission=True)
    haori.data.materials.append(mat_white)
    haori.data.materials.append(mat_navy)
    haori.data.materials.append(mat_lining)
    body.data.materials.clear()
    body.data.materials.append(mat_skin)

    body.modifiers.new("BodyCollision", "COLLISION")
    body.collision.thickness_outer = 0.005
    body.collision.thickness_inner = 0.002

    cloth_mod = haori.modifiers.new("Cloth", "CLOTH")
    cs = cloth_mod.settings
    cs.use_sewing_springs = True
    cs.sewing_force_max = 12.0
    cs.shrink_min = 0.0
    cs.vertex_group_mass = "Pin_Shoulders"
    cs.pin_stiffness = 0.92
    cs.quality = 8
    cs.mass = 0.35
    cs.tension_stiffness = 30.0
    cs.compression_stiffness = 30.0
    cs.shear_stiffness = 12.0
    cs.bending_stiffness = 14.0
    cs.bending_damping = 1.2
    cc = cloth_mod.collision_settings
    cc.use_collision = True
    cc.collision_quality = 4
    cc.distance_min = 0.005
    cc.use_self_collision = False

    scn = bpy.context.scene
    scn.frame_start = 1
    scn.frame_end = 40
    for f in range(1, 41):
        scn.frame_set(f)

    bpy.ops.object.select_all(action="DESELECT")
    haori.select_set(True)
    bpy.context.view_layer.objects.active = haori
    bpy.ops.object.modifier_apply(modifier="Cloth")

    sm = haori.modifiers.new("Smooth", "SMOOTH")
    sm.factor = 0.5
    sm.iterations = 3
    bpy.ops.object.modifier_apply(modifier="Smooth")

    bm = bmesh.new()
    bm.from_mesh(haori.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.0025)
    for f in bm.faces:
        f.smooth = True
    bm.to_mesh(haori.data)
    bm.free()
    haori.data.update()

    sol = haori.modifiers.new("Solidify", "SOLIDIFY")
    sol.thickness = 0.0025
    sol.offset = 0.0
    sol.use_even_offset = True
    sol.use_rim = True
    sol.material_offset = 2
    bpy.ops.object.modifier_apply(modifier="Solidify")

    # Sleeves must still enclose the arm at rest (numeric assertion, as in v4)
    hv = np.array([list(haori.matrix_world @ v.co) for v in haori.data.vertices])
    sleeve_check = {}
    for x_abs in (0.18, 0.25, 0.32):
        for side, sgn in (("L", 1.0), ("R", -1.0)):
            am = (
                (body_verts[:, 0] * sgn >= x_abs - 0.02)
                & (body_verts[:, 0] * sgn <= x_abs + 0.02)
                & (body_verts[:, 2] >= 0.90)
            )
            sm_m = (hv[:, 0] * sgn >= x_abs - 0.025) & (hv[:, 0] * sgn <= x_abs + 0.025)
            ab, sl = body_verts[am], hv[sm_m]
            ok = bool(
                sl[:, 2].min() < ab[:, 2].min()
                and sl[:, 2].max() > ab[:, 2].max()
                and sl[:, 1].min() < ab[:, 1].min()
                and sl[:, 1].max() > ab[:, 1].max()
            )
            sleeve_check[f"{side}_{x_abs:.2f}"] = ok
            assert ok, f"Sleeve does NOT surround arm at {side}_{x_abs:.2f}"

    # ---- Weight binding: transfer the body's own skin weights to the garment ----
    kd = KDTree(len(body_co_world))
    for i, c in enumerate(body_co_world):
        kd.insert(c, i)
    kd.balance()
    body_groups = {g.index: g.name for g in body.vertex_groups}
    body_w = []
    for v in body.data.vertices:
        d = {}
        for g in v.groups:
            if g.weight > 0.0:
                d[body_groups[g.group]] = g.weight
        body_w.append(d)

    sleeve_gi = haori.vertex_groups["vg_sleeve"].index
    x_span = x_slv_out - x_slv_in

    def sleeve_weights(ax):
        """Arm-position weights for sleeve panels (|x| along the arm)."""
        t = max(0.0, min(1.0, (ax - x_slv_in) / x_span))
        if t < 0.28:
            u = 0.5 - 0.5 * math.cos(math.pi * (t / 0.28))
            return [
                ("Shoulder_" + side_tag, 0.45 * (1.0 - u)),
                ("UpperArm_" + side_tag, 0.55 + 0.45 * u),
            ]
        if t < 0.65:
            return [("UpperArm_" + side_tag, 1.0)]
        bl = 0.5 - 0.5 * math.cos(math.pi * ((t - 0.65) / 0.35))
        return [
            ("UpperArm_" + side_tag, 1.0 - 0.70 * bl),
            ("LowerArm_" + side_tag, 0.70 * bl),
        ]

    # Garment vertices within SKIN_RANGE of the body take the body's own skin weights
    # (armpit, shoulder, bodice). Vertices farther out (sleeve pouch and cuff) take
    # arm-position weights, because the nearest body surface there is the hip or
    # torso and would leave the cuff stuck to the hips when the arm moves.
    SKIN_RANGE = 0.05
    haori_vgs = {}
    arm_bound = set()
    for v in haori.data.vertices:
        p = haori.matrix_world @ v.co
        hits = kd.find_n(p, 8)
        in_sleeve = any(g.group == sleeve_gi and g.weight > 0.5 for g in v.groups)
        if in_sleeve and hits[0][2] > SKIN_RANGE:
            arm_bound.add(v.index)
            side_tag = "L" if v.co.x > 0 else "R"
            haori_vgs[v.index] = sleeve_weights(abs(v.co.x))
            continue
        acc = {}
        wsum = 0.0
        for co, idx, dist in hits:
            w = 1.0 / max(dist * dist, 1e-6)
            wsum += w
            for name, bw in body_w[idx].items():
                acc[name] = acc.get(name, 0.0) + w * bw
        if wsum <= 0.0 or not acc:
            continue
        items = sorted(((n, a / wsum) for n, a in acc.items()), key=lambda t: -t[1])[:4]
        tot = sum(a for _, a in items)
        haori_vgs[v.index] = [(n, a / tot) for n, a in items]

    all_names = sorted({n for lst in haori_vgs.values() for n, _ in lst})
    vgs = {n: haori.vertex_groups.new(name=n) for n in all_names}
    for vi, lst in haori_vgs.items():
        for n, w in lst:
            vgs[n].add([vi], w, "REPLACE")
    unbound = len(haori.data.vertices) - len(haori_vgs)

    # Max arm weight on the lower bodice (should stay near zero, as in v4)
    arm_names = {"UpperArm_L", "UpperArm_R", "LowerArm_L", "LowerArm_R"}
    max_arm_low_bodice = 0.0
    for v in haori.data.vertices:
        if (
            v.index not in arm_bound
            and v.co.z < z_chest - 0.04
            and abs(v.co.x) < bodice_half_w + 0.01
        ):
            for g in v.groups:
                n = haori.vertex_groups[g.group].name
                if n in arm_names:
                    max_arm_low_bodice = max(max_arm_low_bodice, g.weight)

    for helper in ("vg_sleeve", "Pin_Shoulders"):
        haori.vertex_groups.remove(haori.vertex_groups[helper])
    arm_mod = haori.modifiers.new("Armature", "ARMATURE")
    arm_mod.object = arm
    haori.parent = arm

    # Ramune-cyan kumihimo tie: one accent piece across the front, rigid to the chest.
    kumi_mat = make_mat("Mat_Kumihimo_Ramune", ARGS.kumihimo, roughness=0.55)
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=16, radius=0.007, depth=0.26, location=(0.0, -0.165, 0.90)
    )
    kumi = bpy.context.active_object
    kumi.name = "Kumihimo_Tie"
    kumi.rotation_euler = (0.0, math.radians(90), 0.0)
    kumi.data.materials.append(kumi_mat)
    kvg = kumi.vertex_groups.new(name="Chest")
    kvg.add(list(range(len(kumi.data.vertices))), 1.0, "REPLACE")
    kmod = kumi.modifiers.new("Armature", "ARMATURE")
    kmod.object = arm
    kumi.parent = arm

    blend_path = os.path.join(OUT_DIR, f"haori_shiroino_{TAG}.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend_path)
    fbx_out = os.path.join(OUT_DIR, f"haori_shiroino_{TAG}.fbx")
    bpy.ops.object.select_all(action="DESELECT")
    haori.select_set(True)
    kumi.select_set(True)
    arm.select_set(True)
    bpy.ops.export_scene.fbx(filepath=fbx_out, use_selection=True, add_leaf_bones=False)

    metrics = {
        "schemaVersion": 5,
        "sleeve_surround_check": sleeve_check,
        "haori_verts": len(haori.data.vertices),
        "haori_faces": len(haori.data.polygons),
        "unbound_verts": unbound,
        "max_arm_weight_lower_bodice": round(max_arm_low_bodice, 5),
        "sim_frames": 40,
        "sim_wall_time_s": round(time.time() - t0, 2),
    }

    if ARGS.renders == "none":
        with open(
            os.path.join(OUT_DIR, f"metrics_{TAG}.json"), "w", encoding="utf-8"
        ) as f:
            json.dump(metrics, f, indent=2)
        return

    # ---------------- Poses, cameras, penetration and QA renders ----------------
    scn.render.engine = "BLENDER_EEVEE"
    scn.render.resolution_x = 1024
    scn.render.resolution_y = 1024
    scn.render.image_settings.file_format = "PNG"
    scn.view_settings.view_transform = "AgX"
    scn.view_settings.exposure = -0.35
    if scn.world is None:
        scn.world = bpy.data.worlds.new("W")
    scn.world.use_nodes = True
    bg = scn.world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.14, 0.16, 0.20, 1.0)
        bg.inputs["Strength"].default_value = 0.75

    ctr = Vector((0.0, -0.02, 0.85))
    for name, loc, rot, energy in [
        ("Key", (ctr.x - 1.5, ctr.y - 2.2, ctr.z + 1.2), (65, 0, -32), 240),
        ("Fill", (ctr.x + 2.0, ctr.y - 1.8, ctr.z + 0.5), (78, 0, 48), 160),
        ("BackFill", (ctr.x + 0.8, ctr.y + 2.4, ctr.z + 1.1), (-70, 0, 160), 220),
        ("Rim", (ctr.x - 1.2, ctr.y + 2.2, ctr.z + 1.4), (-60, 0, -155), 180),
    ]:
        ld = bpy.data.lights.new(name, "AREA")
        ld.energy = energy
        ld.size = 2.2
        lo = bpy.data.objects.new(name, ld)
        lo.location = loc
        lo.rotation_euler = Euler(
            (math.radians(rot[0]), math.radians(rot[1]), math.radians(rot[2]))
        )
        scn.collection.objects.link(lo)

    cd = bpy.data.cameras.new("Cam")
    cd.lens = 50.0
    cam = bpy.data.objects.new("Cam", cd)
    scn.collection.objects.link(cam)
    scn.camera = cam

    def ensure_cam(c, yaw_deg=0.0, dist=1.9, z_off=0.04):
        yaw = math.radians(yaw_deg)
        cam.location = c + Vector((math.sin(yaw) * dist, -math.cos(yaw) * dist, z_off))
        cam.rotation_euler = (c - cam.location).to_track_quat("-Z", "Y").to_euler()

    def set_pose(name):
        for pb in arm.pose.bones:
            pb.rotation_mode = "XYZ"
            pb.rotation_euler = (0.0, 0.0, 0.0)
        pb = arm.pose.bones
        angles = {
            "stand": ARGS.stand_deg,  # relaxed standing, arms hanging away from the hip
            "arms_up": 100.0,  # arms raised, near vertical
            "arms_up_mid": 60.0,  # arms lifted forward
            "tpose": 0.0,
        }
        a = math.radians(angles[name])
        if name != "tpose":
            pb["UpperArm_L"].rotation_euler = (a, 0.0, 0.0)
            pb["UpperArm_R"].rotation_euler = (a, 0.0, 0.0)
        bpy.context.view_layer.update()

    def penetration(pose_name):
        """Count garment verts sunk into the skinned body (depth > 6 mm)."""
        bpy.context.view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        bvh = BVHTree.FromObject(body, dg)
        h_eval = haori.evaluated_get(dg)
        hm = h_eval.to_mesh()
        n_in, worst, n = 0, 0.0, len(hm.vertices)
        for v in hm.vertices:
            p = haori.matrix_world @ v.co
            loc, nrm, _, dist = bvh.find_nearest(p)
            if loc is None:
                continue
            if nrm is not None and (p - loc).dot(nrm) < 0.0 and dist > 0.006:
                n_in += 1
                worst = max(worst, dist)
        h_eval.to_mesh_clear()
        return {
            "verts": n,
            "penetrating_over_6mm": n_in,
            "max_depth_m": round(worst, 4),
        }

    renders = [
        (f"{TAG}_stand_front.png", "stand", 0, 1.9, 0.04),
        (f"{TAG}_stand_back.png", "stand", 180, 1.9, 0.04),
        (f"{TAG}_stand_three_quarter.png", "stand", 35, 1.9, 0.04),
        (f"{TAG}_armsup_front.png", "arms_up", 0, 2.1, 0.16),
        (f"{TAG}_armsup_back.png", "arms_up", 180, 2.1, 0.16),
        (f"{TAG}_armsup_three_quarter.png", "arms_up", 35, 2.1, 0.16),
        (f"{TAG}_armsup_mid_front.png", "arms_up_mid", 0, 2.0, 0.12),
    ]
    pose_metrics = {}
    for fname, pname, yaw, dist, zoff in renders:
        set_pose(pname)
        ensure_cam(ctr + Vector((0, 0, zoff)), yaw_deg=yaw, dist=dist, z_off=0.02)
        scn.render.filepath = os.path.join(OUT_DIR, fname)
        bpy.ops.render.render(write_still=True)
        if pname not in pose_metrics:
            pose_metrics[pname] = penetration(pname)

    # Magenta QA: body magenta, garment black. Magenta pixels = body visible through garment.
    scn.view_settings.view_transform = "Raw"
    scn.view_settings.exposure = 0.0
    body.data.materials[0] = mat_mag
    for i in range(len(haori.data.materials)):
        haori.data.materials[i] = mat_blk
    if bg:
        bg.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)

    def magenta_ratio(png_path):
        img = bpy.data.images.load(png_path)
        arr = np.array(img.pixels[:], dtype=np.float32).reshape((-1, 4))
        bpy.data.images.remove(img)
        r, g, b = arr[:, 0], arr[:, 1], arr[:, 2]
        cnt = int(((r > 0.65) & (b > 0.65) & (g < 0.25)).sum())
        return {
            "magenta_pixels": cnt,
            "total_pixels": int(arr.shape[0]),
            "magenta_ratio_pct": round(100.0 * cnt / arr.shape[0], 4),
        }

    magenta = {}
    for pname, dist, zoff in (("stand", 1.9, 0.04), ("arms_up", 2.1, 0.16)):
        set_pose(pname)
        ensure_cam(ctr + Vector((0, 0, zoff)), yaw_deg=0, dist=dist, z_off=0.02)
        fn = f"{TAG}_{pname}_magenta_qa.png"
        scn.render.filepath = os.path.join(OUT_DIR, fn)
        bpy.ops.render.render(write_still=True)
        magenta[pname] = magenta_ratio(os.path.join(OUT_DIR, fn))

    metrics["penetration_by_pose"] = pose_metrics
    metrics["magenta_qa"] = magenta
    with open(os.path.join(OUT_DIR, f"metrics_{TAG}.json"), "w", encoding="utf-8") as f:
        json.dump(metrics, f, indent=2)
    print("METRICS", json.dumps(metrics))


main()
