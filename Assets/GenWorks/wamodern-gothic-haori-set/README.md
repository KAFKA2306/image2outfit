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
4. `tools/haori/blender_build.py` adds the cord, the inner wear, the hem bones, the texture and the previews.
5. `config/products/wamodern-gothic-haori-set/unity-setup.json` declares the material, the half-turn constraint, the PhysBones and the leg colliders.

## Reuse the pattern

Change numbers in `haori_flat_pattern.json`, not the code. For the wide-sleeve version, raise `sleeveDepthCuff` (and `sleeveOut` for longer sleeves), then run the build. For another body, `bodyRef`, the heights (`zTop`, `zUnderarm`, `zHem`, `himoZ`) and the half widths must follow that body, and the body FBX in the build script must change.

## State

- Numbers: `Evidence/drape-metrics.json` (0 vertices deeper than 1 mm inside the body in seven arm angles).
- Unity body-mask photographs cover raised arms and a strongly bent elbow drawn back. The inspected sleeve cuffs remain continuous. Motion between poses is unverified.
- Not verified: the look inside the VRChat client and the owner's visual review.
- Next action: review the current candidate's appearance and pose evidence, then verify installation and movement in the VRChat client before release.
- Earlier candidates that failed: `config/products/wamodern-gothic-haori-set/shiroino-v8` to `shiroino-v11`.
- Rights: `config/products/wamodern-gothic-haori-set/license.json` (Shiroino body, CC0).
