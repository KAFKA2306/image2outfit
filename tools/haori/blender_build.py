"""Assemble the fitted haori on the avatar: bones, weights, cord and tassels, inner wear, FBX, renders."""

import argparse
import json
import math
import os
import sys

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

ap = argparse.ArgumentParser()
ap.add_argument("--fbx", required=True)
ap.add_argument("--fit", required=True)
ap.add_argument("--pattern", required=True)
ap.add_argument("--texture", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--tag", default="v12")
ap.add_argument("--views", default="all")
ap.add_argument("--fbx-out", required=True)
ap.add_argument("--blend-out", required=True)
ap.add_argument("--texture-out", required=True)
ap.add_argument("--previews", required=True)
A = ap.parse_args(sys.argv[sys.argv.index("--") + 1 :])
F = np.load(A.fit)
P = json.load(open(A.pattern, encoding="utf-8"))
SWATCH = {"eri": 0, "lining": 1, "himo": 2, "white": 3}
X0, Z0, SPAN = -0.32, 0.44, 0.64  # must match texture.py

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=A.fbx)
sc = bpy.context.scene
body, arm = bpy.data.objects["SiroinoSotai_PC"], bpy.data.objects["Armature"]
bco = [body.matrix_world @ v.co for v in body.data.vertices]
bvh = BVHTree.FromPolygons(bco, [tuple(p.vertices) for p in body.data.polygons])
gname = {g.index: g.name for g in body.vertex_groups}
bw = [{gname[g.group]: g.weight for g in v.groups if g.weight > 0} for v in body.data.vertices]


def swatch(name, u=0.5, v=0.5):
    return ((SWATCH[name] + 0.1 + 0.8 * u) / 4, 0.05 + 0.4 * v)


def nearest_weights(p):
    loc, _, fi, _ = bvh.find_nearest(Vector(p))
    acc, tot = {}, 0.0
    for i in body.data.polygons[fi].vertices:
        w = 1.0 / ((bco[i] - loc).length + 1e-4)
        tot += w
        for n, x in bw[i].items():
            acc[n] = acc.get(n, 0) + w * x
    return {n: x / tot for n, x in acc.items()}


# ---------------------------------------------------------------- bones
rest, W, fr = F["rest"], F["weights"], F["fracs"]
quads, uv, panel = F["quads"], F["uv"], F["panel"]
n = len(rest)
stand = F["shapes"][list(F["angles"]).index(-55.0)]
zh, z_top_skirt = P["zHem"], 0.74
levels = np.linspace(z_top_skirt, zh + 0.03, 4)

# s in [-1, 1]: 0 = centre back, +-1 = front edges, measured along the flat pattern.
vuv = np.zeros((n, 2))
is_front = np.zeros(n, bool)
in_eri = np.zeros(n, bool)
for q, u, pn in zip(quads, uv, panel):
    for i, c in zip(q, u):
        if pn == 4:
            in_eri[i] = True
        else:
            vuv[i] = c
            is_front[i] |= pn in (1, 3)
for q, pn in zip(quads, panel):
    if pn in (0, 2):
        is_front[q] = False
eg = F["eri_grid"]
for row in eg:
    vuv[row[1:]] = vuv[row[0]]
    is_front[row[1:]] = is_front[row[0]] or stand[row[0], 1] < 0
s_par = np.zeros(n)
for i in range(n):
    ax, z = abs(vuv[i, 0]), vuv[i, 1]
    t = np.clip((z - zh) / (P["zUnderarm"] - zh), 0, 1)
    hb = P["hemHalfBack"] * (1 - t) + P["sideHalf"] * t
    hf = P["hemHalfFront"] * (1 - t) + P["sideHalf"] * t
    tot = hb + hf - P["neckHalf"]
    s = ax if not is_front[i] else hb + max(0.0, hf - ax)
    s_par[i] = np.sign(rest[i, 0]) * min(s / tot, 1.0)
# Closer together than a thigh is wide: legs slip between chains that are further apart.
nodes = np.linspace(-0.9, 0.9, 11)
names = [f"R{k}" for k in range(5, 0, -1)] + ["C"] + [f"L{k}" for k in range(1, 6)]

bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode="EDIT")
eb, inv = arm.data.edit_bones, arm.matrix_world.inverted()


