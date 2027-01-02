"""Atlas for the haori: front and back pattern planes, plus flat swatches for collar, lining and cord."""

import sys

import numpy as np
from PIL import Image, ImageFilter

import pattern as pat

N = 2048
X0, Z0, SPAN = -0.32, 0.44, 0.64  # pattern window mapped to one 1024 px tile


def hexrgb(h):
    return np.array([int(h[i : i + 2], 16) for i in (1, 3, 5)], float)


WHITE, NAVY, BLUE, LINING, CYAN = map(hexrgb, ("#F5F7FA", "#1E2B4A", "#A9C3E8", "#C9D8EE", "#27B4DC"))


def seigaiha(x, z, r=0.034):
    """1 on the concentric wave lines, 0 elsewhere (x, z in metres, waves stand on z = 0)."""
    line = np.zeros_like(x)
    done = np.zeros_like(x, bool)
    h = r * 0.5
    for k in range(0, 14):  # lower rows are in front
        cz = k * h - r * 0.5
        cx = np.round((x - (k % 2) * r) / (2 * r)) * 2 * r + (k % 2) * r
        d = np.hypot(x - cx, z - cz)
        inside = (d <= r) & ~done
        t = d / r
        on = sum(((np.abs(t - c) < 0.035)) for c in (0.965, 0.72, 0.47, 0.22)) > 0
        line[inside & on] = 1
        done |= inside
    return line


def plane(p, front):
    n = N // 2 * 2
    xs = X0 + (np.arange(n) + 0.5) / n * SPAN
    zs = Z0 + (n - np.arange(n) - 0.5) / n * SPAN
    x, z = np.meshgrid(xs, zs)
    ax = np.abs(x)
    img = np.broadcast_to(WHITE, x.shape + (3,)).copy()

    def mix(a, col):
        img[:] = img * (1 - a[..., None]) + col * a[..., None]

    half = p["hemHalfFront"] if front else p["hemHalfBack"]
    d_hem = z - p["zHem"] - p["hemSideRise"] * np.minimum(ax / half, 1.1) ** 2
    cuff = p["sleeveOut"] - ax
    sleeve = (z > p["zUnderarm"] - 0.02) & (ax > p["sideHalf"])

    def smooth(t):
        return np.clip(t, 0, 1) ** 2 * (3 - 2 * np.clip(t, 0, 1))

    # A quiet woven diamond repeat follows the same flat-cut coordinates on
    # both sides of the shoulder seam. Keep it clear of the wave borders.
    pitch, width, opacity = 0.044, 0.0012, 0.16
    if not (0 < width < pitch / 4 and 0 < opacity <= 1):
        raise ValueError("Invalid woven lattice dimensions or opacity")
    def thread(coordinate):
        distance = np.abs((coordinate / pitch + 0.5) % 1.0 - 0.5) * pitch
        return 1 - smooth(distance / width)

    weave = np.maximum(thread(ax + z), thread(ax - z))
    weave *= np.where(sleeve, smooth((cuff - 0.075) / 0.025),
                      smooth((d_hem - 0.19) / 0.035))
    mix(weave * opacity, NAVY)
    mix(np.where(sleeve, 0, smooth((0.21 - d_hem) / 0.19)), BLUE)
    mix(np.where(sleeve, smooth((0.085 - cuff) / 0.075), 0), BLUE)
    wave = seigaiha(x, d_hem - 0.012) * smooth((0.115 - d_hem) / 0.03) * ~sleeve
    # On the sleeve the waves stand on the cuff, so their axes are swapped.
    wave_s = seigaiha(z - 1.0, cuff - 0.010, 0.024) * smooth((0.058 - cuff) / 0.02) * sleeve
    mix(np.maximum(wave, wave_s) * 0.92, WHITE)
    mix(((d_hem < 0.012) & ~sleeve).astype(float), NAVY)
    mix(((cuff < 0.011) & sleeve).astype(float), NAVY)
    # Short running stitches sit inside the dark binding. Their spacing is
    # measured along each cut edge, so the cuff stitches turn with the sleeve.
    hem_stitch = (1 - smooth(np.abs(d_hem - 0.006) / 0.0015)) * ~sleeve
    cuff_stitch = (1 - smooth(np.abs(cuff - 0.0055) / 0.0015)) * sleeve
    def stitch_repeat(distance):
        phase = np.abs((distance / 0.008 + 0.5) % 1.0 - 0.5)
        return 1 - smooth((phase - 0.23) / 0.12)

    mix(np.maximum(hem_stitch * stitch_repeat(x), cuff_stitch * stitch_repeat(z)) * 0.48, BLUE)
    seam = (np.abs(ax - p["sideHalf"]) < 0.0007) & (z > p["zUnderarm"])
    if not front:
        seam |= ax < 0.0006
    mix(seam * 0.30, NAVY)
    return Image.fromarray(img.clip(0, 255).astype(np.uint8)).resize((N // 2, N // 2), Image.LANCZOS)


def main(pattern, out):
    p = pat.build(pattern).params
    a = Image.new("RGB", (N, N), tuple(int(c) for c in WHITE))
    a.paste(plane(p, True), (0, 0))
    a.paste(plane(p, False), (N // 2, 0))
    for i, c in enumerate((NAVY, LINING, CYAN, WHITE)):
        a.paste(tuple(int(v) for v in c), (i * N // 4, N // 2, (i + 1) * N // 4, N))
    # The inside follows the same front/back coordinates as the outer panels.
    # Keep its wave motif quiet and leave the other accessory swatches intact.
    lining_size = (N // 4, N // 2)
    panels = a.crop((0, 0, N, N // 2)).resize(lining_size, Image.LANCZOS)
    lining = Image.new("RGB", lining_size, tuple(int(v) for v in LINING))
    lining = Image.blend(lining, panels, 0.30)
    a.paste(lining, (N // 4, N // 2))
    # Fine weave so the cloth does not read as plastic.
    rng = np.random.default_rng(7)
    noise = Image.fromarray((rng.normal(0, 26, (N, N)) + 128).clip(0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.7))
    w = (np.asarray(noise, float) - 128) * 0.12
    Image.fromarray((np.asarray(a, float) + w[..., None]).clip(0, 255).astype(np.uint8)).save(out)


if __name__ == "__main__":
    main(*sys.argv[1:3])
