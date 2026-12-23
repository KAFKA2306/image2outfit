# Wamodern gothic haori, Shiroino body: v11 record (knee length, tie on the front panel)

Status: **NOT PASSING.** Unity import was not run.

Owner feedback on v10 (task a0c3): (1) the coat looked cropped at the waist, so return to a knee-top length; (2) the blue kumihimo floated beside the chest, so attach it to the front panels and let the two tassels hang; (3) the navy shorts looked like a floating tube, so remove them or make them a plain body-fitting pair; (4) remove the translucent flat plate at the front; (5) do not repeat the diverging cloth settle, and investigate external tools.

## What changed from v10

- **Length.** The torso and skirt hem is at z = 0.47 m (`--hem-z`), just above the knee (knee 0.414 m, crotch 0.574 m).
- **Shell rows from the convex hull.** Each torso row is the convex hull of the body's cross-section at that height, ray-cast from its centroid and pushed out 12 mm (plus a 3 cm flare toward the hem). Below the crotch the hull covers both legs as one closed section, so the shell does not wrap the legs as two tubes. Earlier rows ray-cast from the body surface could not do this and produced skirt-like flares.
- **Front.** The centre-front gap is reduced to a 0.025 rad seam; the tie closes it. The see-through plate is gone.
- **Tie.** The knot, the loop and both tassel tops and bottoms are computed from the shell surface (`shell_pt`), so they sit on the right front panel just outside the seam and the tassels hang straight down the front. Weights still come from the body skin at the tie position.
- **Shorts.** Plain hull band at z 0.60–0.68, 8 mm off the skin (it is hidden under the knee-length skirt in the renders).

## Metrics (`metrics_v11.json`)

| Pose | Garment verts over 6 mm inside body | Max depth | Shorts over 2 mm | Inner top over 2 mm |
|---|---|---|---|---|
| stand | 52 | 15.4 mm | 4 | 20 |
| arms_up | 16 | 12.1 mm | 4 | 16 |
| arms_up_mid | 16 | 13.3 mm | 4 | 22 |

- `unbound_verts` 0.
- Penetration went up from v10 (44 at stand): the hull rows are a convex envelope, so they lie outside the body's cross-section per row but cross the thigh/crotch slope between rows.

## Visual review (direct inspection)

- **Stand front and three-quarter:** the garment is a closed, straight-sided knee-length column with a narrow seam down the front. It reads as a sheath dress, not an open haori. The sleeves are short, narrow and attached at the shoulder. The tie is on the right front panel and its two tassels hang down the front. **Fail on silhouette and on natural fall.**
- **Arms-up front:** sleeves follow the arms (no boards), the knee-length column is unchanged. **Sleeve pass, overall fail.**
- **Length:** knee-top, as requested.
- **Shorts:** not visible under the skirt. Penetration 4 verts over 2 mm (negligible).

## Drape and external tools (owner item 5)

- **No drape was produced.** The v10 settle diverged twice, so it was not repeated. A drape would need a new cloth setup, not a repeat of that run.
- **Research (WebSearch, 2026-12-23):**
  - *Wretch AutoFit* (Blender add-on, GPL-3.0-or-later, open source): fits a garment from one body to another. It does not generate a haori from our body, so it does not apply here. Not tried.
  - *Bystedt's Cloth Builder* (free Blender add-on, license not stated): a cloth workflow helper. Not tried, because the license is not stated and the failure was in the cloth setup, not in the tooling.
  - *Garment Tool, Simply Cloth, RLX Auto Fit, Garment Studio, AI Tailor*: paid or proprietary. Not used.
  - *CC0 haori or kimono meshes*: none found in the search. The free kimono models on CGTrader carry marketplace licenses, not CC0. Not used (the owner's rights rule forbids guessing a license).
  - *Data Transfer weights*: built into Blender. The v11 binding already transfers the body skin weights by nearest vertex, so there was nothing to gain from switching.

## Next step

The silhouette needs an open front panel with a real hem, and the fall needs a physical setup (for example a cloth settle with the sleeves pinned, a small time step, and a check that no free vertex leaves the body's bounding box). That is a new piece of work, not a fix to this shell build. Until then this stays a non-passing record.

Renders: `.image2outfit/products/wamodern-gothic-haori-set/haori_shiroino_v11/` (gitignored).