def add_bone(name, head, tail, parent):
    b = eb.new(name)
    b.head, b.tail, b.parent = inv @ Vector(head), inv @ Vector(tail), eb[parent]
    return b


for sd in "LR":
    up = eb[f"UpperArm_{sd}"]
    b = eb.new(f"Haori_HalfArm_{sd}")
    b.head, b.tail, b.roll, b.parent = up.head, up.head + (up.tail - up.head) * 0.6, up.roll, up.parent
# One parent per group, so Unity needs one PhysBone component for all skirt chains and one for the tassels.
hip = arm.matrix_world @ eb["Hips"].head
add_bone("Haori_Skirt", (hip.x, hip.y, z_top_skirt + 0.06), (hip.x, hip.y, z_top_skirt + 0.01), "Hips")
for nm, s in zip(names, nodes):
    pts = []
    for z in levels:
        m = (np.abs(s_par - s) < 0.09) & (np.abs(rest[:, 2] - z) < 0.02) & ~in_eri
        c = rest[m].mean(0)
        pts.append((c[0], c[1], z))
    prev = "Haori_Skirt"
    for k in range(3):
        add_bone(f"Haori_Skirt_{nm}_{k + 1}", pts[k], pts[k + 1], prev)
        prev = f"Haori_Skirt_{nm}_{k + 1}"

# Cord geometry is laid out in the standing drape, between the two collar points.
hl, hr = stand[F["himo"][0]], stand[F["himo"][1]]
knot = Vector((0.0, min(hl[1], hr[1]) - 0.004, 0.5 * (hl[2] + hr[2]) - 0.016))
loc, _, _, _ = bvh.ray_cast(Vector((0, -1, knot.z)), Vector((0, 1, 0)))
if loc is not None:
    knot.y = min(knot.y, loc.y - 0.012)
T_LEN = 0.085
add_bone("Himo_Root", knot + Vector((0, 0, 0.05)), knot + Vector((0, 0, 0.002)), "Chest")
for sd, sx in (("L", 1), ("R", -1)):
    top = knot + Vector((sx * 0.009, -0.002, -0.004))
    prev = "Himo_Root"
    for k in range(3):
        a, b = top + Vector((0, 0, -T_LEN * 1.45 * k / 3)), top + Vector((0, 0, -T_LEN * 1.45 * (k + 1) / 3))
        add_bone(f"Himo_{sd}_{k + 1}", a, b, prev)
        prev = f"Himo_{sd}_{k + 1}"
bpy.ops.object.mode_set(mode="OBJECT")

# ---------------------------------------------------------------- weights
edges = np.unique(np.sort(np.concatenate([quads[:, [i, (i + 1) % 4]] for i in range(4)]), 1), axis=0)
deg = np.bincount(edges.ravel(), minlength=n)
torso = ["Hips", "Spine", "Chest", "Shoulder_L", "Shoulder_R"]
B = np.zeros((n, len(torso)))
for i in range(n):
    q = rest[i].copy()
    q[0] = np.clip(q[0], -0.10, 0.10)
    for nm, w in nearest_weights(q).items():
        side = "L" if q[0] > 0 else "R"
        if nm in torso:
            B[i, torso.index(nm)] += w
        elif nm.startswith(("UpperArm", "LowerArm")):
            B[i, torso.index(f"Shoulder_{side}")] += w
        elif nm.startswith(("UpperLeg", "LowerLeg")):
            B[i, 0] += w
        else:
            B[i, 2] += w


def smooth(M, it):
    for _ in range(it):
        S = np.zeros_like(M)
        np.add.at(S, edges[:, 0], M[edges[:, 1]])
        np.add.at(S, edges[:, 1], M[edges[:, 0]])
        M = 0.5 * M + 0.5 * S / deg[:, None]
    return M


B = smooth(B, 25)
B /= B.sum(1, keepdims=True)
weights = [dict() for _ in range(n)]


def put(i, nm, w):
    if w > 1e-4:
        weights[i][nm] = weights[i].get(nm, 0) + float(w)



def ramp(t):
    return np.clip(t, 0, 1) ** 2 * (3 - 2 * np.clip(t, 0, 1))


sleeve_influence = F["sleeve_influence"]

