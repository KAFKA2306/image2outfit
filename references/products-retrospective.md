# Products Retrospective (Stage 0 教訓・採否一覧)

全23商品の構想価値・実証結果・採否（2026-12-20 棚卸し時点、`COMPLETE` = 0件）。
参照が現行 `config/avatar-workflow.v1.json` または `tests/` に残る商品は安全のため一時保持し、無参照の `WORKING` 9商品は Stage 3 として退役済み。
非ワークフロー3商品（`haolan-bordeaux-knit-set` / `siroino-arc-latch-cocoon-bomber-set` / `siroino-lilac-lame-fencing-practice-set`）の `Assets/GenWorks/<slug>/` 実体（93ファイル）も無参照確認のうえ追加退役し、基準回帰商品としては `siroino-wide-cargo`（12参照）を位置づける。

> **反例教訓（旧 Item 109 / v40〜v49）**: 体表オフセット＋継ぎ足しガセットの無限パッチを禁止する。構造が崩れたら局所補正を重ねず、型紙・設計思想へ戻って1から組み直す。

| Slug | 状態 | 構想・学び（1行） | 採否・理由 |
|---|---|---|---|
| `haolan-bordeaux-knit-set` | REJECTED | ボルドーニットの質感構想は有効だが検証未達で却下。 | 保持（`tests/` 1件・`tools/` 1件参照） |
| `haolan-cow-hood-knit-set` | WORKING | カウフードのキャッチーさはあるが実証未完了。 | **退役**（avatar-workflow / tests 未参照） |
| `siroino-arc-latch-cocoon-bomber-set` | WORKING | コクーンシルエットとラッチ構造は参照価値あり。 | 保持（`tests/` 1件・`tools/` 1件参照） |
| `siroino-aster-fold-utility-kimono-set` | WORKING | 和装×実用ポケットの構想は良いが Stage 2 未達。 | **退役**（avatar-workflow / tests 未参照） |
| `siroino-bellflower-lantern-trouser-set` | WORKING | ランタンパンツの量感設計は魅力的だが実証未達。 | **退役**（avatar-workflow / tests 未参照） |
| `siroino-blue-happi` | WORKING | 法被の明快なモチーフだが却下証跡が459件に肥大化（済）。 | 保持（avatar-workflow / `tests/` 2件参照） |
| `siroino-cyber-kawaii-large` | WORKING | サイバー×かわいい軸の基準候補。 | 保持（avatar-workflow / `tests/` 4件参照） |
| `siroino-heather-hooded-bodysuit` | WORKING | ボディスーツ密着とフードの干渉検証が教訓。 | 保持（avatar-workflow / `tests/` 3件参照） |
| `siroino-lace-halter-large` | WORKING | レース・ホルターの繊細表現はブランド上の強み。 | 保持（avatar-workflow / `tests/` 1件参照） |
| `siroino-lilac-lame-fencing-practice-set` | REJECTED | プリーツ・エプロン干渉の反復検証（V73等）で貴重な反例を残した。 | 保持（`tests/` 2件参照） |
| `siroino-lily-vapor-yukata` | WORKING | 浴衣の透過・袖ドレープの検証基準。 | 保持（avatar-workflow 参照） |
| `siroino-lumen-atelier-apron` | WORKING | アトリエエプロンの生活感コンセプトは良いが Stage 2 未達。 | **退役**（avatar-workflow / tests 未参照） |
| `siroino-lunar-tech-hoodie` | WORKING | ルナテック系フーディは良いが実証未完了。 | **退役**（avatar-workflow / tests 未参照） |
| `siroino-military-sheer-romper-large` | WORKING | シアー素材×ミリタリー対比の基準。 | 保持（avatar-workflow 参照） |
| `siroino-nocturnal-shrine-maiden-long-hakama-set` | WORKING | 長袴の重厚感コンセプトは良いが Stage 2 未達。 | **退役**（avatar-workflow / tests 未参照） |
| `siroino-nocturne-angel-set` | WORKING | 闇天使系の世界観表現の基準。 | 保持（avatar-workflow / `tests/` 1件参照） |
| `siroino-quiet-arc-panel-dress` | WORKING | 曲線パネルドレスの静謐な美学は良いが Stage 2 未達。 | **退役**（avatar-workflow / tests 未参照） |
| `siroino-sage-breeze-onepiece` | WORKING | 軽やかなワンピース構成は良いが Stage 2 未達。 | **退役**（avatar-workflow / tests 未参照） |
| `siroino-signal-fold-transit-tabard` | WORKING | タバードの機能美コンセプトは良いが Stage 2 未達。 | **退役**（avatar-workflow / tests 未参照） |
| `siroino-tuxedo-halter-dress-large` | WORKING | タキシード×ドレスのフォーマル基準。 | 保持（avatar-workflow / `tests/` 5件参照） |
| `siroino-verdant-ranger-explorer-set` | WORKING | 探検装備のレイヤー構成の基準。 | 保持（avatar-workflow 参照） |
| `siroino-white-ghost-gown` | WORKING | シアーガウンのシルエット基準。 | 保持（avatar-workflow / `tests/` 1件参照） |
| `siroino-wide-cargo` | WORKING | ワイドカーゴの実用シルエットと回帰テスト基準。 | 保持（avatar-workflow / `tests/` 6件参照） |

