# MISSION — image2outfit

**鏡の前で、自分の表情まで好きになる衣装。**

ブランドデザインを最上位に置き、構想と実証を混同せず、段階別に確かなものだけを残す。

## ブランド価値の核

1. **一目で輪郭を覚えられる**: 襟・袖・裾のどれか一つに、横から見ても伝わる特徴を置く。全身を装飾で埋めない。
2. **顔を主役にする**: 白で面、濃色で輪郭、澄んだ差し色は視線を導く一点。布と金具の反射を分ける（Item199Iter5 のラムネ水色×白×ダークネイビーと色の役割で整合）。
3. **動いたときに選ぶ理由が残る**: 一歩動き、笑って横を向いても形と表情が読める。正面宣材だけ・貫通多発は不採用。

## 4段階の残し方と通過条件

| Stage | 意味 | リポジトリ上の扱い | 次の段階への通過条件 |
|---|---|---|---|
| **0: 構想・原則** | 世界観・設計原則・失敗からの教訓 | `MISSION.md` / `references/products-retrospective.md` に1〜2行で残す | **0→1**: 一文と一着で試せるか |
| **1: 最小の核** | アバター基盤・型・検証契約・pipeline・UI | `src/`, `contracts/`, `config/`, `tools/`, `tests/`, `analytics/` で維持 | **1→2**: ロゴ・説明を伏せて覚えた特徴が言え、動きで強まるか |
| **2: 実物確認済み** | 必須 view/pose・視覚レビュー・Unity/VRChat 実証を通過 | `Assets/GenWorks/<slug>/` で製品として保持（現時点で **0件**） | **2→採用**: 次に着たい場面を挙げられるか |
| **3: 失敗試作・派生物** | Stage 2 未達の旧試作・却下証跡・ベンチマーク出力 | Git から退役・削除（知見のみ Stage 0 へ昇華） | — |

## 現在の正本への入口

- 作業規約: [`AGENTS.md`](AGENTS.md)
- 設計構造: [`ARCHITECTURE.md`](ARCHITECTURE.md)
- 利用入口: [`README.md`](README.md)
- 全23商品の振り返り・採否: [`references/products-retrospective.md`](references/products-retrospective.md)
- 機械可読ポリシー: `config/genworks-handoff-policy.json`, `config/release-policy.json`, `contracts/quality/quality-spec.json`
