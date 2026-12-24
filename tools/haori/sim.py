"""GPU cloth drape (XPBD, NVIDIA Warp) of the haori pattern on the moving avatar body.

One continuous run: settle in T-pose, lower the arms, then raise them overhead, settling at every
recorded arm angle. Each recorded shape is a real drape for that pose, not a posed copy.
"""

import argparse
import json
import time

import numpy as np
import warp as wp

import pattern as pat

wp.config.enable_backward = False
wp.init()


@wp.kernel
def predict(x: wp.array(dtype=wp.vec3), v: wp.array(dtype=wp.vec3), xp: wp.array(dtype=wp.vec3),
            g: wp.vec3, dt: float, damp: float):
    i = wp.tid()
    v1 = (v[i] + g * dt) * damp
    s = wp.length(v1)
    if s > 3.0:
        v1 = v1 * (3.0 / s)
    xp[i] = x[i]
    x[i] = x[i] + v1 * dt


@wp.kernel
def stretch(x: wp.array(dtype=wp.vec3), e: wp.array(dtype=wp.vec2i), rest: wp.array(dtype=float),
            alpha: wp.array(dtype=float), off: int):
    k = wp.tid() + off
    a = e[k][0]
    b = e[k][1]
    d = x[a] - x[b]
    length = wp.length(d)
    if length > 1.0e-9:
        c = d * ((length - rest[k]) / (length * (2.0 + alpha[k])))
        x[a] = x[a] - c
        x[b] = x[b] + c


@wp.kernel
def bend(x: wp.array(dtype=wp.vec3), h: wp.array(dtype=wp.vec4i), kk: wp.array(dtype=wp.vec4),
         alpha: wp.array(dtype=float), off: int):
    k = wp.tid() + off
    i = h[k]
    w = kk[k]
    s = x[i[0]] * w[0] + x[i[1]] * w[1] + x[i[2]] * w[2] + x[i[3]] * w[3]
    lam = s / (wp.dot(w, w) + alpha[k])
    x[i[0]] = x[i[0]] - lam * w[0]
    x[i[1]] = x[i[1]] - lam * w[1]
    x[i[2]] = x[i[2]] - lam * w[2]
    x[i[3]] = x[i[3]] - lam * w[3]


@wp.kernel
def collide(mesh: wp.uint64, x: wp.array(dtype=wp.vec3), xp: wp.array(dtype=wp.vec3), thk: float,
            mu: float, dt: float):
    i = wp.tid()
    q = wp.mesh_query_point_sign_normal(mesh, x[i], 0.05)
    if q.result:
        p = wp.mesh_eval_position(mesh, q.face, q.u, q.v)
        n = wp.mesh_eval_face_normal(mesh, q.face)
        d = x[i] - p
        dist = wp.length(d)
        if dist > 1.0e-6:
            n = d * (q.sign / dist)
        sd = dist * q.sign
        if sd < thk:
            push = thk - sd
            x[i] = x[i] + n * push
            bv = wp.mesh_eval_velocity(mesh, q.face, q.u, q.v)
            rel = x[i] - xp[i] - bv * dt
            t = rel - n * wp.dot(rel, n)
            tl = wp.length(t)
            if tl > 1.0e-9:
                x[i] = x[i] - t * wp.min(1.0, mu * push / tl)


@wp.kernel
def self_collide(grid: wp.uint64, x: wp.array(dtype=wp.vec3), xp: wp.array(dtype=wp.vec3), dx: wp.array(dtype=wp.vec3),
                 nb: wp.array2d(dtype=int), r: float, mu: float):
    i = wp.hash_grid_point_id(grid, wp.tid())
    xi = x[i]
    acc = wp.vec3(0.0, 0.0, 0.0)
    n = int(0)
    for j in wp.hash_grid_query(grid, xi, r):
        if j != i:
            d = xi - x[j]
            length = wp.length(d)
            if length < r and length > 1.0e-7:
                skip = int(0)
                for k in range(nb.shape[1]):
                    if nb[i, k] == j:
                        skip = 1
                if skip == 0:
                    u = d / length
                    push = 0.5 * (r - length)
                    acc = acc + u * push
                    rel = (xi - xp[i]) - (x[j] - xp[j])
                    t = rel - u * wp.dot(rel, u)
                    tl = wp.length(t)
                    if tl > 1.0e-9:
                        acc = acc - t * (0.5 * wp.min(1.0, mu * push / tl))
                    n += 1
    if n > 0:
        dx[i] = acc / float(wp.max(n, 1)) * 1.3
    else:
        dx[i] = wp.vec3(0.0, 0.0, 0.0)