for i in range(n):
    sd = "L" if F["side"][i] > 0 else "R"
    base, half, full = W[i]
    z = rest[i, 2]
    sk = ramp((z_top_skirt - z) / 0.08) * base
    for nm, w in zip(torso, B[i]):
        put(i, nm, w * (base - sk))
    if sk > 0:
        f = np.interp(s_par[i], nodes, np.arange(len(nodes)))
        j = min(int(f), len(nodes) - 2)
        lv = np.array([1 - ramp((levels[1] + 0.03 - z) / 0.06), 0, ramp((levels[2] + 0.03 - z) / 0.06)])
        lv[1] = 1 - lv[0] - lv[2]
        for c, wc in ((j, 1 - (f - j)), (j + 1, f - j)):
            for k in range(3):
                put(i, f"Haori_Skirt_{names[c]}_{k + 1}", sk * wc * lv[k])
    put(i, f"Haori_HalfArm_{sd}", half)
    el = 0.35 * ramp((abs(rest[i, 0]) - (P["sleeveOut"] - 0.045)) / 0.05) * full
    # Keep the back of the cuff on the upper arm when the elbow bends.
    if sleeve_influence[i] > 1e-5:
        el *= 1 - 0.8 * sleeve_influence[i] * ramp((rest[i, 1] - 0.002) / 0.035)
    put(i, f"LowerArm_{sd}", el)
    put(i, f"UpperArm_{sd}", full - el)


def bind(ob, wl):
    for i, d in enumerate(wl):
        top = sorted(d.items(), key=lambda t: -t[1])[:4]
        t = sum(w for _, w in top)
        for nm, w in top:
            (ob.vertex_groups.get(nm) or ob.vertex_groups.new(name=nm)).add([i], w / t, "REPLACE")
    ob.parent = arm
    ob.modifiers.new("Armature", "ARMATURE").object = arm


# ---------------------------------------------------------------- materials
def material(name, rgb=None, image=None, rough=0.85):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = next(x for x in m.node_tree.nodes if x.type == "BSDF_PRINCIPLED")
    b.inputs["Roughness"].default_value = rough
    b.inputs["Specular IOR Level"].default_value = 0.25
    if image:
        t = m.node_tree.nodes.new("ShaderNodeTexImage")
        t.image = image
        m.node_tree.links.new(t.outputs["Color"], b.inputs["Base Color"])
    else:
        b.inputs["Base Color"].default_value = (*rgb, 1)
    return m


img = bpy.data.images.load(A.texture)
m_haori = material("Haori", image=img)
body.data.materials.clear()
body.data.materials.append(material("Skin", (0.80, 0.62, 0.54), rough=0.6))

# ---------------------------------------------------------------- haori mesh
me = bpy.data.meshes.new("Haori")
co = rest.copy()
me.from_pydata(co.tolist(), [], quads.tolist())
me.update()
nrm = np.array([v.normal for v in me.vertices])
free = np.unique(eg[:, 1:])
co[free] += nrm[free] * 0.0012  # doubled collar band sits proud of the panel
me.vertices.foreach_set("co", co.ravel())
ul = me.uv_layers.new(name="UVMap")
for f, u, pn in zip(me.polygons, uv, panel):
    f.use_smooth = True
    for li, vi, c in zip(f.loop_indices, f.vertices, u):
        if pn == 4:
            ul.data[li].uv = swatch("eri", c[0] / P["eriWidth"], c[1] % 0.2 / 0.2 * 0.5)
        else:
            a, b = (c[0] - X0) / SPAN, (c[1] - Z0) / SPAN
            ul.data[li].uv = ((a if pn in (1, 3) else 1 + a) / 2, 0.5 + b / 2)
haori = bpy.data.objects.new("Haori", me)
sc.collection.objects.link(haori)
me.materials.append(m_haori)
me.materials.append(material("LiningTmp", (1, 1, 1)))
bind(haori, weights)
bpy.ops.object.select_all(action="DESELECT")
haori.select_set(True)
bpy.context.view_layer.objects.active = haori
sol = haori.modifiers.new("Sol", "SOLIDIFY")
sol.thickness, sol.offset, sol.use_rim, sol.material_offset = 0.0018, -1.0, True, 1
bpy.ops.object.modifier_move_to_index(modifier="Sol", index=0)
bpy.ops.object.modifier_apply(modifier="Sol")
ul = me.uv_layers.active.data
nq = len(quads)
for f in me.polygons:
    if f.material_index == 1:
        eri = f.index - nq < nq and panel[f.index - nq] == 4
        for li in f.loop_indices:
            ul[li].uv = swatch("eri" if eri else "lining")
        f.material_index = 0
