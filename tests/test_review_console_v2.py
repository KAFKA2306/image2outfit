from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "tools" / "review_console.py"
SPEC = importlib.util.spec_from_file_location("review_console_v2", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class ReviewConsoleTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "repo"
        self.output = self.root / ".image2outfit" / "review-console"
        (self.root / "config").mkdir(parents=True)
        (self.root / "config" / "release-policy.json").write_text(
            json.dumps(
                {
                    "required_views": ["front", "back"],
                    "required_poses": ["arms-up"],
                }
            ),
            encoding="utf-8",
        )
        product = self.root / "Assets" / "GenWorks" / "demo-outfit"
        (product / "Previews" / "Poses").mkdir(parents=True)
        (product / "Evidence").mkdir()
        (product / "Logs").mkdir()
        (product / "Previews" / "front.png").write_bytes(b"front-image")
        (product / "Evidence" / "review.json").write_text("{}", encoding="utf-8")
        (product / "Logs" / "runtime.txt").write_text(
            "missing screenshot", encoding="utf-8"
        )
        expected_review_hash = MODULE.digest(product / "Evidence" / "review.json")
        (product / "ProductManifest.json").write_text(
            json.dumps(
                {
                    "state": "WORKING",
                    "updated_at": "2026-08-04T00:00:00Z",
                    "resume_point": "human review",
                    "candidate_hash": "candidate-abc",
                    "human_review_url": "https://github.com/KAFKA2306/image2outfit/pull/100#pullrequestreview-1",
                    "blockers": [
                        {
                            "severity": "major",
                            "message": "back clipping",
                            "status": "open",
                        },
                        {
                            "severity": "minor",
                            "message": "resolved note",
                            "status": "resolved",
                        },
                    ],
                    "gates": {
                        "fit": {"status": "PASS"},
                        "runtime": {
                            "status": "FAIL",
                            "message": "missing screenshot",
                            "log": "Logs/runtime.txt",
                        },
                    },
                    "evidence": [
                        {
                            "label": "human review",
                            "path": "Evidence/review.json",
                            "status": "PASS",
                            "sha256": expected_review_hash,
                        },
                        {
                            "label": "tampered evidence",
                            "path": "Evidence/review.json",
                            "status": "PASS",
                            "sha256": "wrong-hash",
                        },
                    ],
                }
            ),
            encoding="utf-8",
        )
        report_dir = (
            self.root / ".image2outfit" / "products" / "demo-outfit" / "reports"
        )
        report_dir.mkdir(parents=True)
        (report_dir / "customer-quality.json").write_text(
            json.dumps(
                {
                    "schemaVersion": 2,
                    "candidateManifestSha256": "candidate-quality-sha",
                    "evidence": {
                        "qualitySpec": {
                            "specPath": "contracts/quality/quality-spec.json",
                            "passed": False,
                            "candidateManifestSha256": "candidate-quality-sha",
                            "aspects": {
                                "topology": {
                                    "status": "FAIL",
                                    "metric": {
                                        "name": "invalidTopologyFindingCount",
                                        "value": 2,
                                        "operator": "lte",
                                        "threshold": 0,
                                    },
                                    "recommendedReturnStage": "build-blender",
                                    "evidence": [
                                        {
                                            "kind": "geometry-audit",
                                            "path": "Assets/GenWorks/demo-outfit/Evidence/review.json",
                                            "sha256": expected_review_hash,
                                            "verified": True,
                                            "view": None,
                                            "pose": "neutral",
                                        }
                                    ],
                                }
                            },
                            "visualAppearanceReview": {
                                "status": "PASS",
                                "reviewMethod": "DIRECT_IMAGE_REVIEW",
                                "reviewer": "human:reviewer",
                                "evidence": [],
                            },
                            "defects": [
                                {
                                    "code": "TOPOLOGY_INVALID",
                                    "aspect": "topology",
                                    "recommendedReturnStage": "build-blender",
                                    "reasons": ["non-manifold edge"],
                                }
                            ],
                        }
                    },
                }
            ),
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_completion_projection_is_shared_with_review_console(self) -> None:
        (self.root / "config" / "genworks-handoff-policy.json").write_text(
            json.dumps(
                {
                    "statuses": ["WORKING", "COMPLETE", "REJECTED"],
                    "completionStatus": "COMPLETE",
                    "requiredCompletionGates": ["blender", "visualAppearanceReview"],
                    "outOfScopeGates": ["unityImport"],
                }
            ),
            encoding="utf-8",
        )
        manifest = (
            self.root / "Assets" / "GenWorks" / "demo-outfit" / "ProductManifest.json"
        )
        manifest.write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "productId": "demo-outfit",
                    "productRoot": "Assets/GenWorks/demo-outfit",
                    "status": "WORKING",
                    "completionGates": {
                        "blender": "PASS",
                        "visualAppearanceReview": "FAIL",
                    },
                    "technicalGates": {"unityImport": "PENDING"},
                }
            ),
            encoding="utf-8",
        )

        data = MODULE.build(self.root, self.output)

        record = data["products"][0]
        self.assertEqual(record["state"], "WORKING")
        self.assertEqual(
            record["completion"]["completionBlockers"],
            [{"gate": "visualAppearanceReview", "status": "FAIL"}],
        )
        gates = {gate["name"]: gate for gate in record["gates"]}
        self.assertEqual(gates["visualAppearanceReview"]["status"], "FAIL")
        self.assertEqual(gates["blender"]["status"], "PASS")
        self.assertIn("runtime/release", gates["unityImport"]["detail"])
        messages = [blocker["message"] for blocker in record["blockers"]]
        self.assertIn(
            "required completion gate is FAIL: visualAppearanceReview", messages
        )
        self.assertFalse(any("unityImport" in message for message in messages))

    def test_build_reports_state_blockers_assets_gates_and_hashes(self) -> None:
        data = MODULE.build(self.root, self.output)
        self.assertEqual(data["schema_version"], "review-console.v2")
        self.assertEqual(data["required_views"], ["front", "back"])
        self.assertEqual(data["required_poses"], ["arms-up"])
        self.assertEqual(len(data["products"]), 1)

        record = data["products"][0]
        self.assertEqual(record["slug"], "demo-outfit")
        self.assertEqual(record["state"], "WORKING")
        self.assertEqual(record["blocker_count"], 2)
        self.assertEqual(record["blockers"][0]["severity"], "MAJOR")
        self.assertIn("TOPOLOGY_INVALID", record["blockers"][1]["message"])
        self.assertIn("return build-blender", record["blockers"][1]["message"])
        self.assertEqual(record["resume_point"], "human review")
        self.assertEqual(record["candidate_hash"], "candidate-quality-sha")
        self.assertEqual(
            [asset["status"] for asset in record["assets"]],
            ["PASS", "MISSING", "MISSING"],
        )
        self.assertIsNotNone(record["assets"][0]["sha256"])
        gates = {gate["name"]: gate for gate in record["gates"]}
        self.assertEqual(gates["fit"]["status"], "PASS")
        self.assertEqual(gates["runtime"]["status"], "FAIL")
        self.assertTrue(gates["runtime"]["href"].endswith("Logs/runtime.txt"))
        self.assertEqual(gates["quality:topology"]["status"], "FAIL")
        self.assertIn("build-blender", gates["quality:topology"]["detail"])
        self.assertEqual(gates["quality:visualAppearanceReview"]["status"], "PASS")
        evidence = {item["label"]: item for item in record["evidence"]}
        self.assertEqual(evidence["human review"]["status"], "PASS")
        self.assertEqual(evidence["tampered evidence"]["status"], "HASH_MISMATCH")
        self.assertEqual(evidence["topology:geometry-audit:neutral"]["status"], "PASS")
        self.assertEqual(evidence["QualitySpec release projection"]["status"], "FAIL")

    def test_shortlist_accepts_only_complete_supported_candidate(self) -> None:
        manifest = {
            "state": "COMPLETE",
            "technicalGates": {"visualAppearanceReview": "PASS"},
        }
        license_record = {
            "sourceUrl": "https://example.invalid/license",
            "commercialOutfitAllowed": True,
            "avatarFilesRedistributed": False,
        }
        manifest["customerValueEvidence"] = {
            "purchaseReasons": [
                {
                    "directBuyerReport": True,
                    "sourceUrl": "https://example.invalid/buyer-review",
                    "summary": "Bought for the avatar's everyday streetwear options.",
                    "observedAt": "2026-12-01T00:00:00Z",
                }
            ],
            "wearExperiences": [
                {
                    "directWearerReport": True,
                    "sourceUrl": "https://example.invalid/wear-review",
                    "summary": "Wore it across multiple sessions and kept it equipped.",
                    "observedAt": "2026-12-02T00:00:00Z",
                }
            ],
        }
        assets = [
            MODULE.Asset("view", "front", "PASS", "front.png", "a"),
            MODULE.Asset("view", "back", "PASS", "back.png", "b"),
            MODULE.Asset("pose", "arms-up", "PASS", "arms-up.png", "c"),
        ]

        decision = MODULE.selection_projection(
            manifest, license_record, assets, ["front", "back"], ["arms-up"]
        )

        self.assertEqual(decision["status"], "READY_TO_REVIEW")
        self.assertEqual(decision["sales_evidence"], "NOT_RECORDED")
        self.assertEqual(
            decision["customer_value_evidence"],
            {"purchase_reason": "SUPPORTED", "wear_experience": "SUPPORTED"},
        )
        self.assertIn("release remains a separate gate", decision["next_action"])

    def test_shortlist_rejects_current_visual_failure_reversibly(self) -> None:
        decision = MODULE.selection_projection(
            {"state": "REJECTED", "technicalGates": {"visualAppearanceReview": "FAIL"}},
            {},
            [],
            ["front"],
            ["arms-up"],
        )

        self.assertEqual(decision["status"], "CANDIDATE_OUT")
        self.assertEqual(decision["journey_stage"], "REASSESS")
        self.assertTrue(decision["reversible"])
        self.assertEqual(decision["missing_assets"], ["front", "arms-up"])

    def test_shortlist_holds_when_required_evidence_is_missing(self) -> None:
        decision = MODULE.selection_projection(
            {"state": "COMPLETE", "technicalGates": {"visualAppearanceReview": "PASS"}},
            {
                "sourceUrl": "https://example.invalid/license",
                "commercialOutfitAllowed": True,
            },
            [MODULE.Asset("view", "front", "PASS", "front.png", "a")],
            ["front", "back"],
            ["arms-up"],
        )

        self.assertEqual(decision["status"], "HOLD")
        self.assertEqual(decision["journey_stage"], "PROTOTYPE")
        self.assertEqual(decision["missing_assets"], ["back", "arms-up"])
        self.assertIn("missing", decision["reason"])
        self.assertEqual(decision["sales_evidence"], "NOT_RECORDED")
        self.assertEqual(
            decision["customer_value_evidence"],
            {"purchase_reason": "MISSING", "wear_experience": "MISSING"},
        )

    def test_customer_evidence_addition_and_withdrawal_reassesses_new_candidate(self) -> None:
        manifest = {
            "state": "COMPLETE",
            "technicalGates": {"visualAppearanceReview": "PASS"},
            "popularityMetrics": {"likes": 100000},
            "customerValueEvidence": {
                "purchaseHypotheses": ["Pair photos with a friend may motivate use."],
            },
        }
        license_record = {
            "sourceUrl": "https://example.invalid/license",
            "commercialOutfitAllowed": True,
            "avatarFilesRedistributed": False,
        }
        assets = [
            MODULE.Asset("view", "front", "PASS", "front.png", "a"),
            MODULE.Asset("view", "back", "PASS", "back.png", "b"),
            MODULE.Asset("pose", "arms-up", "PASS", "arms-up.png", "c"),
        ]
        requirements = (manifest, license_record, assets, ["front", "back"], ["arms-up"])

        self.assertEqual(MODULE.selection_projection(*requirements)["status"], "HOLD")
        self.assertEqual(MODULE.selection_projection(*requirements)["journey_stage"], "WEAR_TRIAL")
        self.assertEqual(
            MODULE.selection_projection(*requirements)["customer_value_evidence"],
            {"purchase_reason": "HYPOTHESIS", "wear_experience": "MISSING"},
        )

        manifest["customerValueEvidence"]["wearExperiences"] = [
            {
                "directWearerReport": True,
                "sourceUrl": "https://example.invalid/wear-review",
                "summary": "Reported comfortable repeat wear.",
                "observedAt": "2026-12-02T00:00:00Z",
            }
        ]
        supported = MODULE.selection_projection(*requirements)
        self.assertEqual(supported["status"], "READY_TO_REVIEW")
        self.assertEqual(supported["journey_stage"], "SELECTION")
        self.assertEqual(supported["sales_evidence"], "NOT_RECORDED")
        self.assertEqual(supported["customer_value_evidence"]["purchase_reason"], "HYPOTHESIS")

        manifest["customerValueEvidence"]["wearExperiences"] = []
        withdrawn = MODULE.selection_projection(*requirements)
        self.assertEqual(withdrawn["status"], "HOLD")
        self.assertEqual(withdrawn["journey_stage"], "WEAR_TRIAL")
        self.assertIn("wearer-experience evidence is missing", withdrawn["reason"])

    def test_selection_review_rejects_maker_self_approval_and_stale_version(self) -> None:
        product = self.root / "Assets" / "GenWorks" / "demo-outfit"
        image_hash = MODULE.digest(product / "Previews" / "front.png")
        manifest = {
            "candidateSha256": "a" * 64,
            "selectionReview": {
                "candidateVersionSha256": "a" * 64,
                "maker": "human:maker",
                "reviewer": "HUMAN:MAKER",
                "decision": "APPROVED",
                "reason": "Looks acceptable",
                "nextAction": "Continue review",
                "evidenceImages": [{"path": "Previews/front.png", "sha256": image_hash}],
            },
        }

        self.assertEqual(
            MODULE.selection_review_projection(manifest, product)["status"],
            "SELF_REVIEW_REJECTED",
        )
        manifest["selectionReview"]["reviewer"] = "human:reviewer"
        manifest["selectionReview"]["candidateVersionSha256"] = "b" * 64
        self.assertEqual(
            MODULE.selection_review_projection(manifest, product)["status"], "STALE"
        )

    def test_independent_review_waits_for_owner_and_only_exact_owner_decision_qualifies(self) -> None:
        product = self.root / "Assets" / "GenWorks" / "demo-outfit"
        image_hash = MODULE.digest(product / "Previews" / "front.png")
        version = "a" * 64
        manifest = {
            "state": "COMPLETE",
            "candidateSha256": version,
            "technicalGates": {"visualAppearanceReview": "PASS"},
            "customerValueEvidence": {
                "wearExperiences": [{
                    "directWearerReport": True,
                    "sourceUrl": "https://example.invalid/wear",
                    "summary": "Wore the outfit repeatedly.",
                    "observedAt": "2026-12-12T00:00:00Z",
                }]
            },
            "selectionReview": {
                "candidateVersionSha256": version,
                "maker": "human:maker",
                "reviewer": "human:reviewer",
                "decision": "APPROVED",
                "reason": "Front and pose evidence are clear.",
                "nextAction": "Wait for owner decision.",
                "evidenceImages": [{"path": "Previews/front.png", "sha256": image_hash}],
            },
        }
        license_record = {
            "sourceUrl": "https://example.invalid/license",
            "commercialOutfitAllowed": True,
            "avatarFilesRedistributed": False,
        }
        assets = [
            MODULE.Asset("view", "front", "PASS", "front.png", "a"),
            MODULE.Asset("view", "back", "PASS", "back.png", "b"),
            MODULE.Asset("pose", "arms-up", "PASS", "arms-up.png", "c"),
        ]
        result = MODULE.selection_projection(
            manifest, license_record, assets, ["front", "back"], ["arms-up"], product
        )
        self.assertEqual(result["independent_review"]["status"], "AWAITING_OWNER")
        self.assertFalse(result["sales_candidate_ready"])

        manifest["selectionReview"]["ownerDecision"] = {
            "owner": "human:art-director",
            "decision": "APPROVED",
            "candidateVersionSha256": version,
            "sourceMessageId": "msg_owner_approval",
            "reason": "Reviewed these exact images and approve this version.",
        }
        approved = MODULE.selection_projection(
            manifest, license_record, assets, ["front", "back"], ["arms-up"], product
        )
        self.assertEqual(approved["independent_review"]["status"], "OWNER_APPROVED")
        self.assertTrue(approved["sales_candidate_ready"])

        manifest["candidateSha256"] = "c" * 64
        changed = MODULE.selection_projection(
            manifest, license_record, assets, ["front", "back"], ["arms-up"], product
        )
        self.assertEqual(changed["independent_review"]["status"], "STALE")
        self.assertFalse(changed["sales_candidate_ready"])

    def test_returned_independent_review_carries_next_revision_action(self) -> None:
        product = self.root / "Assets" / "GenWorks" / "demo-outfit"
        version = "d" * 64
        review = {
            "candidateVersionSha256": version,
            "maker": "human:maker",
            "reviewer": "human:reviewer",
            "decision": "RETURNED",
            "reason": "Sleeve intersects raised arm.",
            "nextAction": "Rebuild the armhole and rerender arms-up.",
            "evidenceImages": [{
                "path": "Previews/front.png",
                "sha256": MODULE.digest(product / "Previews" / "front.png"),
            }],
        }
        result = MODULE.selection_review_projection(
            {"candidateSha256": version, "selectionReview": review}, product
        )
        self.assertEqual(result["status"], "RETURNED")
        self.assertEqual(result["next_action"], "Rebuild the armhole and rerender arms-up.")

    def test_html_is_read_only_keyboard_operable_and_has_unique_landmarks(self) -> None:
        MODULE.build(self.root, self.output)
        document = (self.output / "index.html").read_text(encoding="utf-8")

        self.assertEqual(document.count('id="catalog"'), 1)
        self.assertEqual(document.count('id="catalog-grid"'), 1)
        self.assertEqual(document.count('id="product-detail"'), 1)
        self.assertLess(
            document.index('id="catalog-grid"'), document.index('id="product-detail"')
        )
        for marker in (
            "READ ONLY · 3D OUTFIT CATALOG",
            "作品から選ぶ。状態と証拠はあとから確認する。",
            "catalog-card",
            "catalog-image",
            "decision-filter",
            "selection-section",
            "selection-stage",
            "IDEA → WEAR TRIAL → DECISION",
            "購入者の実績は発売後の判断材料です",
            "selection-reason",
            "selection-missing",
            "selection-sales",
            "selection-value",
            "READY_TO_REVIEW",
            "CANDIDATE_OUT",
            "reversible",
            "heroAsset(r)",
            "レンダリング",
            "未解決blocker",
            "release gate",
            "QualitySpec release projection",
            "window.REVIEW_CONSOLE_DATA",
            "new URLSearchParams(location.search)",
            "history.replaceState",
            "scrollIntoView",
            "ArrowLeft",
            "ArrowRight",
            "Escape",
            "min-height:44px",
            "prefers-reduced-motion",
            "読み取り専用",
        ):
            self.assertIn(marker, document)
        for forbidden in (
            "subprocess.run",
            "os.system(",
            "task release",
            "task candidate",
        ):
            self.assertNotIn(forbidden, document)

    def test_falls_back_to_latest_rejected_render_without_changing_product_state(
        self,
    ) -> None:
        product = self.root / "Assets" / "GenWorks" / "demo-outfit"
        for path in (product / "Previews").rglob("*"):
            if path.is_file():
                path.unlink()
        rejected = product / "Evidence" / "Rejected" / "run-2" / "Previews"
        rejected.mkdir(parents=True)
        (rejected / "front.webp").write_bytes(b"rejected-front")
        (rejected / "back.webp").write_bytes(b"rejected-back")
        manifest = json.loads(
            (product / "ProductManifest.json").read_text(encoding="utf-8")
        )
        manifest["technicalGates"] = {"visualAppearanceReview": "FAIL"}
        (product / "ProductManifest.json").write_text(
            json.dumps(manifest), encoding="utf-8"
        )

        data = MODULE.build(self.root, self.output)
        record = data["products"][0]
        self.assertEqual(record["state"], "WORKING")
        assets = {(item["kind"], item["name"]): item for item in record["assets"]}
        self.assertEqual(assets[("view", "front")]["status"], "PASS")
        self.assertTrue(assets[("view", "front")]["href"].endswith("front.webp"))
        gates = {gate["name"]: gate for gate in record["gates"]}
        self.assertEqual(gates["visualAppearanceReview"]["status"], "FAIL")

    def test_malformed_manifest_fails_visibly_instead_of_becoming_empty(self) -> None:
        product = self.root / "Assets" / "GenWorks" / "demo-outfit"
        (product / "ProductManifest.json").write_text("{not json", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "malformed JSON"):
            MODULE.build(self.root, self.output)

    def test_unknown_or_missing_product_state_fails_visibly(self) -> None:
        product = self.root / "Assets" / "GenWorks" / "demo-outfit"
        manifest_path = product / "ProductManifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["state"] = "DONE"
        manifest.pop("status", None)
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unknown or missing product state"):
            MODULE.build(self.root, self.output)

        manifest.pop("state")
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unknown or missing product state"):
            MODULE.build(self.root, self.output)

    def test_malformed_quality_report_fails_visibly(self) -> None:
        report = (
            self.root
            / ".image2outfit"
            / "products"
            / "demo-outfit"
            / "reports"
            / "customer-quality.json"
        )
        report.write_text("[", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "malformed JSON"):
            MODULE.build(self.root, self.output)

    def test_empty_repository_still_generates_valid_console(self) -> None:
        empty_root = Path(self.temp.name) / "empty"
        (empty_root / "config").mkdir(parents=True)
        (empty_root / "config" / "release-policy.json").write_text(
            "{}", encoding="utf-8"
        )
        output = empty_root / ".image2outfit" / "review-console"
        data = MODULE.build(empty_root, output)
        self.assertEqual(data["products"], [])
        self.assertTrue((output / "index.html").is_file())
        self.assertTrue((output / "review-console.json").is_file())


if __name__ == "__main__":
    unittest.main()
