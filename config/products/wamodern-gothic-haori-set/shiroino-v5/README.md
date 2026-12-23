# wamodern-gothic-haori-set — Shiroino 素体 v5 羽織（型紙・作り直し手順）

本体の生成元は `tools/build_wamodern_haori_shiroino_v5.py`。Shiroino 素体（有料・非公開）は **リポジトリに含めない**。出力（`.blend` / `.fbx` / レンダー画像）は `.image2outfit/products/wamodern-gothic-haori-set/haori_shiroino_v5/` に出る（gitignore 済み）。

## 型紙の考え方

- 前作（一体 Hunyuan3D メッシュ）の代わりに、**パネル縫製型紙**（前身頃 2 枚・後身頃 1 枚・袖 2 枚、袖は前後の 2 枚を袖山・袖底で縫う）を素体の実メッシュ寸法から組み立てる。
- 縫い目は Blender Cloth の **sewing springs** で縫い、素体メッシュを **collision** にして静止状態を解く（sim 40 フレーム、約 6 秒）。
- **リグへの付け方（ウェイト）**は、素体自身のスキンウェイトを使う。一体メッシュへのウェイト小手先パッチは使わない。
  - 素体メッシュからの距離が 5 cm 以内の頂点（肩・腋・身頃）: 最近傍 8 点の素体スキンウェイトを逆二乗距離で補間し上位 4 ボーンに正規化。
  - 素体から 5 cm より遠い頂点（袖の袂・袖口）: 腕の位置（上腕からの |x|）で上腕・前腕に配分。最近傍は腰の表面になり、袖口が腰に貼り付くため。
- 専用 Warp は導入していない。

## パラメータ（作り直し・2 着目）

| 引数 | 既定 | 意味 |
|---|---|---|
| `--surface` | `#F2F4F7` | 羽織の表地（オフ白） |
| `--trim` | `#161B26` | 輪郭（濃紺〜漆黒）：裾・袖口・前合わせ |
| `--lining` | `#DDE1E8` | 裏地 |
| `--kumihimo` | `#A8DDF4` | ラムネ水色の組紐（前の一点） |
| `--hem-drop` | `0.15` | 裾の位置。大きいほど長い（hips から下がる量 m） |
| `--sleeve-drop` | `0.12` | 袖の袂の深さ（m）。大きいほど腕上げで横に張る |
| `--flare` | `0.32` | 身頃の裾の広がり |
| `--stand-deg` | `-55` | 立ち姿の上腕角度（-90 で真下、-55 で腕を少し開く） |

## 再現手順

```powershell
# 1. 素体: Assets\SiroinoWorks\SiroinoSotai\FBX\SiroinoSotai_PC.fbx をローカルに置く（コミットしない）
# 2. 解析値: .image2outfit\...\canonical_body\siroino_anatomical.json（既存）
# 3. Blender 5.2 LTS headless で実行
& "C:\Program Files\Blender Foundation\Blender 5.2\blender.exe" -b --factory-startup `
  -P tools\build_wamodern_haori_shiroino_v5.py -- `
  --out .image2outfit\products\wamodern-gothic-haori-set\haori_shiroino_v5
# 2 着目の例（色・裾だけ変更、型紙は共通）
& "...\blender.exe" -b --factory-startup -P tools\build_wamodern_haori_shiroino_v5.py -- `
  --out .image2outfit\products\wamodern-gothic-haori-set\haori_shiroino_v5_variant2 `
  --surface "#E9EEF4" --trim "#1B2A4A" --hem-drop 0.25
```

出力: `haori_shiroino_v5.fbx`（羽織 + Armature + 組紐。素体は含まない）、`.blend`、`pattern_spec.json`、`metrics_v5.json`、各ポーズのレンダー（`*_stand_*`, `*_armsup_*`, `*_armsup_mid_front`）と magenta QA。

## 検証結果（Blender 5.2.2、既定パラメータ）

`metrics_v5.json` を参照。

- 静止時（T ポーズ）の貫通: 1 頂点（肩の上端 z=1.08 m、sim 後の残留、軽微）。`metrics_v5.json` には含めていない（別計測）
- 立ち姿（上腕 -55°）: 6 mm 超の貫通 24 頂点、最大 1.2 cm
- 腕上げ（上腕 100°）: 6 mm 超の貫通 17 頂点、最大 2.7 cm
- 腕を前に上げた途中（上腕 60°）: 1 頂点、最大 0.7 cm
- 袖の囲い（|x|=0.18/0.25/0.32 で腕を囲む）: 全 6 箇所で合格
- 未割当頂点 0。腕ウェイトが下部身頃に乗る最大値 0.10（腋付近の素体スキン由来）

2 着目（`--surface "#E9EEF4" --trim "#1B2A4A" --hem-drop 0.25`）も同じ型紙で生成でき、貫通は立ち 26 頂点 / 腕上げ 18 頂点（同程度）。

## 目視の評価（正直な所見）

- 立ち姿（正面・背面・斜め）: 袖は腕に沿って下がり、手が見える。身頃は腰の上で止まり、白面と濃紺の縁・右前の合わせが読める。組紐は**まっすぐな棒状**に見え、布の一部として見えない（要改善）。
- 腕上げ（正面・背面・斜め）: 袖は腕と一緒に上がり、体には食い込まない。ただし袖は**硬い板状**で、腕の付け根に布がたまる表現はない。袖の袂が左右に張り出すため「羽」に見えやすい。
- 立ち姿の背面（画面右寄りの肩甲骨の高さ）に黒い小さな影が一つ。布の欠けか陰かは未確認。次の版で確認する。

## 既知の限界・未了

- 袂の深さ 0.21 m（前回試行の既定）は立ち姿で 517 頂点が 5 cm 級で貫通した。`haori_shiroino_v5_sd21_rejected` に証跡を残し、0.12 m に変更。
- 腕上げの袖は布のドレープを表現しない（sim は静止時のみ解く）。
- Unity 取り込み、PC Performance Rank、VRChat private アップロードは**未実施**。VRChat SDK サインインなどオーナー操作が必要。
- `magenta_qa` は身体が布の外から見える割合の参考値で、合否判定には使わない。