me.materials.pop(index=1)

# ---------------------------------------------------------------- cord and tassels (standing layout)
kb = bmesh.new()
kuv = kb.loops.layers.uv.verify()
kw = []


def tube(path, radii, seg, wfun, flute=0.0):
    path = [Vector(p) for p in path]
    prev = None
    for i, p in enumerate(path):
        t = (path[min(i + 1, len(path) - 1)] - path[max(i - 1, 0)]).normalized()
        ref = Vector((0, 1, 0)) if abs(t.y) < 0.9 else Vector((1, 0, 0))
        a = t.cross(ref).normalized()
        b = t.cross(a)
        ring = []
        for k in range(seg):
            th = 2 * math.pi * k / seg
            r = radii[i] * (1 + (flute if k % 2 else -flute))
            ring.append(kb.verts.new(p + (a * math.cos(th) + b * math.sin(th)) * r))
            kw.append(wfun(p))
        if prev:
            for k in range(seg):
                kb.faces.new((prev[k], prev[(k + 1) % seg], ring[(k + 1) % seg], ring[k]))
        else:
            kb.faces.new(ring[::-1])
        prev = ring
    kb.faces.new(prev)


def twisted(path, r, wfun, pitch=0.013):
    """Two-ply cord: reads as kumihimo at viewing distance for few polygons."""
    path = [Vector(p) for p in path]
    acc = 0.0
    a_, b_ = [], []
    for i, p in enumerate(path):
        t = (path[min(i + 1, len(path) - 1)] - path[max(i - 1, 0)]).normalized()
        if i:
            acc += (p - path[i - 1]).length
        ref = Vector((0, 1, 0))
        u = t.cross(ref).normalized()
        v = t.cross(u)
        th = 2 * math.pi * acc / pitch
        o = (u * math.cos(th) + v * math.sin(th)) * r * 0.55
        a_.append(p + o)
        b_.append(p - o)
    for q in (a_, b_):
        tube(q, [r * 0.62] * len(q), 6, wfun)



def chest(p):
    return {"Chest": 1.0}


def cloth_w(vi):
    return {k: v for k, v in weights[vi].items()}


def bez(a, b, c, m):
    return [a * (1 - t) ** 2 + b * 2 * t * (1 - t) + c * t * t for t in np.linspace(0, 1, m)]


R_CORD = 0.0030
for vi, e, sx in ((F["himo"][0], hl, 1), (F["himo"][1], hr, -1)):
    a = Vector(e) + Vector((sx * 0.004, -0.004, 0))
    wa = cloth_w(vi)
    span = (a - knot).length

    def wf(p, a=a, wa=wa, span=span):
        t = min(1.0, (Vector(p) - a).length / span)
        d = {k: v * (1 - t) for k, v in wa.items()}
        d["Chest"] = d.get("Chest", 0) + t
        return d

    twisted(bez(a, (a + knot) / 2 + Vector((0, -0.003, -0.006)), knot, 22), R_CORD, wf)
    tube([a + Vector((0, 0.004, 0.004)), a + Vector((0, -0.002, 0.004)), a + Vector((0, -0.004, 0)), a + Vector((0, -0.002, -0.004)), a + Vector((0, 0.004, -0.004))],
         [R_CORD * 0.8] * 5, 6, lambda p, wa=wa: wa)
# knot: a small flat bow-less square knot
th = np.linspace(0, 2 * math.pi, 15)
for off, sx in ((0.0, 1), (-0.002, -1)):
    tube([knot + Vector((math.cos(t) * 0.0085, off - 0.002 - 0.002 * math.sin(2 * t) * sx, math.sin(t) * 0.0055)) for t in th], [0.0027] * 15, 6, chest)
