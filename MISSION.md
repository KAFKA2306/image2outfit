# MISSION — image2outfit

ブランドデザイン（世界観・美学・シルエット/素材/体験の一貫性・着たくなる理由）を最上位に置き、構想と実証を混同せず、段階別に確かなものだけを残す。

## ブランド価値の核

- **着たくなる理由が先**: 技術的に組めるかではなく、SiroinoSotai で着たときのシルエット、素材の表情、動いたときの見え方、世界観の一貫性を最優先にする。
- **構想と実証の分離**: 良い構想でも、メッシュ品質・貫通・ウェイト・実レンダリング・Unity/VRChat 実証が通らないものは「完成」と呼ばない。
- **最小の核を残す**: 失敗試作の巨大バイナリは残さず、再利用できるアバター基盤・型・検証核・学びだけを正本に結晶化する。

## 4段階の残し方

| Stage | 意味 | リポジトリ上の扱い |
|---|---|---|
| **0: 構想・原則** | 世界観・設計原則・失敗からの教訓 | `MISSION.md` / `references/products-retrospective.md` に1〜2行で残す |
| **1: 最小の核** | アバター基盤・型・検証契約・pipeline・UI | `src/`, `contracts/`, `config/`, `tools/`, `tests/`, `analytics/` で維持 |
| **2: 実物確認済み** | 必須 view/pose・視覚レビュー・Unity/VRChat 実証を通過 | `Assets/GenWorks/<slug>/` で製品として保持（現時点で **0件**） |
| **3: 失敗試作・派生物** | Stage 2 未達の旧試作・却下証跡・ベンチマーク出力 | Git から退役・削除（知見のみ Stage 0 へ昇華） |

## 現在の正本への入口

- 作業規約: [`AGENTS.md`](AGENTS.md)
- 設計構造: [`ARCHITECTURE.md`](ARCHITECTURE.md)
- 利用入口: [`README.md`](README.md)
- 全23商品の振り返り・採否: [`references/products-retrospective.md`](references/products-retrospective.md)
- 機械可読ポリシー: `config/genworks-handoff-policy.json`, `config/release-policy.json`, `contracts/quality/quality-spec.json`
