"""Transfer measured Unity clearance requests onto the sewn Blender panels."""

import hashlib
import json

import numpy as np


def apply_clearance(mesh, path, expected_hash, source_fbx_hash, edges, max_move=0.008):
    data = open(path, "rb").read()
    if hashlib.sha256(data).hexdigest() != expected_hash:
        raise ValueError("Clearance evidence hash mismatch")
    document = json.loads(data)
    if document["outfitFbxSha256"] != source_fbx_hash:
        raise ValueError("Clearance evidence belongs to a different garment")

    rows = [v for v in document["vertices"] if v["uv"]["y"] >= 0.5]

    def key(uv):
        return tuple(round(float(x), 5) for x in uv)

    def xyz(v):
        return np.array([v["x"], v["y"], v["z"]], dtype=float)

    unity = {}
    for row in rows:
        k = key((row["uv"]["x"], row["uv"]["y"]))
        unity.setdefault(k, []).append((xyz(row["rest"]), xyz(row["delta"]), row["requestedWorldMm"]))

    blender = {}
    uv = mesh.uv_layers.active.data
    for face in mesh.polygons:
        for li, vi in zip(face.loop_indices, face.vertices):
            if uv[li].uv.y >= 0.5:
                blender.setdefault(key(uv[li].uv), set()).add(vi)

    # UVs establish correspondences. Fit the coordinate conversion using
    # unambiguous points and reject inconsistent pairs before transferring.
    pairs = []
    for k, indices in blender.items():
        if len(indices) != 1 or k not in unity:
            continue
        positions = {tuple(np.round(r[0], 8)) for r in unity[k]}
        if len(positions) == 1:
            pairs.append((next(iter(positions)), tuple(mesh.vertices[next(iter(indices))].co)))
    if len(pairs) < 500:
        raise ValueError(f"Insufficient unique clearance correspondences: {len(pairs)}")
    x = np.array([(*a, 1.0) for a, _ in pairs])
    y = np.array([b for _, b in pairs])
    keep = np.ones(len(x), dtype=bool)
    for _ in range(5):
        transform, _, rank, _ = np.linalg.lstsq(x[keep], y[keep], rcond=None)
        if rank != 4:
            raise ValueError("Clearance coordinate transform is singular")
        error = np.linalg.norm(x @ transform - y, axis=1)
        keep = error <= max(0.00005, float(np.percentile(error[keep], 90)))
    transform, _, _, _ = np.linalg.lstsq(x[keep], y[keep], rcond=None)
    error = np.linalg.norm(x @ transform - y, axis=1)
    if np.median(error) > 0.0001 or int((error < 0.0005).sum()) < 500:
        raise ValueError(f"Clearance coordinate correspondence failed: median {np.median(error) * 1000:.3f} mm")

    delta = np.zeros((len(mesh.vertices), 3))
    assigned = np.zeros(len(mesh.vertices), dtype=bool)
    for k, indices in blender.items():
        for vi in indices:
            original = np.array(mesh.vertices[vi].co)
            for rest, shift, requested in unity.get(k, []):
                mapped = np.append(rest, 1) @ transform
                if np.linalg.norm(mapped - original) > 0.0005:
                    continue
                d = shift @ transform[:3]
                if np.linalg.norm(d) > np.linalg.norm(delta[vi]):
                    delta[vi] = d
                assigned[vi] = True
    if assigned.sum() < 0.9 * len({i for ids in blender.values() for i in ids}):
        raise ValueError("Clearance transfer did not cover the outer panel")
    # Smooth the correction over sewn edges, keeping the original panel topology.
    degree = np.maximum(np.bincount(edges.ravel(), minlength=len(delta)), 1)
    for _ in range(12):
        neighbours = np.zeros_like(delta)
        np.add.at(neighbours, edges[:, 0], delta[edges[:, 1]])
        np.add.at(neighbours, edges[:, 1], delta[edges[:, 0]])
        delta = 0.5 * delta + 0.5 * neighbours / degree[:, None]
    length = np.linalg.norm(delta, axis=1)
    delta *= np.minimum(1, max_move / np.maximum(length, 1e-12))[:, None]
    coords = np.array([v.co for v in mesh.vertices]) + delta
    mesh.vertices.foreach_set("co", coords.ravel())
    mesh.update()
    return {
        "uniqueCorrespondences": len(pairs),
        "medianMappingErrorMm": float(np.median(error) * 1000),
        "mappedVertices": int(assigned.sum()),
        "movedVertices": int((length > 1e-6).sum()),
        "maximumMoveMm": float(np.linalg.norm(delta, axis=1).max() * 1000),
    }