tube([knot + Vector((0, 0.003, 0)), knot + Vector((0, -0.007, 0))], [0.0042, 0.0036], 8, chest)
for sd, sx in (("L", 1), ("R", -1)):
    top = knot + Vector((sx * 0.009, -0.002, -0.004))

    def tw(p, top=top, sd=sd):
        d = (top.z - p[2]) / (T_LEN * 1.45 / 3)
        k = int(np.clip(d, 0, 2))
        f = np.clip(d - k, 0, 1)
        o = {f"Himo_{sd}_{k + 1}": 1.0}
        if f > 0.6 and k < 2:
            g = (f - 0.6) / 0.8
            o = {f"Himo_{sd}_{k + 1}": 1 - g, f"Himo_{sd}_{k + 2}": g}
        return o

    L = T_LEN * (1.0 if sx > 0 else 0.97)
    twisted([knot + Vector((sx * 0.004, -0.002, -0.002))] + [top + Vector((0, 0, -L * t)) for t in np.linspace(0.02, 1, 24)], R_CORD * 0.85, tw)
    e = top + Vector((0, 0, -L))
    zs = [0.003, 0.0, -0.004, -0.008, -0.0095, -0.011, -0.018, -0.028, -0.036]
    rs = [0.0025, 0.0050, 0.0060, 0.0050, 0.0040, 0.0052, 0.0078, 0.0086, 0.0082]
    tube([e + Vector((0, 0, z)) for z in zs], rs, 16, tw, flute=0.07)
km = bpy.data.meshes.new("Himo")
bmesh.ops.recalc_face_normals(kb, faces=kb.faces)
for f in kb.faces:
    f.smooth = len(f.verts) < 6
    for lp in f.loops:
        lp[kuv].uv = swatch("himo")
kb.to_mesh(km)
himo = bpy.data.objects.new("Himo", km)
sc.collection.objects.link(himo)
km.materials.append(m_haori)

# The cord was laid out in the standing pose; un-pose it so it is exact there.
PB = arm.pose.bones
HALF = float(fr[1])


def set_pose(a, fwd=0.0, shoulder=0.0, leg=0.0):
    for p in PB:
        p.rotation_mode = "XYZ"
        p.rotation_euler = (0, 0, 0)
    for sd in "LR":
        PB[f"UpperArm_{sd}"].rotation_euler = (math.radians(a), 0, 0)
        PB[f"Haori_HalfArm_{sd}"].rotation_euler = (math.radians(a) * HALF, 0, 0)
        if shoulder:
            PB[f"Shoulder_{sd}"].rotation_euler = (math.radians(shoulder), 0, 0)
    bpy.context.view_layer.update()


bind(himo, kw)
set_pose(-55)
M = {p.name: np.array(p.matrix @ p.bone.matrix_local.inverted()) for p in PB}
for v in km.vertices:
    acc = np.zeros((4, 4))
    for g in v.groups:
        acc += g.weight * M[himo.vertex_groups[g.group].name]
    v.co = Matrix(acc.tolist()).inverted() @ v.co


# ---------------------------------------------------------------- inner wear: cut from the body's own skin
def from_skin(name, cuts, off, colour, relax):
    ob = body.copy()
    ob.data = body.data.copy()
    ob.name = ob.data.name = name
    sc.collection.objects.link(ob)
    if ob.data.shape_keys:
        ob.shape_key_clear()
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bm.normal_update()
    for v in bm.verts:
        v.co += v.normal * off
    mi = body.matrix_world.inverted()
    for co_, no_ in cuts:
        geom = bm.verts[:] + bm.edges[:] + bm.faces[:]
        bmesh.ops.bisect_plane(bm, geom=geom, plane_co=mi @ Vector(co_), plane_no=(mi.to_3x3() @ Vector(no_)).normalized(), clear_outer=True)
    # Relax bridges the hollows (cloth does), then every vertex is pushed back outside the skin.
    mw = body.matrix_world
    for _ in range(relax):
        new = {v: sum((e.other_vert(v).co for e in v.link_edges), Vector()) / len(v.link_edges) for v in bm.verts if not v.is_boundary}
        for v, c in new.items():
            v.co = v.co.lerp(c, 0.7)
            p = mw @ v.co
            loc_, nn, _, d = bvh.find_nearest(p)
            if (p - loc_).dot(nn) < off:
                v.co = mi @ (loc_ + nn * off)
    bm.to_mesh(ob.data)
    ob.data.materials.clear()
    ob.data.materials.append(m_haori)
    while len(ob.data.uv_layers) > 1:
        ob.data.uv_layers.remove(ob.data.uv_layers[-1])
    ob.data.uv_layers[0].name = "UVMap"
    flat = np.tile(swatch(colour), len(ob.data.loops)).astype(np.float32)
    ob.data.uv_layers[0].data.foreach_set("uv", flat)
    for p in ob.data.polygons:
        p.material_index = 0
    ob.parent = arm
    return ob


