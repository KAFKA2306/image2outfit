"""Solve rest shape + skin weights so linear skinning reproduces every simulated drape.

Unknowns per vertex: rest position p (T-pose) and convex weights over
{body, half-arm helper, upper arm, elbow helper}. The half-arm helper is a bone at the shoulder
that turns half as far as the upper arm (a VRC rotation constraint in Unity); it removes the
candy-wrapper collapse that linear blending of body and upper arm gives at the armpit.
"""

import argparse
import itertools
import json

import numpy as np
from scipy import sparse
from scipy.sparse.linalg import splu

SHOULDER = np.array([0.085, 0.006, 1.018])


def rot(a, sign):
    """Upper-arm rotation (degrees, + = raised) about the avatar's front axis; sign +1 = +x arm."""
    t = np.radians(a) * sign
    c, s = np.cos(t), np.sin(t)
    # +x arm raised by +a moves +x towards +z
    return np.array([[c, 0, -s], [0, 1, 0], [s, 0, c]])


def transforms(a, sign, fracs):
    c = SHOULDER * np.array([sign, 1, 1])
    out = []
    for f in fracs:
        R = rot(a * f, sign)
        out.append(np.concatenate([R, (c - R @ c)[:, None]], 1))
    return np.array(out)


def simplex_ls(A, b, G):
    """min |A w - b|^2 + ridge, w on the simplex, by enumerating active sets (few bones)."""
    n, _, k = A.shape
    AtA = np.einsum("nij,nik->njk", A, A) + G * np.eye(k)
    Atb = np.einsum("nij,ni->nj", A, b)
    best, bw = np.full(n, np.inf), np.zeros((n, k))
    for r in range(1, k + 1):
        for S in itertools.combinations(range(k), r):
            S = list(S)
            K = np.zeros((n, r + 1, r + 1))
            K[:, :r, :r] = AtA[:, S][:, :, S]
            K[:, r, :r] = K[:, :r, r] = 1
            rhs = np.concatenate([Atb[:, S], np.ones((n, 1))], 1)
            w = np.linalg.solve(K + 1e-14 * np.eye(r + 1), rhs[..., None])[..., 0][:, :r]
            full = np.zeros((n, k))
            full[:, S] = w
            cost = np.einsum("ni,nij,nj->n", full, AtA, full) - 2 * (full * Atb).sum(1)
            ok = (w >= -1e-9).all(1) & (cost < best - 1e-15)
            best[ok], bw[ok] = cost[ok], np.maximum(full[ok], 0)
    return bw / bw.sum(1, keepdims=True)


def fit(X, angles, omega, quads, side, fracs, smooth, reach, iters=30):
    """reach (n,) in [0,1]: how far a vertex may follow the arm. 0 = coat body (stand shape only)."""
    n = X.shape[1]
    e = np.unique(np.sort(np.concatenate([quads[:, [i, (i + 1) % 4]] for i in range(4)]), axis=1), axis=0)
    W = sparse.coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), (n, n))
    W = W + W.T
    L = sparse.diags(np.asarray(W.sum(1)).ravel()) - W
    lu = splu((sparse.eye(n) + smooth * L).tocsc())
    T = {s: np.array([transforms(a, s, fracs) for a in angles]) for s in (1, -1)}  # (J,B,3,4)
    M = np.where(side[:, None, None, None, None] > 0, T[1][None], T[-1][None])  # (n,J,B,3,4)
    ang = np.asarray(angles)
    only = np.where((ang == -55) | (ang == -30), 5.0, 0.0)
    om = np.sqrt(only[None] * (1 - reach[:, None]) + np.asarray(omega)[None] * reach[:, None])[..., None]
    p = X[int(np.argmin(np.abs(np.asarray(angles))))].copy()
    p0 = p.copy()
    Q = X.transpose(1, 0, 2)
    k = len(fracs)
    for _ in range(iters):
        Y = np.einsum("njbxy,ny->njbx", M[..., :3], p) + M[..., 3]
        A = (Y.transpose(0, 1, 3, 2) * om[..., None]).reshape(n, -1, k)
        w = simplex_ls(A, (Q * om).reshape(n, -1), 1e-5)
        w = np.maximum(lu.solve(w), 0)
        cut = w[:, 1:] * (1 - np.clip(reach * 1.0, 0, 1))[:, None]
        w[:, 1:] -= cut
        w[:, 0] += cut.sum(1)
        w /= w.sum(1, keepdims=True)
        R = np.einsum("nb,njbxy->njxy", w, M)
        A = (R[..., :3] * om[..., None]).reshape(n, -1, 3)
        b = ((Q - R[..., 3]) * om).reshape(n, -1)
        lam = 0.02
        p = np.linalg.solve(np.einsum("nij,nik->njk", A, A) + lam * np.eye(3),
                            (np.einsum("nij,ni->nj", A, b) + lam * p0)[..., None])[..., 0]
    return p, w, L


def skin(p, w, angles, side, fracs):
    """Pose the fitted garment: (J,n,3) positions and (J,n,3,3) linear parts."""
    T = {s: np.array([transforms(a, s, fracs) for a in angles]) for s in (1, -1)}
    M = np.where(side[None, :, None, None, None] > 0, T[1][:, None], T[-1][:, None])
    R = np.einsum("nb,jnbxy->jnxy", w, M)
    return np.einsum("jnxy,ny->jnx", R[..., :3], p) + R[..., 3], R[..., :3]


