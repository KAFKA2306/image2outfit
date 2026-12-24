"""Dump the avatar body, its skin weights and per-pose bone matrices to an npz (Blender)."""

import math
import sys

import bpy
import numpy as np

fbx, out = sys.argv[sys.argv.index("--") + 1 :][:2]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=fbx)
body = bpy.data.objects["SiroinoSotai_PC"]
arm = bpy.data.objects["Armature"]
me = body.data
me.calc_loop_triangles()
v = np.array([body.matrix_world @ x.co for x in me.vertices], dtype=np.float64)
tri = np.array([t.vertices for t in me.loop_triangles], dtype=np.int32)
bones = [b.name for b in arm.data.bones]
bi = {n: i for i, n in enumerate(bones)}
w = np.zeros((len(v), len(bones)))
names = {g.index: g.name for g in body.vertex_groups}
for x in me.vertices:
    for g in x.groups:
        if names[g.group] in bi:
            w[x.index, bi[names[g.group]]] = g.weight
w /= np.maximum(w.sum(1, keepdims=True), 1e-9)


def mats():
    bpy.context.view_layer.update()
    mw = arm.matrix_world
    return np.array(
        [mw @ p.matrix @ p.bone.matrix_local.inverted() @ mw.inverted() for p in arm.pose.bones]
    )


assert [p.name for p in arm.pose.bones] == bones
for p in arm.pose.bones:
    p.rotation_mode = "XYZ"
angles = np.arange(-80.0, 105.0, 2.5)
M = []
for a in angles:
    for s in "LR":
        arm.pose.bones[f"UpperArm_{s}"].rotation_euler = (math.radians(a), 0, 0)
    M.append(mats())
np.savez(
    out,
    verts=v,
    tris=tri,
    weights=w,
    bones=np.array(bones),
    heads=np.array([arm.matrix_world @ b.head_local for b in arm.data.bones]),
    angles=angles,
    mats=np.array(M),
)
