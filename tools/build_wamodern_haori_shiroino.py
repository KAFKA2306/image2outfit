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
        "--sleeve-drop",
        type=float,
        default=0.03,
        help="sleeve pouch depth below arm (m); v10 slim sleeve: 0.03 (was 0.12)",
    )
    p.add_argument(
        "--sleeve-len",
        type=float,
        default=0.24,
        help="sleeve length from the armhole along the arm (|x|, m); v10 short sleeve ends at the upper arm (was 0.375)",
    )
    p.add_argument(
        "--sleeve-ease",
        type=float,
        default=0.016,
        help="sleeve ease beyond the arm, front/back (m); v10 slim sleeve: 0.016 (was 0.028)",
    )
    p.add_argument(
        "--body-offset",
        type=float,
        default=0.012,
        help="torso shell offset from the skin (m)",
    )
    p.add_argument(
        "--sleeve-offset",
        type=float,
        default=0.014,
        help="sleeve shell offset from the arm skin (m)",
    )
    p.add_argument(
        "--hem-flare",
        type=float,
        default=0.03,
        help="extra outward offset at the torso hem (m)",
    )
    p.add_argument(
        "--hem-z",
        type=float,
        default=0.47,
        help="torso and skirt hem height (m); just above the knee (knee 0.414 m, crotch 0.574 m)",
    )
    p.add_argument(
        "--sleeve-root",
        type=float,
        default=0.09,
        help="sleeve shell root |x| (m); inside the torso shell so the shoulder has no gap",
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
TAG = "v11"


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
    z_top = sh_top_z + 0.020
    z_hem = ARGS.hem_z
    z_slv_top = arm_b["z_top"] + 0.028
    z_slv_bot = arm_b["z_bot"] - ARGS.sleeve_drop
    x_slv_in = ARGS.sleeve_root
    x_slv_out = ARGS.sleeve_len
    y_slv_front = arm_b["y_front"] - ARGS.sleeve_ease
    y_slv_back = arm_b["y_back"] + ARGS.sleeve_ease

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
            "hem_z_m": ARGS.hem_z,
            "sleeve_drop_m": ARGS.sleeve_drop,
            "hem_flare_m": ARGS.hem_flare,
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

    # ---- v10 shell garment (no cloth simulation) ----
    # Each part is a shell ray-cast from the body surface, so it cannot sink into the body
    # and cannot stand off as a board. Torso rows follow the torso skin (front centre open).
    # Sleeve rows follow the arm skin; every sleeve vertex is bound to the arm bones, so the
    # sleeve rotates with the arm.
    SHELL_OFF = ARGS.body_offset
    scn = bpy.context.scene
    shell_bvh = BVHTree.FromPolygons(body_co_world, [tuple(p.vertices) for p in body.data.polygons])
    bm = bmesh.new()
    uvl = bm.loops.layers.uv.verify()

    def add_surface(rows, skip=None):
        R, N = len(rows), len(rows[0])
        vv = [[bm.verts.new(p) for p in row] for row in rows]
        for r in range(R - 1):
            for i in range(N):
                if skip is not None and skip(i):
                    continue
                j = (i + 1) % N
                f = bm.faces.new((vv[r][i], vv[r][j], vv[r + 1][j], vv[r + 1][i]))
                f.smooth = True
                u0, u1 = i / N, (i + 1) / N
                w0, w1 = r / (R - 1), (r + 1) / (R - 1)
                for loop, uv in zip(f.loops, ((u0, w0), (u1, w0), (u1, w1), (u0, w1))):
                    loop[uvl].uv = uv
        return vv

    def ray_out(o, d, off, fallback=0.2):
        loc, _, _, dist = shell_bvh.ray_cast(o, d)
        return o + d * ((dist if loc is not None else fallback) + off)

    def hull2d(pts):
        """Convex hull (monotone chain), counter-clockwise."""
        pts = sorted(set(pts))
        if len(pts) < 3:
            return pts

        def cr(o, a, b):
            return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

        lo, up = [], []
        for q in pts:
            while len(lo) >= 2 and cr(lo[-2], lo[-1], q) <= 0:
                lo.pop()
            lo.append(q)
        for q in reversed(pts):
            while len(up) >= 2 and cr(up[-2], up[-1], q) <= 0:
                up.pop()
            up.append(q)
        return lo[:-1] + up[:-1]

    def section_ring(z, band, xmax, off, angles):
        """Shell ring at height z: the convex hull of the body's cross-section (vertices with
        |z - z0| <= band and |x| <= xmax), ray-cast from its centroid at each angle, pushed out
        by off. Below the crotch the hull covers both legs as one closed section, so the shell
        never wraps the legs as two tubes and stays outside every body vertex of that slice."""
        m = (np.abs(body_verts[:, 2] - z) <= band) & (np.abs(body_verts[:, 0]) <= xmax)
        hull = hull2d([(float(x), float(y)) for x, y in body_verts[m][:, :2]])
        cx = sum(q[0] for q in hull) / len(hull)
        cy = sum(q[1] for q in hull) / len(hull)
        ring = []
        for a in angles:
            dx, dy = math.cos(a), math.sin(a)
            best = None
            for k in range(len(hull)):
                pa = hull[k]
                pb = hull[(k + 1) % len(hull)]
                ex, ey = pb[0] - pa[0], pb[1] - pa[1]
                px, py = pa[0] - cx, pa[1] - cy
                det = -dx * ey + ex * dy
                if abs(det) < 1e-12:
                    continue
                t = (px * (-ey) + ex * py) / det
                sp = (dx * py - dy * px) / det
                if t > 0.0 and -1e-9 <= sp <= 1.0 + 1e-9 and (best is None or t < best):
                    best = t
            ring.append(Vector((cx + dx * (best + off), cy + dy * (best + off), z)))
        return ring

    def shell_pt(z, a, extra):
        return section_ring(z, 0.012, 0.13 if z >= 0.90 else 0.25, SHELL_OFF + extra, [a])[0]

    # Torso and skirt shell: rows from the hem (v = 0) up to the shoulder top, from the hull.
    N_T = 48
    GAP = 0.025  # rad; centre-front seam (the tie closes the front, no see-through gap)
    ang_t = [2.0 * math.pi * i / N_T for i in range(N_T)]
    z_top_b = sh_top_z - 0.005
    zs_b = [z_hem + (z_top_b - z_hem) * k / 29.0 for k in range(30)]

    def torso_offset(z):
        k = max(0.0, min(1.0, (z_hips - z) / (z_hips - z_hem)))
        return SHELL_OFF + ARGS.hem_flare * k

    rows_b = []
    for z in zs_b:
        xmax = 0.25 if z < 0.90 else 0.13
        rows_b.append(section_ring(z, 0.012, xmax, torso_offset(z), ang_t))

    def in_front_gap(i):
        da = math.atan2(math.sin(ang_t[i] + math.pi / 2), math.cos(ang_t[i] + math.pi / 2))
        return abs(da) < GAP

    add_surface(rows_b, skip=in_front_gap)

    # Sleeve shells: one per side, from the cuff (x = sleeve_len, v = 0) to the armhole.
    N_S = 36
    SL_ROWS = 12
    arm_yc = 0.5 * (arm_b["y_front"] + arm_b["y_back"])
    arm_zc = 0.5 * (arm_b["z_top"] + arm_b["z_bot"])
    sleeve_vv = []
    for sgn in (1.0, -1.0):
        rows = []
        for r in range(SL_ROWS):
            x = x_slv_out - (x_slv_out - x_slv_in) * r / (SL_ROWS - 1)
            o = Vector((sgn * x, arm_yc, arm_zc))
            row = []
            for i in range(N_S):
                a = 2.0 * math.pi * i / N_S
                row.append(ray_out(o, Vector((0.0, math.cos(a), math.sin(a))), ARGS.sleeve_offset, 0.03))
            rows.append(row)
        sleeve_vv.append(add_surface(rows))

    bm.verts.index_update()
    sleeve_idx = [v.index for vv in sleeve_vv for row in vv for v in row]
    mesh = bpy.data.meshes.new("Haori_Shell_v10_Mesh")
    bm.to_mesh(mesh)
    bm.free()
    haori = bpy.data.objects.new("Haori_Shell_v10", mesh)
    bpy.context.scene.collection.objects.link(haori)
    # Helper membership (removed before export): sleeve shells bind to the arm bones.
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

    # Solidify: give the shell a 2.5 mm thickness (the garment is a single surface).
    bpy.ops.object.select_all(action="DESELECT")
    haori.select_set(True)
    bpy.context.view_layer.objects.active = haori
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
    for x_abs in (x_slv_in + 0.02, 0.5 * (x_slv_in + x_slv_out), x_slv_out - 0.02):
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
    haori_vgs = {}
    arm_bound = set()
    for v in haori.data.vertices:
        p = haori.matrix_world @ v.co
        hits = kd.find_n(p, 8)
        in_sleeve = any(g.group == sleeve_gi and g.weight > 0.5 for g in v.groups)
        if in_sleeve and v.co.z < bag_top:
            # Dangle bag (outside the body's skin range): weights go to the PhysBone chain
            # bones, blended over 4 cm. Bag verts near the body keep the body's skin weights.
            arm_bound.add(v.index)
            side_tag = "L" if v.co.x > 0 else "R"
            w2 = max(0.0, min(1.0, (z_bag_mid + 0.02 - v.co.z) / 0.04))
            # The arm-position shares (Shoulder cap, LowerArm) stay as they were; only the
            # UpperArm share is split between the two dangle bones.
            lst = []
            for n, w in sleeve_weights(abs(v.co.x)):
                if n == f"UpperArm_{side_tag}":
                    lst.append((f"Dangle_Sleeve_{side_tag}_01", w * (1.0 - w2)))
                    lst.append((f"Dangle_Sleeve_{side_tag}_02", w * w2))
                else:
                    lst.append((n, w))
            haori_vgs[v.index] = lst
            continue
        if in_sleeve:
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

    for helper in ("vg_sleeve",):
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
    # Angles from the front (-90 deg): the knot sits on the right front panel just outside the seam.
    A_K = -math.pi / 2 - 0.31
    A_L1 = -math.pi / 2 - 0.55
    A_L2 = -math.pi / 2 - 0.85
    K = shell_pt(0.920, A_K, 0.014)
    L1 = shell_pt(0.935, A_L1, 0.016)
    L2 = shell_pt(0.915, A_L2, 0.016)
    L3 = shell_pt(0.895, A_L1, 0.016)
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
        bot = shell_pt(0.80, A_K, 0.020) + Vector((dx * 0.6, 0.0, 0.0))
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
            env = radius(z) if mode in ("plain", "hull") else None
            for s in range(segs):
                a = 2.0 * math.pi * s / segs
                if mode == "ray":
                    p = ray_point(z, a, offset, 0.20)
                elif mode == "plain":
                    rx, ry, yc = env
                    p = Vector((rx * math.cos(a), yc + ry * math.sin(a), z))
                elif mode == "hull":
                    p = env[s]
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
    # Shorts: a plain band that follows the hips (hull of the body section, 8 mm off the skin),
    # z 0.60..0.68 (above the crotch at 0.574 m, so the legs are not bridged).
    ang48 = [2.0 * math.pi * i / 48 for i in range(48)]
    shorts_rows = [0.60 + 0.02 * i for i in range(5)]
    shorts = tube_on_body(
        "Shorts", shorts_rows, 48, lambda z: section_ring(z, 0.012, 0.25, 0.008, ang48), mat_shorts, 0.0, "hull"
    )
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
    with open(os.path.join(OUT_DIR, f"metrics_{TAG}.json"), "w", encoding="utf-8") as f:
        json.dump(metrics, f, indent=2)
    print("METRICS", json.dumps(metrics))


main()