def clear_body(p, w, side, fracs, L, body_npz, gap, angles, iters=60):
    """Move the rest shape so every checked pose keeps `gap` to the skin (smooth, minimal)."""
    import warp as wp

    wp.config.quiet = True
    d = np.load(body_npz)
    V, Bw, Ba, Bm = d["verts"], d["weights"], d["angles"], d["mats"]

    @wp.kernel
    def query(mesh: wp.uint64, x: wp.array(dtype=wp.vec3), out: wp.array(dtype=wp.vec3), g: float):
        i = wp.tid()
        q = wp.mesh_query_point_sign_normal(mesh, x[i], 0.04)
        out[i] = wp.vec3(0.0, 0.0, 0.0)
        if q.result:
            c = wp.mesh_eval_position(mesh, q.face, q.u, q.v)
            v = x[i] - c
            length = wp.length(v)
            if length > 1.0e-6 and length * q.sign < g:
                out[i] = v * (q.sign / length) * (g - length * q.sign)

    ms = []
    for a in angles:
        M = np.einsum("vb,bij->vij", Bw, Bm[int(np.argmin(np.abs(Ba - a)))])
        b = np.einsum("vij,vj->vi", M[:, :3, :3], V) + M[:, :3, 3]
        ms.append(wp.Mesh(points=wp.array(b, dtype=wp.vec3), indices=wp.array(d["tris"].ravel(), dtype=int)))
    lu = splu((sparse.eye(len(p)) + 1.5 * L).tocsc())
    p = p.copy()
    out = wp.zeros(len(p), dtype=wp.vec3)
    for it in range(iters):
        Y, R = skin(p, w, angles, side, fracs)
        acc, big = np.zeros_like(p), np.zeros(len(p))
        for j, m in enumerate(ms):
            # Raised arms fold the shoulder into itself; clearing those hidden folds fully would
            # puff the standing shoulder, so the required gap fades out above 40 degrees.
            g = gap * float(np.interp(angles[j], [40, 90], [1.0, 0.25]))
            wp.launch(query, len(p), [m.id, wp.array(Y[j], dtype=wp.vec3), out, g])
            c = np.linalg.solve(R[j] + 1e-3 * np.eye(3), out.numpy().astype(float)[..., None])[..., 0]
            length = np.linalg.norm(c, axis=1)
            t = length > big
            acc[t], big[t] = c[t], length[t]
        k = np.linalg.norm(acc, axis=1)
        acc *= np.minimum(1, 0.004 / np.maximum(k, 1e-9))[:, None]
        if it % 20 == 0 or it == iters - 1:
            print("clear", it, "verts below gap", int((big > 2e-4).sum()), "max mm", round(big.max() * 1000, 2))
        p += acc if it > iters - 6 else lu.solve(acc) * 1.6
    return p


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--sim", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--fracs", default="0,0.5,1")
    ap.add_argument("--smooth", type=float, default=2.0)
    ap.add_argument("--pattern", required=True)
    ap.add_argument("--body", required=True)
    ap.add_argument("--gap", type=float, default=0.0048)
    ap.add_argument("--reach-down", type=float, default=0.10)
    a = ap.parse_args()
    S = np.load(a.sim)
    keys = S["angles"]
    use = [i for i, k in enumerate(keys) if not (k < 500 and k + 1000 in keys)]
    ang = [float(keys[i] - 1000 if keys[i] > 500 else keys[i]) for i in use]
    X = S["shapes"][use]
    omega = [{-72.0: 6.0, -55.0: 8.0, -30.0: 3.0, 80.0: 1.5, 100.0: 1.5}.get(x, 1.0) for x in ang]
    side = np.where(S["start"][:, 0] >= 0, 1, -1)
    fr = [float(x) for x in a.fracs.split(",")]
    pt = json.load(open(a.pattern, encoding="utf-8"))
    st = S["start"]
    zu, sh = pt["zUnderarm"], pt["sideHalf"]

    def ease(t):
        return np.clip(t, 0, 1) ** 2 * (3 - 2 * np.clip(t, 0, 1))

    reach = ease((st[:, 2] - (zu - a.reach_down)) / a.reach_down) * ease((np.abs(st[:, 0]) - 0.015) / 0.05)
    p, w, L = fit(X, ang, omega, S["quads"], side, fr, a.smooth, reach)
    # Include sleeve following in the clearance solve so its geometry and
    # exported skin weights describe the same deformation.
    sleeve_influence = np.zeros(len(p))
    sleeve_influence[np.unique(S["quads"][np.isin(S["panel"], (2, 3))])] = 1
    for _ in range(12):
        sleeve_influence -= 0.5 * (L @ sleeve_influence) / np.maximum(L.diagonal(), 1)
    follow = 0.85 * sleeve_influence * ease((np.abs(p[:, 0]) - (pt["sideHalf"] - 0.045)) /
                                            ((pt["sleeveOut"] - pt["sideHalf"]) * 0.7))
    transfer = w[:, :2].sum(axis=1) * follow
    w[:, :2] *= 1 - follow[:, None]
    w[:, 2] += transfer
    p = clear_body(p, w, side, fr, L, a.body, a.gap, [-72.5, -55, -40, -20, 0, 20, 40, 60, 80, 100])
    Y, _ = skin(p, w, ang, side, fr)
    rep = {}
    for j, x in enumerate(ang):
        d = np.linalg.norm(Y[j] - X[j], axis=1) * 1000
        rep[x] = {"mean_mm": round(float(d.mean()), 2), "p95_mm": round(float(np.percentile(d, 95)), 2)}
    print(rep)
    np.savez(a.out, rest=p, weights=w, sleeve_influence=sleeve_influence, fracs=fr, side=side, angles=np.array(ang), shapes=Y, sim=X,
             quads=S["quads"], uv=S["uv"], panel=S["panel"], qside=S["side"], himo=S["himo"], eri_grid=S["eri_grid"], start=S["start"])
    json.dump({"fracs": fr, "residual": {str(k): v for k, v in rep.items()}}, open(a.out.replace(".npz", ".json"), "w"), indent=1)
