"""Flat-cut haori pattern -> welded quad mesh with 2D rest shape and a 3D start position.

The start position is a loose T-pose envelope around the body. All rest lengths come from the
flat pattern, never from the 3D start position, so the cloth solver sees real fabric panels.
"""

import json
from dataclasses import dataclass

import numpy as np

PANELS = ("back", "front", "sleeve_back", "sleeve_front", "eri")


@dataclass
class Garment:
    x: np.ndarray  # start positions (n,3)
    quads: np.ndarray  # (q,4)
    uv: np.ndarray  # pattern coordinates per quad corner (q,4,2), metres
    panel: np.ndarray  # panel index per quad
    side: np.ndarray  # +1 / -1 per quad
    himo: tuple  # (left vertex, right vertex)
    params: dict
    tags: dict  # named vertex sets


def _lerp(a, b, t):
    return a + (b - a) * t


def build(path_or_dict):
    p = path_or_dict
    if not isinstance(p, dict):
        with open(p, encoding="utf-8") as f:
            p = json.load(f)
    c = p["cell"]
    zt, nh, sh, zu, zh = p["zTop"], p["neckHalf"], p["sideHalf"], p["zUnderarm"], p["zHem"]
    n_neck = max(3, round(nh / c))
    n_sh = max(4, round((_lerp(sh, p["hemHalfBack"], 0.4) - nh) / c))
    n_lo = round((zu - zh) / c)
    n_up = round((zt - zu) / c)
    n_sl = round((p["sleeveOut"] - sh) / c)
    n_eri = max(3, round(p["eriWidth"] / c))
    n_row = n_lo + n_up

    def z_shoulder(x):
        return zt - p["shoulderSlope"] * np.maximum(0.0, x - nh)

    def body_uv(col_x0, u, row, hem_half):
        """u in [0,1] from the inner x to the side seam."""
        if row <= n_lo:
            side = _lerp(hem_half, sh, row / n_lo)
            x = _lerp(col_x0, side, u)
            # The hem rises towards the side seam so a flared panel still hangs level.
            hem = zh + p["hemSideRise"] * (x / hem_half) ** 2 if hem_half else zh
            return np.array([x, _lerp(hem, zu, row / n_lo)])
        x = _lerp(col_x0, sh, u)
        return np.array([x, _lerp(zu, z_shoulder(x), (row - n_lo) / n_up)])

    def sleeve_uv(k, r):
        x = _lerp(sh, p["sleeveOut"], k / n_sl)
        bot = _lerp(zu, z_shoulder(p["sleeveOut"]) - p["sleeveDepthCuff"], k / n_sl)
        return np.array([x, _lerp(bot, z_shoulder(x), r / n_up)])

    ids, pos = {}, []

    def vid(key, xyz):
        if key not in ids:
            ids[key] = len(pos)
            pos.append(xyz)
        return ids[key]

    def env(x, z, front):
        """Start-shape depth: an ellipse-like envelope that is zero on fold and seams."""
        ax = abs(x)
        torso = 0.115 if front else 0.075
        deep = _lerp(torso, 0.042, np.clip((ax - 0.09) / 0.06, 0, 1))
        top = z_shoulder(ax) - z
        if ax <= sh or z < zu:
            hem_half = 0.5 * (p["hemHalfBack"] + p["hemHalfFront"])
            edge = _lerp(hem_half, sh, np.clip((z - zh) / (zu - zh), 0, 1)) - ax
            if z >= zu:
                edge = max(edge, z - zu)
            edge = max(edge, 0.0)
        else:
            k = (ax - sh) / (p["sleeveOut"] - sh)
            edge = max(z - _lerp(zu, z_shoulder(p["sleeveOut"]) - p["sleeveDepthCuff"], k), 0.0)
        s = min(1.0, max(top, 0.0) / 0.05) ** 0.5 * min(1.0, edge / 0.04) ** 0.5
        return (-deep if front else deep) * s

    quads, uvs, panel, side = [], [], [], []

    def quad(keys_xyz_uv, pn, sg):
        q = [vid(k, x) for k, x, _ in keys_xyz_uv]
        u = [uv for _, _, uv in keys_xyz_uv]
        quads.append(q)
        uvs.append(u)
        panel.append(PANELS.index(pn))
        side.append(sg)

    def corner(kind, sg, i, j):
        """Vertex key (with seam welds), start position and pattern uv for a panel corner."""
        if kind == "back":
            if i <= n_neck:
                bx = nh * i / n_neck
                hem = zh + p["hemSideRise"] * (bx / p["hemHalfBack"]) ** 2
                uv = np.array([bx, _lerp(hem, zu, j / n_lo) if j <= n_lo else _lerp(zu, zt, (j - n_lo) / n_up)])
            else:
                uv = body_uv(nh, (i - n_neck) / n_sh, j, p["hemHalfBack"])
            key = ("B", 0 if i == 0 else sg, i, j)
            front = False
        elif kind == "front":
            uv = body_uv(nh, i / n_sh, j, p["hemHalfFront"])
            if j == n_row or (i == n_sh and j <= n_lo):
                key = ("B", sg, n_neck + i, j)
            else:
                key = ("F", sg, i, j)
            front = True
        else:
            uv = sleeve_uv(i, j)
            front = kind == "sleeve_front"
            if front and j not in (0, n_up) and i == 0:
                key = ("F", sg, n_sh, n_lo + j)
            elif i == 0:
                key = ("B", sg, n_neck + n_sh, n_lo + j)
            elif front and j not in (0, n_up):
                key = ("SF", sg, i, j)
            else:
                key = ("SB", sg, i, j)
        x, z = uv
        y = env(x, z, front)
        return key, np.array([sg * x, y, z]), np.array([sg * x, z])

    def grid(kind, ni, nj):
        for sg in (1, -1):
            for i in range(ni):
                for j in range(nj):
                    cs = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
                    flip = (sg < 0) ^ (kind in ("back", "sleeve_back"))
                    if flip:
                        cs = cs[::-1]
                    quad([corner(kind, sg, a, b) for a, b in cs], kind, sg)

    grid("back", n_neck + n_sh, n_row)
    grid("front", n_sh, n_row)
    grid("sleeve_back", n_sl, n_up)
    grid("sleeve_front", n_sl, n_up)

    # Collar band: one straight strip, sewn to the front edge, over the shoulder, along the back neck.
    seam = [corner("front", 1, 0, j) for j in range(n_row + 1)]
    seam += [corner("back", 1, i, n_row) for i in range(n_neck - 1, -1, -1)]
    seam += [corner("back", -1, i, n_row) for i in range(1, n_neck + 1)]
    seam += [corner("front", -1, 0, j) for j in range(n_row - 1, -1, -1)]
    S = np.array([s[1] for s in seam])
    seg = np.linalg.norm(np.diff(np.array([s[2] for s in seam]), axis=0), axis=1)
    s_len = np.concatenate([[0], np.cumsum(seg)])
    m = len(seam)
    w = p["eriWidth"]

    def eri(k, j):
        q = S[k]
        up = np.clip((n_neck - abs(k - (m - 1) / 2)) / n_neck * 1.5, 0, 1)
        d_front = np.array([-np.sign(q[0]) if abs(q[0]) > 1e-6 else 0.0, -0.15, 0.0])
        d = d_front * (1 - up) + np.array([0, 0.25, 1.0]) * up
        d /= np.linalg.norm(d)
        key = seam[k][0] if j == 0 else ("E", k, j)
        return key, q + d * w * j / n_eri, np.array([w * j / n_eri, s_len[k]])

    for k in range(m - 1):
        for j in range(n_eri):
            sg = 1 if k < (m - 1) / 2 else -1
            cs = [(k, j + 1), (k, j), (k + 1, j), (k + 1, j + 1)]
            quad([eri(a, b) for a, b in cs], "eri", sg)

    x = np.array(pos)
    kz = int(np.argmin([abs(S[k][2] - p["himoZ"]) for k in range(n_row)]))
    himo = (ids[("E", kz, n_eri - 1)], ids[("E", m - 1 - kz, n_eri - 1)])
    tags = {
        "eri": np.array(sorted({ids[k] for k in ids if k[0] == "E"} | {ids[s[0]] for s in seam})),
        "neck_back": np.array([ids[("B", 0 if i == 0 else 1, i, n_row)] for i in range(n_neck + 1)]),
        "eri_grid": np.array([[ids[eri(k, j)[0]] for j in range(n_eri + 1)] for k in range(m)]),
    }
    return Garment(
        x, np.array(quads), np.array(uvs), np.array(panel), np.array(side), himo, p, tags
    )


def triangles(g):
    """Alternating quad split; returns tris, their rest 2D corners and the source quad."""
    q, uv = g.quads, g.uv
    t = np.concatenate([q[:, [0, 1, 2]], q[:, [0, 2, 3]]])
    u = np.concatenate([uv[:, [0, 1, 2]], uv[:, [0, 2, 3]]])
    return t, u


if __name__ == "__main__":
    import sys

    g = build(sys.argv[1])
    print("verts", len(g.x), "quads", len(g.quads), "bbox", g.x.min(0), g.x.max(0), "himo", g.x[list(g.himo)])