## Item 287 (`wamodern-gothic-haori-set`) Phase 1/2 教訓

- **骨格位置 vs 解剖学的スライス**: `SiroinoSotai_PC.fbx`（110.73 cm, ヘッドレス, T-pose, `-Y`正面）では、`bone.head_local` は真の解剖学的ランドマークより 5〜8 cm 低い（`Neck` は鎖骨位置で肩を巻き込み 37.63 cm に膨張、`Chest` はアンダーバスト、`Spine` は臍下、`Hips` は骨盤最大幅より上）。衣装サイジングは必ず腕・脚を除外した胴体メッシュの断面スライス＋正射影 PNG オーバーレイで確認する。
- **OpenSew-2 不採用（ライセンス＋不具合）**: GPL-3.0（BOOTH 商用配布リスク）、`CD_Cloth` キャッシュ不一致、レイヤー順逆転（`Trousers over TankTop over Jacket`）、Blender 5.2 API `KeyError`、未適用モディファイアのため退役。
- **Hunyuan3D-2mv 単一メッシュの限界**: 静止画のシルエット・PBR は良好だが、融合シェルは 4 ポーズ変形（`arms_up` のコウモリ翼、`walk` の太腿貫通・袖口崩壊、`crouch` の三角折れ、`twist` の前立て歪み）に耐えない。融合メッシュへのウェイト補正パッチは禁止。
- **素朴な Python 箱・パネル生成の禁止**: 段ボール状の袖・足首の X ねじれを生むため禁止。
- **Stage 1 必須ゲート**: オーナーの VRChat 確認前に、Unity `HumanPoseHandler` 4 ポーズ撮影（`arms_up` / `walk` / `crouch` / `twist`）を通過させること。
- **1 姿勢だけで布を落ち着かせない（v5〜v11 の失敗原因）**: v5〜v9 は T ポーズで固めた袖を腕と一緒に約 155 度回したため板になり、v10〜v11 は体表シェルにしたため布の余りと前開きが消えた。落ち感と腕上げは、同じ型紙を腕角度 -72〜100 度で連続して垂らし、全姿勢に合う rest 形状とウェイトを同時に解いて両立した。上腕の半分だけ回る補助ボーンが脇の折れを作る。
- **Unity 再生での罠**: Modular Avatar の Mesh Settings の bounds はアバター側の Hips（倍率 1）基準。衣装側 Hips（倍率 100）の値をそのまま渡すと 1 cm の箱になり、衣装が画面から消える。バッチ撮影では Animator を `AlwaysAnimate` にしないと PhysBone が脚の動きを受け取らない。`task play:check` が両方を検査する。裾の PhysBone 列は腿の太さより狭い間隔にする（7 列では腿が抜け、11 列で解消）。

### 一次資料に基づく方式役割分担（Item 287 全体最適）

- **`Hunyuan3D-2mv`**（公式 `shape_gen_multiview.py`）: 画像マルチビュー→形状 GLB のみ。身体メッシュ・ボーン入力なし。ラフな意匠確認用であり、VRChat 出荷衣装には不採用。
- **`TERZI`**（`emirhanbilgic/TERZI`, arXiv:2611.38028v1, TRELLIS.2 基盤）: 身体条件付き衣装生成（4D-DRESS 64フレームで貫通 7.6%→1.65% を報告）。「実体メッシュによる条件付けが必須」という原理証明だが、SMPL-X（非商用 Max Planck ライセンス）・DINOv3 規約・リグ未出力・Siroino 未検証のため研究参照のみ（BOOTH 商用本番には不使用）。
- **`GarmentCode`**（MIT, arXiv:2306.03642）: 再利用可能な **2D 型紙** と身体寸法を分離。公式物理シムは専用 Warp フォークが必要だが、最小ドレープ検証には不要。
- **NVIDIA Warp 自作 XPBD**（`tools/haori/`、Apache-2.0、RTX 3060 で約 40 秒）: 平らな型紙を実体 `SiroinoSotai_PC.fbx` に着せる正本ソルバ。Blender 標準 Cloth は v5〜v10 で T ポーズ 1 姿勢しか落ち着かず、発散もしたため退役。
- **全体最適ターゲット**: `Siroino 実体メッシュ ＋ 再利用可能な型紙（将来 Manuka/Shinano/Milltina 展開可能） ＋ 本リグ/独立袖ボーン/PhysBone ＋ sui 0トークン自動4ポーズ検証`。画像 AI はデザイン発想に専念する。
