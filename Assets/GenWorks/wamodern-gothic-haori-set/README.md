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

- R55 adds running stitches to the dark hem and cuff bindings. Unity pose checks passed. Appearance and penetration approval and VRChat runtime remain unverified.
- The R54 haori adds a subtle diamond weave above the wave borders. Its Unity pose check passed. The mesh retains the hem-ease control and patterned lining. Appearance approval and VRChat runtime verification remain outstanding.
- The Unity surface check identifies outer-panel intersections with forearm and hand triangles using body skin weights. R49 measured 247 in neutral, 127 in step, 76 in sit and 73 in crouch. These are diagnostic counts, with visual acceptance and VRChat runtime still unverified.

- The working R49 mesh has a patterned lining and a wider, slightly lifted front hem at 100% Fit_Hem_Ease. The Hem Ease menu toggle drives the shape key in Unity's baked FX check. At 100%, outer-panel body intersections fall from 689 to 619 in step, 596 to 587 in sit, and 758 to 719 in crouch. These counts are diagnostic. VRChat runtime and visual acceptance remain unverified.

- The working R45 mesh adds a raised navy waistband and light piping over the inner wrap-to-shorts transition. Unity pose checks passed; visual and VRChat acceptance remain unverified.
- The working R44 mesh includes a `Fit_Hem_Ease` shape key. Unity BakeMesh measured 17.91 mm maximum displacement at 100%, and restored the default weight to zero. This measurement does not establish appearance or release acceptance.
- At 100% hem ease, Unity measured outer-panel triangle intersections of 663 in step, 590 in sit and 729 in crouch, versus 689, 596 and 758 at default. Remaining intersections require visual review.
- The working R43 mesh adds skinned, overlapping white inner lapels with narrow lining-colour edges. The underlying haori uses the 2 mm capped correction solved across the R33 pose constraints. Local correction inputs are hash-pinned in the job and must be present to rebuild.
- Unity triangle checks measured 640 outer-panel intersections in neutral and 758 in crouch, compared with 658 and 752 in R33. The maximum raised-arm edge ratio fell from 14.11 to 12.76. These diagnostics do not establish visual acceptance.
- The generated mesh showcase records the local source hash and its UV and topology image hashes. UV quality remains unverified.

- The current build uses continuous hip and upper-leg weights for the lower haori. The tassels retain their PhysBones.
- `Evidence/drape-metrics.json` records body clearance at seven arm angles. This does not establish clearance in every pose.
- The Unity pose check records edge stretch against the neutral bake. The current refit reduces the number of edges stretching above twice their neutral length from 2,746 to 2,382 in the raised-arm pose and from 670 to 160 when crossing the arms. The raised-arm 95th percentile increased from 1.41 to 1.44, and the maximum remains 14.53. Crouch and sit retain low skirt stretch.
- The candidate remains WORKING. Owner appearance approval, complete penetration review, VRChat runtime verification and release are outstanding.
- The baked half-arm helper turns approximately 73° for a 145° upper-arm rotation in the raised-arm pose. The pose check records both sides and the angle error for each pose. This measurement does not establish motion or appearance acceptance.
- The Unity edge probe rebakes the worst edge with both endpoints using the first endpoint's weights. In the raised-arm pose, changing the second endpoint's weights moves it 15.42 mm. The cloned baseline bake matches within 0.001 mm. Both endpoints use the lining swatch UV. The probe is diagnostic and does not establish release acceptance.
- The Unity pose check now records projected body overlap with the isolated haori silhouette from four views. Red pixels identify visible body within the silhouette, including intentional openings and foreground occlusion. These images do not establish physical penetration.
- The pose check also records nearest oriented body-surface distances for the live baked haori, separated by atlas region. The outer panel has 492 vertices more than 3 mm behind the nearest surface in neutral and 755 in crouch. Surface boundaries and nearby body parts can make the sign ambiguous, so these are clearance candidates requiring direct review.
- Next action: locate the neutral and crouch outer-panel clearance candidates using their recorded UVs and world positions, then correct the responsible drape constraints. Recheck all poses and inspect the rendered surfaces before accepting a candidate.
- Earlier candidates that failed: `config/products/wamodern-gothic-haori-set/shiroino-v8` to `shiroino-v11`.
- Rights: `config/products/wamodern-gothic-haori-set/license.json` (Shiroino body, CC0).
