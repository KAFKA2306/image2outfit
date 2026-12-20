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
