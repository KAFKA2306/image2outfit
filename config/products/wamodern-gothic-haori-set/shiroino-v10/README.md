# Wamodern gothic haori, Shiroino body: v10 record (slim short sleeves)

Status: **NOT PASSING.** Unity import was not run, because the pass criteria failed on the natural-fall check (see below).

Owner direction (item 358): narrow, short sleeves; first garment to pass; keep design 4 (the kumihimo cord with two hanging tassels); the arms-up front and back renders must show sleeves that do not stand like boards, no cut at the shoulder, no notable penetration or holes, and a natural fall. External tools are allowed.

## What changed from v9

- **Garment construction.** The cloth-sewn pattern is replaced by shells that are ray-cast from the body surface (no cloth simulation, no sewing springs):
  - torso shell: 48 columns, 25 rows, hem to just below the shoulder line, 12 mm off the skin, front-centre opening (about 11 degrees each side removed), 3 cm extra flare at the hem;
  - sleeve shells: one per side, 12 rows from the cuff (x = 0.24 m along the arm) to the armhole root (x = 0.09 m, inside the torso shell so the shoulder has no gap), 14 mm off the arm skin, 36 columns.
- **Binding.** Every sleeve vertex is bound to the arm bones (Shoulder/UpperArm/LowerArm shares, unchanged), so the sleeve rotates with the arm. The lower half of each sleeve is split onto the `Dangle_Sleeve_{L,R}_{01,02}` bones, as in v9. Torso vertices keep the body skin transfer.
- **Sleeve parameters.** `--sleeve-len 0.24` (was 0.375), `--sleeve-drop 0.03` (was 0.12), `--sleeve-ease 0.016` (was 0.028), `--sleeve-root 0.09`.
- **Shorts.** Plain per-row ellipse, 10% margin + 12 mm: 0 verts more than 2 mm inside the body.
- **Renders.** Stand front, back, left, right and three-quarter; arms-up front, back and three-quarter; magenta QA.
- **Cloth.** Not used for the garment. Its one trial (a torso settle under gravity, with the sleeves and shoulder band pinned) diverged in both stiffness settings and was removed. The free hem went to -4.2 m and to -2.1 m respectively.

## Metrics (`metrics_v10.json`)

| Pose | Garment verts over 6 mm inside body | Max depth | Shorts over 2 mm | Inner top over 2 mm |
|---|---|---|---|---|
| stand | 44 | 13.3 mm | 0 | 20 |
| arms_up | 0 | 0 | 0 | 16 |
| arms_up_mid | 0 | 0 | 0 | 22 |

- `unbound_verts` 0, `max_arm_weight_lower_bodice` 0.0; the sleeve surrounds the arm at |x| 0.11, 0.16 and 0.22 on both sides.
- Magenta QA (reference only): stand 5.52 %, arms_up 4.30 %.
- Metric gap: the penetration check counts only verts whose normal points into the body. Verts flung far away (as in the failed cloth settle) are not counted, so the metric cannot be trusted to catch explosions on its own.

## Visual review (direct inspection of the renders)

- **Sleeves:** short and narrow, and they follow the arm at arms-up. Not board-like. **Pass.**
- **Shoulder:** the sleeve root meets the torso shell, with no visible cut at the shoulder in the stand front or three-quarter views. **Pass (by eye).**
- **Penetration:** 44 verts over 6 mm at stand, max 13 mm, most likely at the sleeve root and armpit. Not obvious in the renders, but not clean either. **Marginal.**
- **Natural fall: FAIL.** The torso is a rigid shell that stops at the upper thigh (the hem floor is z = 0.74 m). It reads as a cropped jacket rather than a haori that falls. The inner top shows through the open front as a flat white strip.
- **Length:** the haori is shorter than the earlier hem just above the knee. This is a change the owner has not approved.
- **Design element:** the kumihimo cord and the two tassels are kept. The shorts are a plain dark band (no penetration).

## Verdict and next step

Not passing. Three things are needed before a second pass:

1. A drape that falls naturally. A cloth settle is the obvious route, but the first two tries exploded. The next step is to pin more of the torso and use smaller collision distances, or to use a settle with an explicit inextensible hem, and to test the free-verts-far-from-body check before judging a drape.
2. A hem length decision from the owner (the current upper-thigh hem versus knee length).
3. Penetration at the sleeve root and armpit (44 verts at stand).

Renders: `.image2outfit/products/wamodern-gothic-haori-set/haori_shiroino_v10/` (gitignored), with `v10_stand_front.png`, `v10_stand_three_quarter.png`, `v10_armsup_front.png`, `v10_armsup_three_quarter.png` and others.