@wp.kernel
def add(x: wp.array(dtype=wp.vec3), dx: wp.array(dtype=wp.vec3)):
    i = wp.tid()
    x[i] = x[i] + dx[i]


@wp.kernel
def himo_limit(x: wp.array(dtype=wp.vec3), a: wp.array(dtype=int), b: wp.array(dtype=int), mx: float):
    """The cord is an inequality: it only pulls when the two collars are farther apart than its length."""
    k = wp.tid()
    d = x[a[k]] - x[b[k]]
    length = wp.length(d)
    if length > mx:
        c = d * (0.1 * (length - mx) / length)
        x[a[k]] = x[a[k]] - c
        x[b[k]] = x[b[k]] + c


@wp.kernel
def keep_open(x: wp.array(dtype=wp.vec3), idx: wp.array(dtype=int), sg: wp.array(dtype=float), half: float):
    """Dressed opening: collar vertices stay on their own side, so spare width falls into folds."""
    k = wp.tid()
    i = idx[k]
    if x[i][0] * sg[k] < half:
        x[i] = wp.vec3(x[i][0] + 0.05 * (half * sg[k] - x[i][0]), x[i][1], x[i][2])


@wp.kernel
def finish(x: wp.array(dtype=wp.vec3), xp: wp.array(dtype=wp.vec3), v: wp.array(dtype=wp.vec3), dt: float):
    i = wp.tid()
    v[i] = (x[i] - xp[i]) / dt


@wp.kernel
def set_body(p: wp.array(dtype=wp.vec3), vel: wp.array(dtype=wp.vec3), a: wp.array(dtype=wp.vec3),
             b: wp.array(dtype=wp.vec3), t: float, inv: float):
    i = wp.tid()
    p[i] = a[i] * (1.0 - t) + b[i] * t
    vel[i] = (b[i] - a[i]) * inv


def cross2(a, b):
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def color(items, n):
    """Greedy colouring so constraints in one colour share no vertex."""
    used = [0] * n
    col = np.empty(len(items), dtype=np.int32)
    for k, it in enumerate(items.tolist()):
        m = 0
        for i in it:
            m |= used[i]
        c = 0
        while (m >> c) & 1:
            c += 1
        col[k] = c
        for i in it:
            used[i] |= 1 << c
    order = np.argsort(col, kind="stable")
    cnt = np.bincount(col)
    return order, np.concatenate([[0], np.cumsum(cnt)])


class Body:
    def __init__(self, path):
        d = np.load(path)
        self.v, self.t, self.w = d["verts"], d["tris"], d["weights"]
        self.angles, self.M = d["angles"], d["mats"]
        self.bones = [str(b) for b in d["bones"]]

    def mats(self, a):
        i = int(np.clip(np.searchsorted(self.angles, a) - 1, 0, len(self.angles) - 2))
        f = (a - self.angles[i]) / (self.angles[i + 1] - self.angles[i])
        return self.M[i] * (1 - f) + self.M[i + 1] * f

    def pose(self, a):
        M = np.einsum("vb,bij->vij", self.w, self.mats(a))
        return np.einsum("vij,vj->vi", M[:, :3, :3], self.v) + M[:, :3, 3]


