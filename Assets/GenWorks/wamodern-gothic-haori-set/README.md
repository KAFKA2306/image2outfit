# wamodern-gothic-haori-set (WORKING)

Open, knee-length haori with short slim sleeves and a cord with two tassels, on the Shiroino body. An inner top and shorts are included.

## Build and check

- Build, structure check, Unity import and the pose photographs: `task candidate PRODUCT=wamodern-gothic-haori-set`
- Only replay the built avatar in Unity and photograph the poses again: `task play:check PRODUCT=wamodern-gothic-haori-set`
- The drape needs an NVIDIA GPU. The first build makes its own Python environment for NVIDIA Warp (Apache-2.0). The Shiroino body FBX is local and is not committed.

## How it is made

1. `pattern/haori_flat_pattern.json` in `config/products/wamodern-gothic-haori-set/` is a flat haori cut: back, two fronts, two sleeves and one collar band. `pattern/fabric.json` holds the cloth.
2. `tools/haori/sim.py` drapes that flat cloth on the body while the arms move from hanging (-72 degrees) to raised (100 degrees).
3. `tools/haori/fit.py` solves one rest shape and one set of skin weights that match every one of those drapes. A helper bone turns half as far as the upper arm, so the armpit folds instead of standing up as a board.
4. `tools/haori/blender_build.py` adds the cord, inner wear, texture and previews. The lower haori uses continuous hip and upper-leg weights.
5. `config/products/wamodern-gothic-haori-set/unity-setup.json` declares the material, the half-turn constraint, the tassel PhysBones and the leg colliders.

## Reuse the pattern

Change numbers in `haori_flat_pattern.json`, not the code. For the wide-sleeve version, raise `sleeveDepthCuff` (and `sleeveOut` for longer sleeves), then run the build. For another body, `bodyRef`, the heights (`zTop`, `zUnderarm`, `zHem`, `himoZ`) and the half widths must follow that body, and the body FBX in the build script must change.

## State

- The current build uses continuous hip and upper-leg weights for the lower haori. The tassels retain their PhysBones.
- `Evidence/drape-metrics.json` records body clearance at seven arm angles. This does not establish clearance in every pose.
- The Unity pose check records edge stretch against the neutral bake. Crouch and sit have much less stretching in the lower haori. Raised-arm stills show continuous seams, but one short runtime edge stretches from 1.94 mm to 27.78 mm.
- The candidate remains WORKING. Owner appearance approval, complete penetration review, VRChat runtime verification and release are outstanding.
- The baked half-arm helper turns approximately 73° for a 145° upper-arm rotation in the raised-arm pose. The pose check records both sides and the angle error for each pose. This measurement does not establish motion or appearance acceptance.
- Next action: reduce the weight discontinuity at the right shoulder identified by the pose check, then compare the full pose set and inspect the worn renders.
- Earlier candidates that failed: `config/products/wamodern-gothic-haori-set/shiroino-v8` to `shiroino-v11`.
- Rights: `config/products/wamodern-gothic-haori-set/license.json` (Shiroino body, CC0).
