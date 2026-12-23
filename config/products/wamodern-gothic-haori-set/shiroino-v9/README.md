# Wamodern gothic haori, Shiroino body: v9 record

Status: **NOT PASSING.** v9 is a work-in-progress candidate. Unity import was not run, because the arms-up visual gate failed (see below). The gravity drape image was **not produced**.

Build: `tools/build_wamodern_haori_shiroino.py` (TAG `v9`), Blender 5.2.2 headless. Outputs are local and gitignored, under `.image2outfit/products/wamodern-gothic-haori-set/haori_shiroino_v9/`. The metrics are in `metrics_v9.json` beside this file.

## Owner direction and what v9 does

| Owner direction | v9 status |
|---|---|
| Lower sleeve bag hangs under gravity and does not stay board-like on the arm | **Not achieved.** Dangle bones and weights are in place, but the bag still stands as a board at arms-up in Blender. |
| Add swing bones to the sleeve; adapt the pattern and weights to them | **Done in the build.** `Dangle_Sleeve_{L,R}_01` and `_02` are added to the armature, parented to `UpperArm_{L,R}`. The bag is the lower half of the sleeve (z < 0.968 m). Its weights split the UpperArm share between `_01` and `_02` over a 4 cm blend. Bag verts near the body keep the body skin weights. The Shoulder and LowerArm shares are unchanged. In Blender the bones carry no pose of their own, so the swing comes only from the PhysBone component in Unity (not yet verified). |
| Arms-up image from a gravity cloth simulation, labelled as an approximation | **Not produced.** See "Gravity drape attempts" below. |
| Shorts back to plain, simple solid | **Partly.** Plain per-row ellipse, no wrap or ray cast. 20 verts are still more than 2 mm inside the body, and from the front it reads as a flat dark plate. |
| Shoulder top stands up like a collar: revert the yoke if it is the cause | **Yoke reverted.** The v7 direct front-to-back shoulder seam is back. In the stand front view the shoulder top is flat. A small lip at the back of the neck is still visible in the three-quarter view. |
| Unity import only if the images pass | **Not run.** |

## Metrics (`metrics_v9.json`)

| Pose | Garment verts over 6 mm inside body | Max depth | Seam gap max / mean | Shorts over 2 mm | Inner top over 2 mm |
|---|---|---|---|---|---|
| stand | 13 | 8.5 mm | 28.7 / 8.8 mm | 20 | 20 |
| arms_up | 26 | 26.8 mm | 43.6 / 13.0 mm | 20 | 16 |
| arms_up_mid | 2 | 8.3 mm | 48.2 / 14.4 mm | 20 | 22 |

For comparison: v7 stand 13 verts / 8.5 mm; v8 stand 30 verts / 9.3 mm, arms_up 19 verts / 26.2 mm.

- `unbound_verts` 0, `max_arm_weight_lower_bodice` 0.0.
- The sleeve surrounds the arm at |x| 0.18, 0.25 and 0.32 on both sides (all True).
- Magenta QA (reference only, not a pass metric): stand 5.69 %, arms_up 4.44 %.

## Gravity drape attempts (arms up, approximation)

Blender's static pose does not swing, so the arms-up drape is a Blender cloth run under gravity (-9.81 m/s²). It uses a posed copy of the garment, pinned except for the dangle bag, against the posed body. None of these runs gave a usable drape:

1. **Shaping stiffness** (tension 30, compression 30, shear 12, bending 14): the bag dropped about 9 mm in 30 frames (1.25 s at 24 fps). Free fall would be several metres. The shaping stiffness holds the bag.
2. **Softer fabric** (5 / 5 / 3 / 2), with body collision and without it: the bag settled about 1.5 cm lower and then stopped. Collision barely changed the result, so the bag comes to rest on the arm and torso rather than hanging away from them.
3. **Drape stage inside the build** (softer fabric, sewing springs on, 60 frames): the bag diverged (rose to about 10 m) by frame 10. The likely cause is that 26 garment verts already start inside the body in the arms-up pose. Collision then pushes them violently. Sewing springs off did not fix it. The drape stage was removed from the build, so the build now stays deterministic and the magenta QA is valid.

Conclusion: the gravity drape cannot be judged from v9. The arms-up penetration (26 verts, 26.8 mm max) has to be fixed at the source before a drape means anything. The bag also has to be able to hang clear of the arm.

## Visual review (direct inspection of the renders)

- `v9_stand_front`, `v9_stand_three_quarter`: sleeves hang as wide panels. The shorts are a dark flat plate across the hips. Shoulder top flat. Tassel and kumihimo unchanged from v8.
- `v9_armsup_front`, `v9_armsup_three_quarter`: sleeves stand up as flat boards above the shoulders, the same failure as v8. **FAIL.**

## Next action

Fix the arms-up penetration at the pattern or weight source: the arm-raised bag and the cap verts that pass the body. Then rerun the gravity drape with the same settings, judge the drape image, and only then consider Unity import.