def build_constraints(g, fab):
    tris, uv = pat.triangles(g)
    n = len(g.x)
    eri = np.concatenate([g.panel == 4, g.panel == 4])
    # structural + both diagonals per quad; averaged where panels meet
    acc = {}
    for q, u, pn in zip(g.quads, g.uv, g.panel):
        for a, b, kind in ((0, 1, 0), (1, 2, 0), (2, 3, 0), (3, 0, 0), (0, 2, 1), (1, 3, 1)):
            if q[a] == q[b]:
                continue
            k = (min(q[a], q[b]), max(q[a], q[b]))
            acc.setdefault(k, []).append((np.linalg.norm(u[a] - u[b]), kind))
    e = np.array(list(acc))
    rest = np.array([np.mean([r for r, _ in v]) for v in acc.values()])
    kind = np.array([v[0][1] for v in acc.values()])
    # area mass
    A = 0.5 * np.abs(cross2(uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]))
    mass = np.zeros(n)
    np.add.at(mass, tris.ravel(), np.repeat(A * fab["density"] / 3, 3))
    m = float(np.median(mass))
    # isometric bending over every interior edge, intrinsic (works across seams and the shoulder fold)
    em = {}
    for ti, t in enumerate(tris):
        for c in range(3):
            a, b = t[c], t[(c + 1) % 3]
            em.setdefault((min(a, b), max(a, b)), []).append((ti, c))
    H, K, S = [], [], []
    for (a, b), fs in em.items():
        if len(fs) != 2:
            continue
        o, cots, area = [], [], 0.0
        for ti, c in fs:
            u, t = uv[ti], tris[ti]
            ia = c if t[c] == a else (c + 1) % 3
            ib = 3 - ia - ((c + 2) % 3)
            io = (c + 2) % 3
            def cot(i, j, k):
                p, q = u[j] - u[i], u[k] - u[i]
                return float(p @ q / max(abs(cross2(p, q)), 1e-12))
            o.append(t[io])
            cots.append((cot(ia, ib, io), cot(ib, ia, io)))
            area += A[ti]
        (c0a, c0b), (c1a, c1b) = cots
        kv = np.array([c0b + c1b, c0a + c1a, -(c0a + c0b), -(c1a + c1b)])
        H.append((a, b, o[0], o[1]))
        K.append(kv)
        k_eri = fab["eriBend"] if eri[fs[0][0]] or eri[fs[1][0]] else 1.0
        S.append(3.0 / area * fab["bend"] * k_eri)
    return e, rest, kind, m, np.array(H), np.array(K), np.array(S)


