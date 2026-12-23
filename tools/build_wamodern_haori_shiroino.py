"""Build a panel-sewn haori on the Shiroino body (v9).

Pattern and sewing follow the v4 slice (bodice + wide sleeves, sewn with
Blender sewing springs, settled by Blender Cloth against the real body mesh).
The garment is bound to the avatar by transferring the body's own skin weights
to each garment vertex (nearest-surface, distance-weighted), not by hand-painted
weights, so the garment follows the same bones as the skin it sits on.

v9 reverts the v8 shoulder yoke (the direct front-to-back shoulder seam is back).
The lower half of each sleeve is a dangle bag: two bones per side (Dangle_Sleeve_{L,R}_0{1,2})
hang from UpperArm and take its weights, so a Unity PhysBone chain can swing the bag. The
shorts are a plain per-row ellipse with no wrap. The tie copies the body's skin weights.

Run:
  blender -b --factory-startup -P build_wamodern_haori_shiroino.py -- --out <dir>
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
from mathutils import Euler, Matrix, Vector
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
        default=0.18,
        help="hem depth below hip landmark (m); 0.18 puts the hem just above the knee",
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
    p.add_argument("--kumihimo", default="#3DBDE6")
    p.add_argument("--shorts", default="#3A4150")
    p.add_argument("--seigaiha", default="#8DB4DE", help="seigaiha arc colour on the hem and cuffs")
    p.add_argument(
        "--cap-shoulder",
        type=float,
        default=0.45,
        help="Shoulder bone share on the sleeve cap (0.45 = v6 binding; 0 = UpperArm only, rejected)",
    )
    p.add_argument(
        "--shoulder-drop",
        type=float,
        default=0.07,
        help="armhole seam length from the shoulder top (m); below it the underarm is open",
    )
    p.add_argument("--inner-color", default="#E9EDF2")
    p.add_argument("--renders", default="all", help="all | none")
    return p.parse_args(argv)


ARGS = parse_args()
OUT_DIR = ARGS.out
os.makedirs(OUT_DIR, exist_ok=True)
TAG = "v9"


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
    """Grid panel. UV = (panel u, panel v): v=0 is the hem / cuff edge, so the
    seigaiha band in the texture lands on the hem and on the sleeve cuffs."""
    uv_layer = bm.loops.layers.uv.verify()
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
            v10, u10, _ = grid[iz][ix + 1]
            v11, u11, w11 = grid[iz + 1][ix + 1]
            v01, _, w01 = grid[iz + 1][ix]
            f = bm.faces.new((v00, v10, v11, v01))
            f.smooth = True
            f.material_index = 1 if (trim_fn and trim_fn(u00, w00)) else 0
            for loop, uv in zip(f.loops, ((u00, w00), (u10, w00), (u11, w11), (u00, w01))):
                loop[uv_layer].uv = uv
    return grid


SEIGAIHA_PX = 512
SEIGAIHA_BAND = 0.40  # fraction of the panel height (from the hem / cuff edge) that carries the pattern


def make_seigaiha_image(name, base_hex, line_hex):
    """Procedural seigaiha (concentric wave arcs) in the bottom band of a square texture."""
    n = SEIGAIHA_PX
    cell = 64.0  # px per arc cell
    base = [int(base_hex.lstrip("#")[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    line = [int(line_hex.lstrip("#")[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    ys, xs = np.mgrid[0:n, 0:n].astype(np.float64)  # ys = row from bottom (0 = hem)
    img = np.zeros((n, n, 3))
    img[:] = base
    band_px = SEIGAIHA_BAND * n
    best = np.full((n, n), np.inf)
    row_h = cell / 2.0
    for r in range(0, int(band_px / row_h) + 3):
        cy = r * row_h
        off = (r % 2) * cell / 2.0
        for cx in np.arange(-cell, n + cell, cell):
            cxo = cx + off
            d = np.sqrt((xs - cxo) ** 2 + (ys - cy) ** 2)
            # Only the upper half of each cell (above its centre) carries arcs.
            m = (ys >= cy) & (d < best)
            best = np.where(m, d, best)
    t = np.clip(best / cell, 0.0, 1.0)  # 0 at a cell centre, 1 at the cell rim
    band = np.floor(t * 4.0)  # 4 concentric bands
    arcs = (band % 2 == 0) & (best < cell)
    rim = (band == 3) & (best < cell)
    img[arcs] = line
    img[rim] = base
    fade = np.clip((band_px - ys) / 24.0, 0.0, 1.0)  # fade the band out to the surface colour
    img = img * fade[..., None] + np.array(base) * (1.0 - fade[..., None])
    im = bpy.data.images.new(name, width=n, height=n, alpha=False)
    rgba = np.ones((n, n, 4), dtype=np.float32)
    rgba[..., :3] = img
    im.pixels.foreach_set(rgba.ravel())
    im.pack()
    return im


def sew_edges(bm, va, vb):
    count = 0
    for a, b in zip(va, vb):
        if a != b and not bm.edges.get((a, b)):
            bm.edges.new((a, b))
            count += 1
    return count


def resample_sew(bm, va, vb):
    n = min(len(va), len(vb))
    if n < 2:
        return 0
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

    # Dangle bag: the lower half of each sleeve. Two bones per side hang from UpperArm:
    # _01 from the bag top to mid-depth, _02 from mid-depth to the sleeve bottom. They carry
    # no pose of their own in Blender (they ride the UpperArm); the swing comes from the
    # PhysBone component in Unity.
    bag_top = 0.5 * (z_slv_top + z_slv_bot)
    z_bag_mid = 0.5 * (bag_top + z_slv_bot)

    def add_dangle_bones():
        bpy.context.view_layer.objects.active = arm
        bpy.ops.object.mode_set(mode="EDIT")
        ebs = arm.data.edit_bones
        inv = arm.matrix_world.inverted()
        xm = 0.5 * (x_slv_in + x_slv_out)
        ym = 0.5 * (y_slv_front + y_slv_back)
        for side, sgn in (("L", 1.0), ("R", -1.0)):
            prev = ebs[f"UpperArm_{side}"]
            for k, (za, zb) in enumerate(((bag_top, z_bag_mid), (z_bag_mid, z_slv_bot)), start=1):
                eb = ebs.new(f"Dangle_Sleeve_{side}_0{k}")
                eb.head = inv @ Vector((sgn * xm, ym, za))
                eb.tail = inv @ Vector((sgn * xm, ym, zb))
                eb.parent = prev
                eb.use_connect = False
                eb.use_deform = True
                prev = eb
        bpy.ops.object.mode_set(mode="OBJECT")

    add_dangle_bones()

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

    # Over-shoulder seams (front to back, each side), as in v7.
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
        # Underarm seam stops one column short of the armhole corner (u=0): sewing the
        # corner too makes a four-face edge at the armpit after remove_doubles.
        sew_edges(
            bm,
            [g_f[0][ix][0] for ix in range(1, nx_s + 1)],
            [g_b[0][ix][0] for ix in range(1, nx_s + 1)],
        )

    # Armhole seam only over the shoulder cap (top ARGS.shoulder_drop). The sleeve is
    # hung from the shoulder point and its underarm stays open (open-underarm style), so the
    # seam does not have to stretch when the arm is raised.
    def row_at(z, z0, z1, n):
        return max(0, min(n, int(math.ceil(n * (z - z0) / (z1 - z0)))))

    sh_b = row_at(z_top - ARGS.shoulder_drop, z_hem, z_top, nz_b)
    sh_f = row_at(z_top - ARGS.shoulder_drop, z_hem, z_top, nz_f)
    sh_s = row_at(z_slv_top - ARGS.shoulder_drop, z_slv_bot, z_slv_top, nz_s)
    resample_sew(
        bm,
        [g_fl[iz][nx_f][0] for iz in range(sh_f, nz_f + 1)],
        [g_slv_fl[iz][0][0] for iz in range(sh_s, nz_s + 1)],
    )
    resample_sew(
        bm,
        [g_back[iz][nx_b][0] for iz in range(sh_b, nz_b + 1)],
        [g_slv_bl[iz][0][0] for iz in range(sh_s, nz_s + 1)],
    )
    resample_sew(
        bm,
        [g_fr[iz][0][0] for iz in range(sh_f, nz_f + 1)],
        [g_slv_fr[iz][0][0] for iz in range(sh_s, nz_s + 1)],
    )
    resample_sew(
        bm,
        [g_back[iz][0][0] for iz in range(sh_b, nz_b + 1)],
        [g_slv_br[iz][0][0] for iz in range(sh_s, nz_s + 1)],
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
    seig_img = make_seigaiha_image("Haori_Seigaiha", ARGS.surface, ARGS.seigaiha)
    nt_w = mat_white.node_tree
    bsdf_w = next(n for n in nt_w.nodes if n.type == "BSDF_PRINCIPLED")
    tex_w = nt_w.nodes.new("ShaderNodeTexImage")
    tex_w.image = seig_img
    tex_w.interpolation = "Linear"
    nt_w.links.new(tex_w.outputs["Color"], bsdf_w.inputs["Base Color"])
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
        """Arm-position weights for sleeve panels (|x| along the arm).

        Arm-position weights: the sleeve cap blends from the Shoulder bone (cap_shoulder
        share) into the UpperArm; the rest of the sleeve follows the upper arm and forearm.
        """
        t = max(0.0, min(1.0, (ax - x_slv_in) / x_span))
        if t < 0.28 and ARGS.cap_shoulder > 0.0:
            u = 0.5 - 0.5 * math.cos(math.pi * (t / 0.28))
            s_w = ARGS.cap_shoulder * (1.0 - u)
            return [
                ("Shoulder_" + side_tag, s_w),
                ("UpperArm_" + side_tag, 1.0 - s_w),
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
    bag_idx = set()
    for v in haori.data.vertices:
        p = haori.matrix_world @ v.co
        hits = kd.find_n(p, 8)
        in_sleeve = any(g.group == sleeve_gi and g.weight > 0.5 for g in v.groups)
        if in_sleeve and v.co.z < bag_top and hits[0][2] > SKIN_RANGE:
            # Dangle bag (outside the body's skin range): weights go to the PhysBone chain
            # bones, blended over 4 cm. Bag verts near the body keep the body's skin weights.
            arm_bound.add(v.index)
            bag_idx.add(v.index)
            side_tag = "L" if v.co.x > 0 else "R"
            w2 = max(0.0, min(1.0, (z_bag_mid + 0.02 - v.co.z) / 0.04))
            haori_vgs[v.index] = [
                (f"Dangle_Sleeve_{side_tag}_01", 1.0 - w2),
                (f"Dangle_Sleeve_{side_tag}_02", w2),
            ]
            continue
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

    # Kumihimo tie (ramune cyan): a cord through the front closure with a knot and two
    # tassels. Each tie vertex copies the weights of the nearest garment vertex, so the
    # tie moves with the haori instead of being rigid to the chest.
    kumi_mat = make_mat("Mat_Kumihimo_Ramune", ARGS.kumihimo, roughness=0.55)
    kb = bmesh.new()

    def add_tube(p0, p1, r):
        d = p1 - p0
        res = bmesh.ops.create_cone(
            kb,
            cap_ends=True,
            cap_tris=False,
            segments=10,
            radius1=r,
            radius2=r,
            depth=d.length,
        )
        m = (
            Matrix.Translation((p0 + p1) * 0.5)
            @ Vector((0, 0, 1)).rotation_difference(d).to_matrix().to_4x4()
        )
        bmesh.ops.transform(kb, matrix=m, verts=res["verts"])

    def add_ball(c, r):
        res = bmesh.ops.create_uvsphere(kb, u_segments=12, v_segments=8, radius=r)
        bmesh.ops.transform(kb, matrix=Matrix.Translation(c), verts=res["verts"])

    # Knot sits on the right-front panel at the closure edge (x = -gap). A cord loop runs
    # out over the panel and back into the knot; two tassels hang from the knot.
    K = Vector((-0.040, -0.160, 0.920))
    L1 = Vector((-0.100, -0.160, 0.935))
    L2 = Vector((-0.128, -0.156, 0.915))
    L3 = Vector((-0.100, -0.160, 0.895))
    def catmull(points, per_seg):
        """Catmull-Rom through the control points (open curve, end points kept)."""
        P = [points[0]] + list(points) + [points[-1]]
        out = []
        for i in range(1, len(P) - 2):
            p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]
            for s in range(per_seg):
                t = s / per_seg
                t2, t3 = t * t, t * t * t
                out.append(
                    0.5
                    * (
                        2 * p1
                        + (-p0 + p2) * t
                        + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2
                        + (-p0 + 3 * p1 - 3 * p2 + p3) * t3
                    )
                )
        out.append(points[-1])
        return out

    def braid(path, r_strand, pitch):
        """Four-strand round braid: strands spiral around the path with 90 deg offsets.
        The cord has a real diameter of about 2 * (r_core + r_strand), like kumihimo."""
        n = len(path)
        acc = [0.0]
        for i in range(1, n):
            acc.append(acc[-1] + (path[i] - path[i - 1]).length)
        frames = []
        for i in range(n):
            a = path[max(i - 1, 0)]
            b = path[min(i + 1, n - 1)]
            T = (b - a).normalized()
            ref = Vector((0.0, 0.0, 1.0)) if abs(T.z) < 0.9 else Vector((1.0, 0.0, 0.0))
            N = T.cross(ref).normalized()
            B = T.cross(N).normalized()
            frames.append((N, B))
        r_core = r_strand
        for k in range(4):
            prev = None
            for i in range(n):
                th = 2.0 * math.pi * acc[i] / pitch + k * math.pi / 2.0
                N, B = frames[i]
                pt = path[i] + (N * math.cos(th) + B * math.sin(th)) * (r_core + r_strand)
                if prev is not None:
                    add_tube(prev, pt, r_strand)
                prev = pt

    # Loop path: out from the knot over the panel and back into the knot.
    loop_ctrl = [K, L1, L2, L3, K]
    loop_path = catmull(loop_ctrl, 14)
    braid(loop_path, 0.0034, 0.035)
    add_ball(K, 0.0105)
    tassel_ends = []
    for dx in (-0.008, 0.008):
        top = K + Vector((dx, 0.0, -0.012))
        bot = Vector((K.x + dx * 0.6, -0.165, 0.845))
        tassel_ends.append(bot)
        # wrapped head just below the knot
        add_ball(top, 0.0062)
        # bundle of six cords hanging from the head
        for j in range(6):
            ang = 2.0 * math.pi * j / 6.0
            off = Vector((0.0028 * math.cos(ang), 0.0028 * math.sin(ang), 0.0))
            add_tube(top + off, bot + off, 0.0012)
        # bead at the bottom of the bundle
        add_ball(bot + Vector((0.0, 0.0, 0.004)), 0.0070)
        # fringe skirt: threads hanging from the bead
        for j in range(12):
            ang = 2.0 * math.pi * j / 12.0
            p0 = bot + Vector((0.0055 * math.cos(ang), 0.0055 * math.sin(ang), -0.002))
            add_tube(p0, p0 + Vector((0.0, 0.0, -0.032)), 0.0008)
    kmesh = bpy.data.meshes.new("Kumihimo_Tie_Mesh")
    kb.to_mesh(kmesh)
    kb.free()
    kumi = bpy.data.objects.new("Kumihimo_Tie", kmesh)
    scn.collection.objects.link(kumi)
    kumi.data.materials.append(kumi_mat)
    # The tie is tied to the chest, so it copies the body's skin weights at its position
    # (not the nearest garment vertex, which can be a sleeve vertex that moves with the arm).
    for kv in kumi.data.vertices:
        _, bidx, _ = kd.find(kv.co)
        for g in body.data.vertices[bidx].groups:
            if g.weight <= 0.0:
                continue
            gname_b = body_groups[g.group]
            if gname_b not in kumi.vertex_groups:
                kumi.vertex_groups.new(name=gname_b)
            kumi.vertex_groups[gname_b].add([kv.index], g.weight, "REPLACE")
    kmod = kumi.modifiers.new("Armature", "ARMATURE")
    kmod.object = arm
    kumi.parent = arm

    # Plain inner top: the body's own skin (same weights) offset 6 mm, torso and upper arms only.
    mat_inner = make_mat("Mat_Inner_Plain", ARGS.inner_color, roughness=0.9)
    mat_shorts = make_mat("Mat_Shorts_Plain", ARGS.shorts, roughness=0.9)
    body_kd = kd  # body vertex KD (world space, index = body vertex index)

    body_bvh = BVHTree.FromPolygons(
        body_co_world, [tuple(p.vertices) for p in body.data.polygons]
    )

    def ray_point(z, a, offset, cap_x):
        """Point on the body surface along a horizontal ray from the body axis at height z.

        Each row is one smooth outline (the same angle set for every row), so the hem is a
        straight cut. Rays that reach the arm are capped at |x| = cap_x.
        """
        o = Vector((0.0, -0.02, z))
        d = Vector((math.cos(a), math.sin(a), 0.0))
        loc, _, _, dist = body_bvh.ray_cast(o, d)
        t = dist if loc is not None else 0.12
        if abs(d.x) > 1e-6:
            t = min(t, cap_x / abs(d.x))
        return o + d * (t + offset)

    def tube_on_body(name, rows_z, segs, radius, mat, offset, mode):
        """Open tube of straight rows around the body axis, fitted to the body surface.

        mode "shrink": ring points are projected to the nearest body surface.
        mode "ray":    ring points are ray-cast from the body axis (smooth outline per row).
        Either way the rows are horizontal, so a hem made of one row is a clean cut. Every
        vertex then copies the weights of its nearest body vertex (the body's own skin).
        """
        tb = bmesh.new()
        rings = []
        for z in rows_z:
            ring = []
            env = radius(z) if mode == "plain" else None
            for s in range(segs):
                a = 2.0 * math.pi * s / segs
                if mode == "ray":
                    p = ray_point(z, a, offset, 0.20)
                elif mode == "plain":
                    rx, ry, yc = env
                    p = Vector((rx * math.cos(a), yc + ry * math.sin(a), z))
                else:
                    p = Vector((radius * math.cos(a), -0.02 + radius * math.sin(a), z))
                ring.append(tb.verts.new(p))
            rings.append(ring)
        for r0, r1 in zip(rings[:-1], rings[1:]):
            for s in range(segs):
                s2 = (s + 1) % segs
                tb.faces.new((r0[s], r0[s2], r1[s2], r1[s]))
        me = bpy.data.meshes.new(name + "_Mesh")
        tb.to_mesh(me)
        tb.free()
        ob = bpy.data.objects.new(name, me)
        scn.collection.objects.link(ob)
        ob.data.materials.append(mat)
        bpy.ops.object.select_all(action="DESELECT")
        bpy.context.view_layer.objects.active = ob
        ob.select_set(True)
        if mode == "shrink":
            sw = ob.modifiers.new("Wrap", "SHRINKWRAP")
            sw.target = body
            sw.wrap_method = "NEAREST_SURFACEPOINT"
            sw.offset = offset
            bpy.ops.object.modifier_apply(modifier="Wrap")
        for g in body.vertex_groups:
            ob.vertex_groups.new(name=g.name)
        for v in ob.data.vertices:
            _, bi, _ = body_kd.find(v.co)
            for g in body.data.vertices[bi].groups:
                if g.weight > 0.0:
                    ob.vertex_groups[body_groups[g.group]].add([v.index], g.weight, "REPLACE")
        am = ob.modifiers.new("Armature", "ARMATURE")
        am.object = arm
        ob.parent = arm
        return ob

    # Inner top: torso rows from the waist to the neck base; straight hem at z = 0.80.
    inner_rows = [0.80 + 0.02 * i for i in range(14)]  # 0.80 .. 1.06
    inner = tube_on_body("Inner_Top", inner_rows, 40, 0.095, mat_inner, 0.006, "shrink")
    # Shorts: plain solid band (z 0.64..0.70). Each row is a plain ellipse that encloses the
    # body's cross-section at that height (5% margin + 8 mm), with no wrap or ray cast.
    def hip_envelope(z):
        pts = body_verts[np.abs(body_verts[:, 2] - z) <= 0.01]
        yc = 0.5 * float(pts[:, 1].min() + pts[:, 1].max())
        rx = 1.05 * float(np.abs(pts[:, 0]).max()) + 0.008
        ry = 1.05 * 0.5 * float(pts[:, 1].max() - pts[:, 1].min()) + 0.008
        return rx, ry, yc

    shorts_rows = [0.64 + 0.02 * i for i in range(4)]  # 0.64 .. 0.70
    shorts = tube_on_body("Shorts", shorts_rows, 48, hip_envelope, mat_shorts, 0.0, "plain")
    # Seam partners: sleeve vertices that sit on the shoulder seam at rest
    bodice_idx = [v.index for v in haori.data.vertices if v.index not in arm_bound]
    bk = KDTree(len(bodice_idx))
    for i in bodice_idx:
        bk.insert(haori.data.vertices[i].co, i)
    bk.balance()
    seam_sleeve = []
    for vi in arm_bound:
        _, _, d = bk.find(haori.data.vertices[vi].co)
        if d < 0.012:
            seam_sleeve.append(vi)
    print("DBG seam_sleeve_verts", len(seam_sleeve))

    blend_path = os.path.join(OUT_DIR, f"haori_shiroino_{TAG}.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend_path)
    fbx_out = os.path.join(OUT_DIR, f"haori_shiroino_{TAG}.fbx")
    bpy.ops.object.select_all(action="DESELECT")
    haori.select_set(True)
    kumi.select_set(True)
    inner.select_set(True)
    shorts.select_set(True)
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
        # Shoulder seam gap: distance from each sleeve seam vertex to the nearest bodice vertex
        posed_bodice = KDTree(len(bodice_idx))
        for i in bodice_idx:
            posed_bodice.insert(hm.vertices[i].co, i)
        posed_bodice.balance()
        gaps = [posed_bodice.find(hm.vertices[vi].co)[2] for vi in seam_sleeve]
        h_eval.to_mesh_clear()
        # Inner top must stay outside the body
        ie = inner.evaluated_get(dg)
        im = ie.to_mesh()
        n_inner_in = 0
        for v in im.vertices:
            p = inner.matrix_world @ v.co
            loc, nrm, _, dist = bvh.find_nearest(p)
            if (
                loc is not None
                and nrm is not None
                and (p - loc).dot(nrm) < 0.0
                and dist > 0.002
            ):
                n_inner_in += 1
        ie.to_mesh_clear()
        # Shorts must stay outside the body too
        se = shorts.evaluated_get(dg)
        sm_ = se.to_mesh()
        n_shorts_in = 0
        for v in sm_.vertices:
            p = shorts.matrix_world @ v.co
            loc, nrm, _, dist = bvh.find_nearest(p)
            if (
                loc is not None
                and nrm is not None
                and (p - loc).dot(nrm) < 0.0
                and dist > 0.002
            ):
                n_shorts_in += 1
        se.to_mesh_clear()
        return {
            "shorts_inside_body_over_2mm": n_shorts_in,
            "verts": n,
            "penetrating_over_6mm": n_in,
            "max_depth_m": round(worst, 4),
            "seam_gap_max_m": round(max(gaps), 4) if gaps else None,
            "seam_gap_mean_m": round(sum(gaps) / len(gaps), 4) if gaps else None,
            "inner_inside_body_over_2mm": n_inner_in,
        }

    renders = [
        (f"{TAG}_stand_front.png", "stand", 0, 1.9, 0.04),
        (f"{TAG}_stand_back.png", "stand", 180, 1.9, 0.04),
        (f"{TAG}_stand_three_quarter.png", "stand", 35, 1.9, 0.04),
        (f"{TAG}_stand_left.png", "stand", 90, 1.9, 0.04),
        (f"{TAG}_stand_right.png", "stand", -90, 1.9, 0.04),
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

    # ---- Gravity drape, arms up (APPROXIMATION, not a PhysBone result) ----
    # Blender's static pose does not swing. Here a posed copy of the finished garment is
    # pinned everywhere except the dangle bag and settles under the scene gravity against
    # the posed body (Blender cloth). Unity PhysBone behaviour still needs its own check.
    DRAPE_FRAMES = 60
    scn.frame_end = DRAPE_FRAMES
    set_pose("arms_up")
    bpy.context.view_layer.update()
    dg_d = bpy.context.evaluated_depsgraph_get()
    drape_mesh = bpy.data.meshes.new_from_object(haori.evaluated_get(dg_d), depsgraph=dg_d)
    drape = bpy.data.objects.new("Drape_ArmsUp", drape_mesh)
    scn.collection.objects.link(drape)
    drape.matrix_world = haori.matrix_world.copy()
    drape.data.materials.append(mat_white)
    drape.data.materials.append(mat_navy)
    drape.data.materials.append(mat_lining)
    vg_pin_d = drape.vertex_groups.new(name="Pin")
    vg_pin_d.add(
        [i for i in range(len(drape.data.vertices)) if i not in bag_idx], 0.90, "REPLACE"
    )

    def bag_mean_z(ob):
        zs = [(ob.matrix_world @ ob.data.vertices[i].co).z for i in bag_idx]
        return sum(zs) / len(zs)

    bag_z_before = bag_mean_z(drape)
    dm = drape.modifiers.new("Cloth", "CLOTH")
    ds = dm.settings
    for attr in (
        "quality", "mass", "tension_stiffness", "compression_stiffness", "shear_stiffness",
        "bending_stiffness", "bending_damping", "pin_stiffness", "shrink_min",
        "use_sewing_springs", "sewing_force_max",
    ):
        setattr(ds, attr, getattr(cs, attr))
    ds.vertex_group_mass = "Pin"
    dcs = dm.collision_settings
    dcs.use_collision = True
    dcs.collision_quality = cc.collision_quality
    dcs.distance_min = cc.distance_min
    dcs.use_self_collision = False
    haori.hide_render = True

    def bag_eval_z():
        ev = drape.evaluated_get(bpy.context.evaluated_depsgraph_get())
        m = ev.to_mesh()
        zs = [(drape.matrix_world @ m.vertices[i].co).z for i in bag_idx]
        ev.to_mesh_clear()
        return sum(zs) / len(zs)

    scn.frame_set(1)
    for f in range(2, DRAPE_FRAMES + 1):
        scn.frame_set(f)
        if f % 10 == 0:
            print("DRAPE_BAG_Z", f, round(bag_eval_z(), 4))
    bpy.ops.object.select_all(action="DESELECT")
    drape.select_set(True)
    bpy.context.view_layer.objects.active = drape
    bpy.ops.object.modifier_apply(modifier="Cloth")

    dg_e = bpy.context.evaluated_depsgraph_get()
    bvh_d = BVHTree.FromObject(body, dg_e)
    d_in, d_worst = 0, 0.0
    for v in drape.data.vertices:
        p = drape.matrix_world @ v.co
        loc, nrm, _, dist = bvh_d.find_nearest(p)
        if loc is not None and nrm is not None and (p - loc).dot(nrm) < 0.0 and dist > 0.006:
            d_in += 1
            d_worst = max(d_worst, dist)
    drape_metrics = {
        "approximation": "Blender cloth, gravity, arms-up posed copy; not a PhysBone result",
        "frames": DRAPE_FRAMES,
        "gravity_m_s2": round(float(scn.gravity.z), 3),
        "bag_top_z_m": round(bag_top, 4),
        "bag_mean_z_before_m": round(bag_z_before, 4),
        "bag_mean_z_after_m": round(bag_mean_z(drape), 4),
        "penetrating_over_6mm": d_in,
        "max_depth_m": round(d_worst, 4),
        "dangle_bones": [f"Dangle_Sleeve_{s}_0{k}" for s in ("L", "R") for k in (1, 2)],
    }
    for fname, yaw in (
        (f"{TAG}_armsup_drape_front.png", 0),
        (f"{TAG}_armsup_drape_three_quarter.png", 35),
        (f"{TAG}_armsup_drape_back.png", 180),
    ):
        ensure_cam(ctr + Vector((0, 0, 0.16)), yaw_deg=yaw, dist=2.1, z_off=0.02)
        scn.render.filepath = os.path.join(OUT_DIR, fname)
        bpy.ops.render.render(write_still=True)
    haori.hide_render = False

    # Magenta QA: body magenta, garment black. Magenta pixels = body visible through garment.
    scn.view_settings.view_transform = "Raw"
    scn.view_settings.exposure = 0.0
    body.data.materials[0] = mat_mag
    for i in range(len(haori.data.materials)):
        haori.data.materials[i] = mat_blk
    inner.data.materials[0] = mat_blk
    shorts.data.materials[0] = mat_blk
    kumi.data.materials[0] = mat_blk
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
    metrics["drape_arms_up"] = drape_metrics
    with open(os.path.join(OUT_DIR, f"metrics_{TAG}.json"), "w", encoding="utf-8") as f:
        json.dump(metrics, f, indent=2)
    print("METRICS", json.dumps(metrics))


main()