top = from_skin("Inner_Top", [((0, 0, 0.735), (0, 0, -1)), ((0, 0, 1.063), (0, 0, 1)), ((0.088, 0, 1.0), (1, 0, 0)), ((-0.088, 0, 1.0), (-1, 0, 0))], 0.0014, "white", 60)
shorts = from_skin("Inner_Shorts", [((0, 0, 0.50), (0, 0, -1)), ((0, 0, 0.765), (0, 0, 1)), ((0.16, 0, 0.7), (1, 0, 0)), ((-0.16, 0, 0.7), (-1, 0, 0))], 0.0030, "eri", 12)

for q in (A.out, A.previews, *map(os.path.dirname, (A.fbx_out, A.blend_out, A.texture_out))):
    os.makedirs(q, exist_ok=True)
set_pose(0)
OUT = [haori, himo, top, shorts]
for garment in OUT:
    garment["prototypeRole"] = "garment"
bpy.ops.object.select_all(action="DESELECT")
for o in [*OUT, arm]:
    o.select_set(True)
bpy.ops.export_scene.fbx(filepath=A.fbx_out, use_selection=True, add_leaf_bones=False, bake_anim=False)


# ---------------------------------------------------------------- fold shading
def bake_fold_shading():
    """Multiply soft ambient occlusion of the standing drape into the atlas (flat toon shaders need it)."""
    sc.render.engine = "CYCLES"
    sc.cycles.samples = 48
    sc.cycles.device = "CPU"
    sc.world = sc.world or bpy.data.worlds.new("W")
    sc.world.light_settings.distance = 0.06
    ao = bpy.data.images.new("AO", 1024, 1024)
    ao.generated_color = (1, 1, 1, 1)
    nd = m_haori.node_tree.nodes.new("ShaderNodeTexImage")
    nd.image = ao
    m_haori.node_tree.nodes.active = nd
    set_pose(-55)
    # Outer faces only: the lining and collar swatches are shared, so they must not receive a bake.
    tmp = haori.copy()
    tmp.data = haori.data.copy()
    sc.collection.objects.link(tmp)
    luv = tmp.data.uv_layers.active.data
    for f in tmp.data.polygons:
        if all(luv[loop].uv.y < 0.5 for loop in f.loop_indices):
            for loop in f.loop_indices:
                luv[loop].uv = (-1, -1)
    haori.hide_render = True
    bpy.ops.object.select_all(action="DESELECT")
    tmp.select_set(True)
    bpy.context.view_layer.objects.active = tmp
    bpy.ops.object.bake(type="AO", margin=6)
    a = np.array(ao.pixels[:], dtype=np.float32).reshape(1024, 1024, 4)[..., :3].mean(-1)
    a[:512] = 1.0
    bpy.data.objects.remove(tmp)
    haori.hide_render = False
    m_haori.node_tree.nodes.remove(nd)
    w, h = img.size
    a = np.kron(a, np.ones((h // 1024, w // 1024), np.float32))
    k = np.clip((a - 0.35) / 0.60, 0, 1)[..., None]
    px = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4)
    shade = np.array([0.80, 0.85, 0.94], np.float32)  # cool shadow, keeps the white clean
    px[..., :3] *= shade * (1 - k) + k
    out = bpy.data.images.new("Haori_BaseColor", w, h)
    out.pixels.foreach_set(px.ravel())
    out.filepath_raw = A.texture_out
    out.file_format = "PNG"
    out.save()
    for x in m_haori.node_tree.nodes:
        if x.type == "TEX_IMAGE":
            x.image = out


bake_fold_shading()

# ---------------------------------------------------------------- numeric check
def inside(ob, eps):
    dg = bpy.context.evaluated_depsgraph_get()
    t = BVHTree.FromObject(body, dg)
    ev = ob.evaluated_get(dg)
    m = ev.to_mesh()
    cnt, worst = 0, 0.0
    for v in m.vertices:
        p = ob.matrix_world @ v.co
        near, nn, _, d = t.find_nearest(p)
        if near is not None and (p - near).dot(nn) < 0 and d > eps:
            cnt += 1
            worst = max(worst, d)
    ev.to_mesh_clear()
    return {"over_mm": eps * 1000, "verts": cnt, "of": len(ob.data.vertices), "max_mm": round(worst * 1000, 1)}


metrics = {"tris": {o.name: sum(len(p.vertices) - 2 for p in o.data.polygons) for o in OUT}, "poses": {}}
for a in (-72, -55, -30, 0, 30, 60, 100):
    set_pose(a)
    metrics["poses"][a] = {"haori": inside(haori, 0.001), "himo": inside(himo, 0.001)}
json.dump(metrics, open(os.path.join(A.out, f"metrics_{A.tag}.json"), "w"), indent=1)
print("METRICS", json.dumps(metrics))

# ---------------------------------------------------------------- renders
sc.render.engine = "BLENDER_EEVEE" if bpy.app.version >= (5, 0) else "BLENDER_EEVEE_NEXT"
sc.render.resolution_x, sc.render.resolution_y = 1024, 1366
sc.view_settings.view_transform = "Standard"
sc.world = sc.world or bpy.data.worlds.new("W")
sc.world.use_nodes = True
bg = sc.world.node_tree.nodes["Background"]
bg.inputs[0].default_value, bg.inputs[1].default_value = (0.42, 0.45, 0.50, 1), 0.38
rig = bpy.data.objects.new("LightRig", None)
sc.collection.objects.link(rig)
for loc_, en, size in (((-1.9, -1.3, 1.5), 52, 0.6), ((1.8, -1.6, 0.3), 5, 2.0), ((1.0, 1.8, 1.4), 22, 1.0)):
    lamp = bpy.data.objects.new("L", bpy.data.lights.new("L", "AREA"))
    lamp.data.energy, lamp.data.size = en, size
    sc.collection.objects.link(lamp)
    lamp.parent = rig
    lamp.location = loc_
    lamp.rotation_euler = (-Vector(loc_)).to_track_quat("-Z", "Y").to_euler()
rig.location = (0, 0, 0.85)
cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
cam.data.lens = 85
sc.collection.objects.link(cam)
sc.camera = cam
VIEWS = {"front": 0, "three_quarter": 35, "back": 180, "left": 90, "back_three_quarter": 145}
SETS = [("stand", -55, "front three_quarter back left"), ("armsup", 100, "front three_quarter back left"), ("down", -72, "back_three_quarter"), ("half", 45, "front")]


def shoot(deg, z, d, path):
    yaw = math.radians(deg)
    rig.rotation_euler = (0, 0, yaw)
    c = Vector((0, 0, z))
    cam.location = c + Vector((math.sin(yaw) * d, -math.cos(yaw) * d, 0.10))
    cam.rotation_euler = (c - cam.location).to_track_quat("-Z", "Y").to_euler()
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True)


for pn, ang, vs in SETS:
    set_pose(ang)
    for vn in vs.split():
        if A.views != "all" and vn not in A.views.split(","):
            continue
        up = ang > 20
        shoot(VIEWS[vn], 0.86 if up else 0.76, 3.5 if up else 2.9, os.path.join(A.out, f"{A.tag}_{pn}_{vn}.png"))
# Customer previews: the standing pose from the five required directions.
set_pose(-72)
for vn, deg in (("front", 0), ("back", 180), ("left", 90), ("right", -90), ("three-quarter", 35)):
    shoot(deg, 0.76, 2.9, os.path.join(A.previews, f"{vn}.png"))
# The delivered source keeps the garment and the armature only; the avatar body is not redistributed.
set_pose(0)
for o in list(bpy.data.objects):
    if o not in OUT and o != arm:
        bpy.data.objects.remove(o)
bpy.ops.outliner.orphans_purge(do_recursive=True)
bpy.ops.file.make_paths_relative() if bpy.data.filepath else None
bpy.context.preferences.filepaths.save_version = 0
bpy.ops.wm.save_as_mainfile(filepath=A.blend_out, relative_remap=True)