def neighbours(e, n, hops=2, width=28):
    adj = [set() for _ in range(n)]
    for a, b in e:
        adj[a].add(b)
        adj[b].add(a)
    out = -np.ones((n, width), dtype=np.int32)
    for i in range(n):
        s = set(adj[i])
        for _ in range(hops - 1):
            s |= set().union(*(adj[j] for j in s))
        s.discard(i)
        s = sorted(s)[:width]
        out[i, : len(s)] = s
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--body", required=True)
    ap.add_argument("--pattern", required=True)
    ap.add_argument("--fabric", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    t0 = time.time()
    fab = json.load(open(a.fabric, encoding="utf-8"))
    g = pat.build(a.pattern)
    body = Body(a.body)
    dev = "cuda:0"
    n = len(g.x)
    e, rest, kind, m, H, K, S = build_constraints(g, fab)
    sub = fab["substeps"]
    dt = 1.0 / 60.0 / sub
    alpha = np.where(kind == 0, 1.0 / fab["stretch"], 1.0 / fab["shear"]) * m / dt**2
    o, eo = color(e, n)
    we, wr, wa = (wp.array(e[o].astype(np.int32), dtype=wp.vec2i, device=dev),
                  wp.array(rest[o], dtype=float, device=dev), wp.array(alpha[o], dtype=float, device=dev))
    o, ho = color(H, n)
    wh, wk, wb = (wp.array(H[o].astype(np.int32), dtype=wp.vec4i, device=dev),
                  wp.array(K[o], dtype=wp.vec4, device=dev), wp.array((m / dt**2 / S)[o], dtype=float, device=dev))
    nb = wp.array(neighbours(e, n), dtype=int, device=dev)
    x = wp.array(g.x, dtype=wp.vec3, device=dev)
    xp, v, dx = wp.zeros_like(x), wp.zeros_like(x), wp.zeros_like(x)
    P = wp.array(body.pose(0.0), dtype=wp.vec3, device=dev)
    V = wp.zeros_like(P)
    mesh = wp.Mesh(points=P, indices=wp.array(body.t.ravel(), dtype=int, device=dev), velocities=V)
    grid = wp.HashGrid(64, 64, 64, device=dev)
    ha, hb = wp.array([g.himo[0]], dtype=int, device=dev), wp.array([g.himo[1]], dtype=int, device=dev)
    eg = g.tags["eri_grid"][:, 1:].ravel()
    eg = eg[(g.x[eg, 2] < g.params["himoZ"])]
    ei = wp.array(eg.astype(np.int32), dtype=int, device=dev)
    es = wp.array(np.sign(g.x[eg, 0]), dtype=float, device=dev)
    r = fab["selfRadius"]

    def frame(a0, a1, damp):
        A = wp.array(body.pose(a0), dtype=wp.vec3, device=dev)
        B = wp.array(body.pose(a1), dtype=wp.vec3, device=dev)
        for s in range(sub):
            if s % 5 == 0:
                wp.launch(set_body, len(body.v), [P, V, A, B, (s + 5) / sub, 60.0], device=dev)
                mesh.refit()
                grid.build(x, r)
            wp.launch(predict, n, [x, v, xp, wp.vec3(0.0, 0.0, -9.81), dt, damp], device=dev)
            for c in range(len(ho) - 1):
                wp.launch(bend, int(ho[c + 1] - ho[c]), [x, wh, wk, wb, int(ho[c])], device=dev)
            for _ in range(fab["iterations"]):
                for c in range(len(eo) - 1):
                    wp.launch(stretch, int(eo[c + 1] - eo[c]), [x, we, wr, wa, int(eo[c])], device=dev)
            wp.launch(himo_limit, 1, [x, ha, hb, g.params["himoLength"]], device=dev)
            wp.launch(keep_open, len(eg), [x, ei, es, g.params["openHalf"]], device=dev)
            wp.launch(self_collide, n, [grid.id, x, xp, dx, nb, r, fab["selfFriction"]], device=dev)
            wp.launch(add, n, [x, dx], device=dev)
            wp.launch(collide, n, [mesh.id, x, xp, fab["thickness"], fab["friction"], dt], device=dev)
            wp.launch(finish, n, [x, xp, v, dt], device=dev)

    cur = 0.0
    shapes, log = {}, {}

    def go(target, frames, hold):
        nonlocal cur
        start = cur
        for i in range(frames):
            nxt = start + (target - start) * (i + 1) / frames
            frame(cur, nxt, fab["damping"])
            cur = nxt
        for _ in range(hold):
            frame(cur, cur, fab["damping"])
        X = x.numpy().astype(np.float64)
        ln = np.linalg.norm(X[e[:, 0]] - X[e[:, 1]], axis=1)
        st = kind == 0
        sp = np.linalg.norm(v.numpy(), axis=1)
        log[f"{target:g}"] = {
            "strain_p99": float(np.percentile(np.abs(ln[st] / rest[st] - 1), 99)),
            "speed_p95": float(np.percentile(sp, 95)),
            "hem_z_min": float(X[:, 2].min()),
            "bbox": np.round([X.min(0), X.max(0)], 3).tolist(),
        }
        print(target, log[f"{target:g}"], round(time.time() - t0, 1), "s", flush=True)
        return X

    go(0.0, 1, fab["settle"])
    for ang in fab["down"]:
        shapes[ang] = go(ang, 25, fab["hold"])
    for ang in fab["up"]:
        X = go(ang, 25, fab["hold"])
        shapes[ang + (1000 if ang in shapes else 0)] = X
    np.savez(a.out, angles=np.array(list(shapes)), shapes=np.array(list(shapes.values())), quads=g.quads,
             uv=g.uv, panel=g.panel, side=g.side, himo=np.array(g.himo), eri_grid=g.tags["eri_grid"], start=g.x)
    json.dump({"log": log, "seconds": time.time() - t0, "verts": n, "fabric": fab, "warp": wp.config.version},
              open(a.out.replace(".npz", ".json"), "w"), indent=1)


main()
