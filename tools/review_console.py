#!/usr/bin/env python3
"""Generate and optionally serve the canonical read-only review console."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import socketserver
import sys
import zipfile
import shutil
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler
from pathlib import Path
from typing import Any, Iterable

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from image2outfit import improvement  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import production_contract  # noqa: E402

STATES = production_contract.LIFECYCLE_STATES
DEFAULT_VIEWS = ("front", "back", "left", "right", "three-quarter")
FEATURED_PRODUCT = "siroino-lilac-lame-fencing-practice-set"
IMAGE_SUFFIXES = (".png", ".webp", ".jpg", ".jpeg")
CANONICAL_ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)
CANONICAL_ZIP_MODE = 0o100644


def load_json(path: Path, default: Any) -> Any:
    """Return `default` only when the file is absent; malformed JSON is a hard failure."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return default
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f"malformed JSON in {path}: {error}") from error


def pick(mapping: Any, *keys: str, default: Any = None) -> Any:
    if not isinstance(mapping, dict):
        return default
    for key in keys:
        value = mapping.get(key)
        if value not in (None, "", [], {}):
            return value
    return default


def as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def digest(path: Path) -> str | None:
    if not path.is_file():
        return None
    value = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def status_text(value: Any) -> str:
    if isinstance(value, bool):
        return "PASS" if value else "FAIL"
    normalized = str(value or "UNKNOWN").strip().upper()
    return {
        "PASSED": "PASS",
        "SUCCESS": "PASS",
        "SUCCEEDED": "PASS",
        "TRUE": "PASS",
        "FAILED": "FAIL",
        "ERROR": "FAIL",
        "FALSE": "FAIL",
    }.get(normalized, normalized)


def relative_href(path: Path, output_dir: Path) -> str:
    return Path(os.path.relpath(path, output_dir)).as_posix()


def console_state(completion: dict[str, Any], manifest: dict[str, Any]) -> str:
    """Lifecycle state from the shared projection.

    Unknown or missing values fail the build. A contradiction between state and
    status stays visible as INVALID; its errors are listed as blockers.
    """
    if completion["lifecycleIssue"] in {"UNKNOWN", "MISSING"}:
        raw = pick(manifest, "state", "status")
        raise ValueError(f"unknown or missing product state: {raw!r}")
    return completion["state"] or "INVALID"


def safe_state(manifest: dict[str, Any], root: Path) -> str:
    return console_state(
        production_contract.completion_projection(manifest, root), manifest
    )


def policy_requirements(policy: dict[str, Any]) -> tuple[list[str], list[str]]:
    minimum_preview = pick(policy, "minimumPreview", "minimum_preview", default={})
    views: Any = pick(
        policy,
        "required_views",
        "views",
        default=pick(
            minimum_preview,
            "requiredViews",
            "required_views",
            default=list(DEFAULT_VIEWS),
        ),
    )
    poses: Any = pick(
        policy,
        "requiredPoses",
        "required_poses",
        "poses",
        default=[],
    )
    if isinstance(views, dict):
        views = pick(views, "required", "names", default=list(DEFAULT_VIEWS))
    if isinstance(poses, dict):
        poses = pick(poses, "required", "names", default=[])
    return [str(item) for item in as_list(views)], [
        str(item) for item in as_list(poses)
    ]


def locate_image(directory: Path, name: str) -> Path | None:
    stems = (name, name.replace("_", "-"), name.replace("-", "_"))
    for stem in stems:
        for suffix in IMAGE_SUFFIXES:
            candidate = directory / f"{stem}{suffix}"
            if candidate.is_file():
                return candidate
    return None


def image_files(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted(
        path
        for path in directory.rglob("*")
        if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
    )


def preview_directory(workspace: Path) -> tuple[Path, str]:
    current = workspace / "Previews"
    if image_files(current):
        return current, "current-preview"

    rejected = workspace / "Evidence" / "Rejected"
    candidates: list[Path] = []
    if rejected.is_dir():
        for preview_root in rejected.glob("*/Previews"):
            if image_files(preview_root):
                candidates.append(preview_root)
    if candidates:
        return sorted(candidates)[-1], "rejected-preview"
    return current, "current-preview"


def open_issue(item: Any) -> bool:
    if not isinstance(item, dict):
        return True
    state = str(pick(item, "state", "status", "resolution", default="open")).lower()
    return state not in {"closed", "resolved", "fixed", "done", "pass", "passed"}


def issue_severity(item: Any) -> str:
    if not isinstance(item, dict):
        return "UNKNOWN"
    return str(pick(item, "severity", "level", "priority", default="UNKNOWN")).upper()


def issue_message(item: Any) -> str:
    if not isinstance(item, dict):
        return str(item)
    return str(
        pick(
            item,
            "message",
            "title",
            "name",
            "reason",
            "description",
            default="未記載",
        )
    )


@dataclass(frozen=True)
class Asset:
    kind: str
    name: str
    status: str
    href: str | None
    sha256: str | None


@dataclass(frozen=True)
class Gate:
    name: str
    status: str
    detail: str
    href: str | None


@dataclass(frozen=True)
class Evidence:
    label: str
    status: str
    href: str | None
    sha256: str | None


@dataclass(frozen=True)
class Product:
    slug: str
    state: str
    updated_at: str
    blocker_count: int
    blockers: list[dict[str, str]]
    resume_point: str
    candidate_hash: str
    human_review_url: str
    manifest_href: str
    assets: list[Asset]
    gates: list[Gate]
    evidence: list[Evidence]
    downloads: list[dict[str, Any]] = field(default_factory=list)
    completion: dict[str, Any] = field(default_factory=dict)
    mesh_source_sha256: str | None = None
    mesh_source_availability: str | None = None
    mesh_uv_status: str | None = None
    mesh_report_href: str | None = None
    mesh_report_sha256: str | None = None
    selection: dict[str, Any] = field(default_factory=dict)


def selection_projection(
    manifest: dict[str, Any],
    license_record: dict[str, Any],
    assets: list[Asset],
    required_views: list[str],
    required_poses: list[str],
    workspace: Path | None = None,
) -> dict[str, Any]:
    """Derive a reversible shortlist decision from canonical state and evidence."""
    state = str(pick(manifest, "state", "status", default="UNKNOWN")).upper()
    gates = pick(manifest, "technicalGates", "gates", default={})
    completion = pick(manifest, "completionGates", default={})
    visual = status_text(
        pick(gates, "visualAppearanceReview", default=pick(completion, "visualAppearanceReview"))
    )
    asset_status = {(asset.kind, asset.name): asset.status for asset in assets}
    missing_assets = [
        name
        for name in required_views
        if asset_status.get(("view", name)) != "PASS"
    ] + [
        name
        for name in required_poses
        if asset_status.get(("pose", name)) != "PASS"
    ]
    rights_ok = (
        license_record.get("commercialOutfitAllowed") is True
        and bool(license_record.get("sourceUrl"))
        and license_record.get("verifiedRights") is not False
        and license_record.get("avatarFilesRedistributed") is not True
    )
    customer_value = manifest.get("customerValueEvidence", {})
    purchase_reasons = [
        item
        for item in as_list(customer_value.get("purchaseReasons"))
        if isinstance(item, dict)
        and item.get("directBuyerReport") is True
        and str(item.get("sourceUrl", "")).startswith(("https://", "http://"))
        and bool(str(item.get("summary", "")).strip())
        and bool(str(item.get("observedAt", "")).strip())
    ] if isinstance(customer_value, dict) else []
    wear_experiences = [
        item
        for item in as_list(customer_value.get("wearExperiences"))
        if isinstance(item, dict)
        and item.get("directWearerReport") is True
        and str(item.get("sourceUrl", "")).startswith(("https://", "http://"))
        and bool(str(item.get("summary", "")).strip())
        and bool(str(item.get("observedAt", "")).strip())
    ] if isinstance(customer_value, dict) else []
    value_evidence = {
        "purchase_reason": (
            "SUPPORTED"
            if purchase_reasons
            else "HYPOTHESIS"
            if isinstance(customer_value, dict)
            and bool(as_list(customer_value.get("purchaseHypotheses")))
            else "MISSING"
        ),
        "wear_experience": "SUPPORTED" if wear_experiences else "MISSING",
    }
    independent_review = selection_review_projection(manifest, workspace)
    journey_stage = "IDEA"
    reasons: list[str] = []
    if state == "REJECTED" or visual == "FAIL":
        return {
            "status": "CANDIDATE_OUT",
            "journey_stage": "REASSESS",
            "reversible": True,
            "reason": "Current manifest records a rejected state or visual failure.",
            "next_action": "Correct the recorded defect and reassess the same candidate.",
            "missing_assets": missing_assets,
            "commercial_rights_supported": rights_ok,
            "sales_evidence": "NOT_RECORDED",
            "customer_value_evidence": value_evidence,
            "independent_review": independent_review,
            "sales_candidate_ready": False,
        }
    if state != "COMPLETE":
        reasons.append(f"product state is {state}, not COMPLETE")
    if visual != "PASS":
        reasons.append(f"visual review is {visual}")
    if missing_assets:
        reasons.append("required current preview or pose evidence is missing")
    if not rights_ok:
        reasons.append("commercial rights are not supported by the license record")
    if not wear_experiences:
        reasons.append("direct wearer-experience evidence is missing")
    if state != "COMPLETE" or visual != "PASS" or missing_assets or not rights_ok:
        journey_stage = "PROTOTYPE"
    elif not wear_experiences:
        journey_stage = "WEAR_TRIAL"
    else:
        journey_stage = "SELECTION"
    ready = not reasons
    return {
        "status": "READY_TO_REVIEW" if ready else "HOLD",
        "journey_stage": journey_stage,
        "reversible": True,
        "reason": "All preliminary shortlist conditions are present." if ready else "; ".join(reasons),
        "next_action": "Human customer and price review; release remains a separate gate." if ready else "Resolve the listed evidence or quality gaps, then reassess.",
        "missing_assets": missing_assets,
        "commercial_rights_supported": rights_ok,
        "sales_evidence": "NOT_RECORDED",
        "customer_value_evidence": value_evidence,
        "independent_review": independent_review,
        "sales_candidate_ready": ready and independent_review["status"] == "OWNER_APPROVED",
    }


def selection_review_projection(
    manifest: dict[str, Any], workspace: Path | None
) -> dict[str, Any]:
    """Validate separate maker/reviewer and owner approval against one exact candidate version."""
    record = pick(manifest, "selectionReview", "selection_review", default={})
    if not isinstance(record, dict) or not record:
        return {"status": "PENDING", "reason": "Independent review is not recorded.", "next_action": "Record a separate reviewer, exact candidate hash, and evidence images."}
    candidate = pick(manifest, "candidate", "candidate_manifest", default={})
    version = pick(
        candidate,
        "sha256",
        "hash",
        "candidateSha256",
        default=pick(manifest, "candidateSha256", "candidate_hash"),
    )
    if not isinstance(version, str) or re.fullmatch(r"[0-9a-fA-F]{64}", version) is None:
        return {"status": "PENDING", "reason": "Current candidate version has no SHA-256.", "next_action": "Build and record the candidate version hash before review."}
    reviewed_version = pick(record, "candidateVersionSha256", "candidate_version_sha256")
    if reviewed_version != version:
        return {"status": "STALE", "reason": "Review targets another candidate version.", "next_action": "Review the current candidate version and its current images."}
    maker = str(pick(record, "maker", "producer", default="")).strip()
    reviewer = str(pick(record, "reviewer", default="")).strip()
    decision = str(pick(record, "decision", default="")).strip().upper()
    reason = str(pick(record, "reason", "decisionReason", default="")).strip()
    next_action = str(pick(record, "nextAction", "nextRevision", default="")).strip()
    if not maker or not reviewer:
        return {"status": "PENDING", "maker": maker, "reviewer": reviewer, "reason": "Maker and independent reviewer are required.", "next_action": "Record both responsible people."}
    if maker.casefold() == reviewer.casefold():
        return {"status": "SELF_REVIEW_REJECTED", "maker": maker, "reviewer": reviewer, "reason": "The maker cannot approve their own candidate.", "next_action": "Request a decision from a different reviewer."}
    evidence_rows = pick(record, "evidenceImages", "evidence", default=[])
    valid_images: list[dict[str, str]] = []
    evidence_error = "Review must bind at least one current image by path and SHA-256."
    if workspace is not None and isinstance(evidence_rows, list):
        for row in evidence_rows:
            if not isinstance(row, dict):
                continue
            relative = pick(row, "path", "relativePath")
            claimed_hash = pick(row, "sha256", "hash")
            if not isinstance(relative, str) or not isinstance(claimed_hash, str):
                continue
            target = (workspace / relative).resolve()
            if workspace.resolve() not in target.parents or target.suffix.lower() not in IMAGE_SUFFIXES:
                evidence_error = "Review evidence must be an image inside the product workspace."
                continue
            actual_hash = digest(target)
            if actual_hash != claimed_hash:
                evidence_error = "Review image is missing or its SHA-256 changed."
                continue
            valid_images.append({"path": target.relative_to(workspace.resolve()).as_posix(), "sha256": actual_hash})
    if not valid_images:
        return {"status": "PENDING", "maker": maker, "reviewer": reviewer, "candidate_version_sha256": version, "reason": evidence_error, "next_action": "Attach and hash the current front/pose review image."}
    if decision not in {"APPROVED", "RETURNED"} or not reason or not next_action:
        return {"status": "PENDING", "maker": maker, "reviewer": reviewer, "candidate_version_sha256": version, "evidence_images": valid_images, "reason": "A decision, reason, and next revision action are required.", "next_action": "Complete the independent review record."}
    if decision == "RETURNED":
        return {"status": "RETURNED", "maker": maker, "reviewer": reviewer, "candidate_version_sha256": version, "evidence_images": valid_images, "reason": reason, "next_action": next_action}
    owner = pick(record, "ownerDecision", "owner_decision", default={})
    if not isinstance(owner, dict) or not owner:
        return {"status": "AWAITING_OWNER", "maker": maker, "reviewer": reviewer, "candidate_version_sha256": version, "evidence_images": valid_images, "reason": reason, "next_action": "Await the product owner's explicit decision; this review does not create a candidate."}
    owner_id = str(pick(owner, "owner", "ownerId", default="")).strip()
    owner_decision = str(pick(owner, "decision", default="")).strip().upper()
    owner_version = pick(owner, "candidateVersionSha256", "candidate_version_sha256")
    source_message = str(pick(owner, "sourceMessageId", "source_message_id", default="")).strip()
    owner_reason = str(pick(owner, "reason", default="")).strip()
    if owner_version != version:
        return {"status": "STALE_OWNER_DECISION", "maker": maker, "reviewer": reviewer, "candidate_version_sha256": version, "evidence_images": valid_images, "reason": "Owner decision targets another candidate version.", "next_action": "Request a new owner decision for the current version."}
    if not owner_id or owner_id.casefold() in {maker.casefold(), reviewer.casefold()} or not source_message or not owner_reason:
        return {"status": "PENDING_OWNER", "maker": maker, "reviewer": reviewer, "candidate_version_sha256": version, "evidence_images": valid_images, "reason": "Owner identity, source message, and reason are required and must be independent.", "next_action": "Record the owner's explicit message and version-bound decision."}
    if owner_decision == "RETURNED":
        return {"status": "RETURNED_BY_OWNER", "maker": maker, "reviewer": reviewer, "candidate_version_sha256": version, "evidence_images": valid_images, "reason": owner_reason, "next_action": str(pick(owner, "nextAction", "nextRevision", default=next_action))}
    if owner_decision != "APPROVED":
        return {"status": "PENDING_OWNER", "maker": maker, "reviewer": reviewer, "candidate_version_sha256": version, "evidence_images": valid_images, "reason": "Owner has not explicitly approved this candidate version.", "next_action": "Await owner approval or return instructions."}
    return {"status": "OWNER_APPROVED", "maker": maker, "reviewer": reviewer, "owner": owner_id, "source_message_id": source_message, "candidate_version_sha256": version, "evidence_images": valid_images, "reason": owner_reason, "next_action": next_action}


def parse_gate_rows(
    manifest: dict[str, Any], workspace: Path, output_dir: Path
) -> list[Gate]:
    raw: Any = pick(
        manifest,
        "technicalGates",
        "gates",
        "gate_results",
        "checks",
        "validation",
        default=[],
    )
    if isinstance(raw, dict):
        raw = [
            {"name": name, **(value if isinstance(value, dict) else {"status": value})}
            for name, value in raw.items()
        ]
    result: list[Gate] = []
    for index, item in enumerate(as_list(raw), start=1):
        if isinstance(item, dict):
            name = str(pick(item, "name", "gate", "check", default=f"gate-{index}"))
            status = status_text(pick(item, "status", "result", "state", "passed"))
            detail = str(pick(item, "message", "reason", "detail", default=""))
            raw_path = pick(item, "path", "file", "log")
        else:
            name, status, detail, raw_path = (
                f"gate-{index}",
                status_text(item),
                "",
                None,
            )
        href = None
        if raw_path:
            target = workspace / str(raw_path)
            href = relative_href(target, output_dir) if target.exists() else None
        result.append(Gate(name=name, status=status, detail=detail, href=href))
    return result


def parse_evidence_rows(
    manifest: dict[str, Any], workspace: Path, output_dir: Path
) -> list[Evidence]:
    raw = as_list(
        pick(manifest, "evidence", "artifacts", "proof", "review_evidence", default=[])
    )
    result: list[Evidence] = []
    for index, item in enumerate(raw, start=1):
        if isinstance(item, dict):
            label = str(
                pick(
                    item, "label", "title", "name", "type", default=f"evidence-{index}"
                )
            )
            status = status_text(pick(item, "status", "state", "result"))
            raw_target = pick(item, "url", "href", "path", "file")
            expected_hash = pick(item, "sha256", "hash")
        else:
            label, status, raw_target, expected_hash = (
                f"evidence-{index}",
                "UNKNOWN",
                item,
                None,
            )
        href = None
        actual_hash = None
        if raw_target:
            text = str(raw_target)
            if text.startswith(("https://", "http://")):
                href = text
            else:
                target = workspace / text
                if target.exists():
                    href = relative_href(target, output_dir)
                    actual_hash = digest(target)
        if expected_hash and actual_hash and str(expected_hash) != actual_hash:
            status = "HASH_MISMATCH"
        result.append(
            Evidence(
                label=label,
                status=status,
                href=href,
                sha256=actual_hash or str(expected_hash or "") or None,
            )
        )
    return result


def parse_quality_projection(
    root: Path, slug: str, output_dir: Path
) -> tuple[list[dict[str, str]], list[Gate], list[Evidence], str | None]:
    report_path = (
        root / ".image2outfit" / "products" / slug / "reports" / "customer-quality.json"
    )
    document = load_json(report_path, {})
    evidence_root = document.get("evidence") if isinstance(document, dict) else None
    quality = (
        evidence_root.get("qualitySpec") if isinstance(evidence_root, dict) else None
    )
    if not isinstance(quality, dict):
        return [], [], [], None

    report_href = (
        relative_href(report_path, output_dir) if report_path.is_file() else None
    )
    blockers: list[dict[str, str]] = []
    for defect in as_list(quality.get("defects")):
        if not isinstance(defect, dict):
            continue
        reasons = "; ".join(str(item) for item in as_list(defect.get("reasons")))
        message = " · ".join(
            value
            for value in (
                str(defect.get("code") or "QUALITY_DEFECT"),
                str(defect.get("aspect") or "unknown-aspect"),
                reasons,
                f"return {defect.get('recommendedReturnStage')}"
                if defect.get("recommendedReturnStage")
                else "",
            )
            if value
        )
        blockers.append({"severity": "QUALITY", "message": message})

    gates: list[Gate] = []
    aspects = quality.get("aspects")
    if isinstance(aspects, dict):
        for aspect_id, row in aspects.items():
            if not isinstance(row, dict):
                continue
            detail: list[str] = []
            metric = row.get("metric")
            if isinstance(metric, dict):
                detail.append(
                    f"{metric.get('name')}={metric.get('value')} "
                    f"{metric.get('operator')} {metric.get('threshold')}"
                )
            if row.get("recommendedReturnStage"):
                detail.append(f"return {row['recommendedReturnStage']}")
            gates.append(
                Gate(
                    name=f"quality:{aspect_id}",
                    status=status_text(row.get("status")),
                    detail="; ".join(detail),
                    href=report_href,
                )
            )
    visual = quality.get("visualAppearanceReview")
    if isinstance(visual, dict):
        gates.append(
            Gate(
                name="quality:visualAppearanceReview",
                status=status_text(visual.get("status")),
                detail="; ".join(
                    value
                    for value in (
                        str(visual.get("reviewMethod") or ""),
                        str(visual.get("reviewer") or ""),
                    )
                    if value
                ),
                href=report_href,
            )
        )

    projected: list[Evidence] = []
    seen: set[tuple[str, str]] = set()
    sources: list[tuple[str, dict[str, Any]]] = []
    if isinstance(aspects, dict):
        sources.extend(
            (str(name), row) for name, row in aspects.items() if isinstance(row, dict)
        )
    if isinstance(visual, dict):
        sources.append(("visualAppearanceReview", visual))
    for aspect_id, row in sources:
        for item in as_list(row.get("evidence")):
            if not isinstance(item, dict):
                continue
            path_text = str(item.get("path") or "")
            kind = str(item.get("kind") or "evidence")
            key = (path_text, kind)
            if key in seen:
                continue
            seen.add(key)
            target = root / path_text if path_text else None
            actual_hash = digest(target) if target is not None else None
            expected_hash = str(item.get("sha256") or "") or None
            status = (
                "PASS"
                if item.get("verified") is True and actual_hash == expected_hash
                else "MISSING"
            )
            if actual_hash and expected_hash and actual_hash != expected_hash:
                status = "HASH_MISMATCH"
            qualifier = item.get("view") or item.get("pose") or Path(path_text).name
            projected.append(
                Evidence(
                    label=f"{aspect_id}:{kind}:{qualifier}",
                    status=status,
                    href=(
                        relative_href(target, output_dir)
                        if target is not None and target.is_file()
                        else None
                    ),
                    sha256=actual_hash or expected_hash,
                )
            )
    if report_path.is_file():
        projected.append(
            Evidence(
                label="QualitySpec release projection",
                status="PASS" if quality.get("passed") is True else "FAIL",
                href=report_href,
                sha256=digest(report_path),
            )
        )
    candidate_hash = pick(
        document,
        "candidateManifestSha256",
        default=quality.get("candidateManifestSha256"),
    )
    return blockers, gates, projected, str(candidate_hash) if candidate_hash else None


def parse_improvement_projection(
    root: Path, slug: str, output_dir: Path
) -> tuple[list[dict[str, str]], list[Gate], list[Evidence], str | None]:
    projection = improvement.review_projection(root, slug)
    if projection["status"] == "NOT_RUN" and projection["iterationCount"] == 0:
        return [], [], [], None
    next_action = str(projection.get("nextAction") or "NOT_RUN")
    capability = str(projection.get("missingCapability") or "unknown")
    selected = str(projection.get("selectedMethod") or "none")
    blockers: list[dict[str, str]] = []
    if next_action not in {"NONE", "NOT_RUN"}:
        blockers.append(
            {
                "severity": "IMPROVEMENT",
                "message": f"{capability} · {next_action}"
                + (f" · {selected}" if selected != "none" else ""),
            }
        )
    gates = [
        Gate(
            name="improvement:next-action",
            status="PASS" if next_action in {"NONE", "NOT_RUN"} else "PENDING",
            detail=f"{capability}; selected={selected}",
            href=None,
        )
    ]
    if projection.get("lastDecision"):
        last = str(projection["lastDecision"])
        gates.append(
            Gate(
                name="improvement:last-decision",
                status="PASS" if last == "ADOPT" else last,
                detail=f"iterations={projection['iterationCount']}",
                href=None,
            )
        )
    evidence: list[Evidence] = []
    for label, path_text in (
        ("Improvement plan", projection.get("planPath")),
        ("Improvement iteration", projection.get("lastRecord")),
    ):
        if not path_text:
            continue
        relative = Path(str(path_text))
        if relative.is_absolute() or any(
            part in {".image2outfit", "Assets/_Local"}
            for part in relative.parts
        ):
            continue
        target = (root / relative).resolve()
        workspace_root = (root / "Assets" / "GenWorks" / slug).resolve()
        if workspace_root not in target.parents:
            continue
        if not target.is_file():
            continue
        try:
            content = target.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        if ".image2outfit" in content or "Assets/_Local" in content:
            continue
        evidence.append(
            Evidence(
                label=label,
                status="PASS",
                href=relative_href(target, output_dir),
                sha256=digest(target),
            )
        )
    resume = next_action if next_action not in {"NONE", "NOT_RUN"} else None
    return blockers, gates, evidence, resume


def collect_downloads(root, workspace, output_dir, manifest, assets):
    """Images are public previews; outfit distribution requires the release owner's receipt."""
    downloads = []
    images = [a for a in assets if a.href and a.sha256]
    if images:
        fingerprint = hashlib.sha256(
            json.dumps([(a.kind, a.name, a.sha256) for a in images]).encode()
        ).hexdigest()
        archive = (
            output_dir / "downloads" / workspace.name / f"images-{fingerprint[:16]}.zip"
        )
        archive.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(
            archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
        ) as bundle:

            def write_member(name: str, content: bytes) -> None:
                info = zipfile.ZipInfo(name, date_time=CANONICAL_ZIP_TIMESTAMP)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.create_system = 3
                info.external_attr = CANONICAL_ZIP_MODE << 16
                bundle.writestr(
                    info,
                    content,
                    compress_type=zipfile.ZIP_DEFLATED,
                    compresslevel=9,
                )

            write_member(
                "README.txt",
                (
                    "Render images only; no usable VRChat outfit or fit/runtime approval.\n"
                    + workspace.name
                    + "\n"
                ).encode("utf-8"),
            )
            for i, asset in enumerate(images):
                source = (output_dir / asset.href).resolve()
                if workspace.resolve() not in source.parents:
                    raise ValueError("Render download escapes the product workspace")
                write_member(
                    f"{i:02d}-{asset.kind}-{Path(asset.name).stem}{source.suffix}",
                    source.read_bytes(),
                )
            write_member(
                "images.json",
                json.dumps([asdict(a) for a in images], indent=2).encode("utf-8"),
            )
        downloads.append(
            {
                "kind": "images",
                "label": "画像セットを保存",
                "href": relative_href(archive, output_dir),
                "sha256": digest(archive),
            }
        )
    job = load_json(root / "config" / "products" / workspace.name / "job.json", {})
    if manifest.get("releaseReadiness", {}).get("status") in {
        "READY",
        "RELEASABLE",
        "RELEASED",
    } and all(
        job.get(k) for k in ("releaseDir", "artifactDir", "candidateDir", "adapterId")
    ):

        def contained(value):
            path = (root / value).resolve()
            if root not in path.parents:
                raise ValueError("Release download escapes repository")
            return path

        release = contained(job["releaseDir"])
        receipt = contained(job["artifactDir"]) / "audit.json"
        candidate = contained(job["candidateDir"]) / "candidate-manifest.json"
        if receipt.is_file() and candidate.is_file():
            from release_orchestrator import validate_go_release_pair

            errors = validate_go_release_pair(
                release=release,
                receipt_path=receipt,
                job_id=workspace.name,
                adapter_id=job["adapterId"],
                candidate_hash=digest(candidate),
            )
            if not errors:
                source = release / f"{workspace.name}.zip"
                archive = (
                    output_dir
                    / "downloads"
                    / workspace.name
                    / f"outfit-{digest(source)[:16]}.zip"
                )
                archive.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, archive)
                downloads.append(
                    {
                        "kind": "outfit",
                        "label": "衣装パッケージを保存",
                        "href": relative_href(archive, output_dir),
                        "sha256": digest(archive),
                    }
                )
    return downloads


def collect_product(
    root: Path,
    workspace: Path,
    output_dir: Path,
    required_views: list[str],
    required_poses: list[str],
) -> Product:
    manifest_path = workspace / "ProductManifest.json"
    manifest: dict[str, Any] = load_json(manifest_path, {})
    completion = production_contract.completion_projection(manifest, root)
    completion_gates = [
        Gate(
            name=item["gate"],
            status=item["status"],
            detail="required completion gate",
            href=None,
        )
        for item in completion["completionGates"]
    ]
    runtime_gates = [
        Gate(
            name=item["gate"],
            status=item["status"],
            detail="runtime/release gate: outside repository completion, not a completion blocker",
            href=None,
        )
        for item in completion["runtimeGates"]
    ]
    projected_names = {gate.name for gate in (*completion_gates, *runtime_gates)}
    blockers = [
        {
            "severity": "COMPLETION",
            "message": f"required completion gate is {item['status']}: {item['gate']}",
        }
        for item in completion["completionBlockers"]
    ] + [{"severity": "INVALID", "message": error} for error in completion["errors"]]
    blockers.extend(
        {"severity": issue_severity(item), "message": issue_message(item)}
        for item in as_list(
            pick(manifest, "blockers", "defects", "issues", "findings", default=[])
        )
        if open_issue(item)
    )
    quality_blockers, quality_gates, quality_evidence, quality_hash = (
        parse_quality_projection(root, workspace.name, output_dir)
    )
    (
        improvement_blockers,
        improvement_gates,
        improvement_evidence,
        improvement_resume,
    ) = parse_improvement_projection(root, workspace.name, output_dir)
    blockers.extend(quality_blockers)
    blockers.extend(improvement_blockers)

    assets: list[Asset] = []
    previews, preview_origin = preview_directory(workspace)
    selected: set[Path] = set()
    for kind, directory, names in (
        ("view", previews, required_views),
        ("pose", previews / "Poses", required_poses),
    ):
        for name in names:
            target = locate_image(directory, name)
            if target:
                selected.add(target.resolve())
            assets.append(
                Asset(
                    kind=kind,
                    name=name,
                    status="PASS" if target else "MISSING",
                    href=relative_href(target, output_dir) if target else None,
                    sha256=digest(target) if target else None,
                )
            )

    for target in image_files(previews):
        if target.resolve() in selected:
            continue
        assets.append(
            Asset(
                kind=preview_origin,
                name=target.relative_to(previews).as_posix(),
                status="PASS",
                href=relative_href(target, output_dir),
                sha256=digest(target),
            )
        )

    mesh_source_sha256 = None
    mesh_source_availability = None
    mesh_uv_status = None
    mesh_report_href = None
    mesh_report_sha256 = None
    mesh_report = workspace / "Previews/Mesh/mesh-showcase.json"
    if mesh_report.is_file():
        mesh = load_json(mesh_report, {})
        source_path = mesh.get("sourcePath")
        source = (root / source_path).resolve() if isinstance(source_path, str) else None
        source_file_matches = bool(
            source is not None
            and root in source.parents
            and source.is_file()
            and digest(source) == mesh.get("sourceSha256")
        )
        local_source_hash_bound = (
            source is None
            and mesh.get("sourceAvailability") == "LOCAL_ONLY_NOT_DISTRIBUTED"
            and isinstance(mesh.get("sourceSha256"), str)
            and re.fullmatch(r"[0-9a-f]{64}", mesh["sourceSha256"]) is not None
        )
        if source_file_matches or local_source_hash_bound:
            mesh_source_sha256 = mesh["sourceSha256"]
            mesh_source_availability = mesh["sourceAvailability"]
            mesh_uv_status = mesh.get("uvStatus")
            mesh_report_href = relative_href(mesh_report, output_dir)
            mesh_report_sha256 = digest(mesh_report)
            for record in mesh.get("records", []):
                target = (root / record["path"]).resolve()
                if workspace.resolve() not in target.parents or target.suffix != ".svg":
                    raise ValueError("Mesh showcase image escapes product workspace")
                if digest(target) != record["sha256"]:
                    raise ValueError("Mesh showcase diagram hash mismatch")
                assets.append(
                    Asset(
                        kind="mesh",
                        name=record["name"],
                        status="UNVERIFIED",
                        href=relative_href(target, output_dir),
                        sha256=digest(target),
                    )
                )

    license_record = load_json(
        root / "config" / "products" / workspace.name / "license.json", {}
    )
    selection = selection_projection(
        manifest, license_record, assets, required_views, required_poses, workspace
    )
    candidate = pick(manifest, "candidate", "candidate_manifest", default={})
    review = pick(manifest, "human_review", "review", default={})
    updated_at = pick(manifest, "updated_at", "last_updated", "generated_at")
    if not updated_at and manifest_path.exists():
        updated_at = datetime.fromtimestamp(
            manifest_path.stat().st_mtime, timezone.utc
        ).isoformat()
    manifest_hash = str(
        pick(
            candidate,
            "sha256",
            "hash",
            "candidate_hash",
            default=pick(manifest, "candidate_hash", default="UNKNOWN"),
        )
    )
    manifest_resume = str(
        pick(
            manifest,
            "resume_point",
            "restart_from",
            "next_action",
            "resume_from",
            default="未登録",
        )
    )
    return Product(
        slug=workspace.name,
        downloads=collect_downloads(root, workspace, output_dir, manifest, assets),
        completion=completion,
        state=console_state(completion, manifest),
        updated_at=str(updated_at or "UNKNOWN"),
        blocker_count=len(blockers),
        blockers=blockers,
        resume_point=improvement_resume or manifest_resume,
        candidate_hash=quality_hash or manifest_hash,
        human_review_url=str(
            pick(
                review,
                "url",
                "pr_review_url",
                "review_url",
                default=pick(manifest, "human_review_url", default=""),
            )
        ),
        manifest_href=relative_href(manifest_path, output_dir),
        assets=assets,
        gates=[
            *completion_gates,
            *runtime_gates,
            *(
                gate
                for gate in parse_gate_rows(manifest, workspace, output_dir)
                if gate.name not in projected_names
            ),
            *quality_gates,
            *improvement_gates,
        ],
        evidence=[
            *parse_evidence_rows(manifest, workspace, output_dir),
            *quality_evidence,
            *improvement_evidence,
            *(
                [
                    Evidence(
                        label="Mesh source and diagram hashes",
                        status="UNVERIFIED",
                        href=mesh_report_href,
                        sha256=mesh_report_sha256,
                    )
                ]
                if mesh_report_href and mesh_report_sha256
                else []
            ),
        ],
        mesh_source_sha256=mesh_source_sha256,
        mesh_source_availability=mesh_source_availability,
        mesh_uv_status=mesh_uv_status,
        mesh_report_href=mesh_report_href,
        mesh_report_sha256=mesh_report_sha256,
        selection=selection,
    )


STYLE = """
 :root{--bg:#f4f7fb;--surface:#fff;--surface-2:#eef3f8;--ink:#111827;--muted:#667085;--line:#d9e1ea;--accent:#1677a8;--accent-soft:#e7f5fb;--danger:#a43b3b;font-family:Inter,'Noto Sans JP',system-ui,sans-serif}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);line-height:1.55}a{color:var(--accent)}button,input,select{font:inherit;min-height:44px}button{cursor:pointer}header,main,footer{width:min(1240px,calc(100% - 24px));margin:auto}header{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:16px 0}nav{display:flex;gap:12px;flex-wrap:wrap}.hero,.controls,.product-detail,.journey{border:1px solid var(--line);border-radius:14px;background:var(--surface)}.hero{padding:clamp(24px,5vw,54px);margin-bottom:14px}.hero-kicker{font-size:.78rem;font-weight:800;letter-spacing:.12em;color:var(--accent)}.hero h1{font-size:clamp(2rem,5vw,4rem);line-height:1.05;max-width:820px;margin:.25em 0}.hero p{max-width:720px;color:var(--muted)}.journey{padding:18px;margin:14px 0}.journey ol{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;padding-left:24px}.journey li{padding:10px;background:var(--surface-2);border-radius:9px}.journey p{margin:.3em 0 0;color:var(--muted)}.controls{display:grid;grid-template-columns:2fr 1fr 1fr 1fr auto;gap:10px;padding:12px}.catalog-heading{display:flex;justify-content:space-between;align-items:end;gap:10px;margin:24px 0 10px}.catalog-heading h2{margin:0}.catalog-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}.catalog-card{padding:0;border:1px solid var(--line);border-radius:14px;overflow:hidden;background:var(--surface);color:var(--ink);text-align:left;box-shadow:0 6px 24px rgba(15,23,42,.04)}.catalog-card:hover,.catalog-card:focus-visible{border-color:var(--accent);outline:3px solid var(--accent-soft)}.catalog-image,.catalog-placeholder{display:block;width:100%;aspect-ratio:4/5;background:var(--surface-2)}.catalog-image{object-fit:contain}.catalog-placeholder{display:grid;place-items:center;color:var(--muted)}.catalog-copy{display:grid;gap:4px;padding:12px}.catalog-copy strong{font-size:1rem;overflow-wrap:anywhere}.catalog-meta{display:flex;justify-content:space-between;gap:8px;color:var(--muted);font-size:.82rem}.decision{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--accent-soft);font-size:.82rem;font-weight:800}.decision-CANDIDATE_OUT{background:#fce8e8;color:var(--danger)}.decision-HOLD{background:#fff4d6;color:#704b00}.product-detail{padding:18px;margin-top:24px;scroll-margin-top:12px}.detail-head{display:flex;justify-content:space-between;gap:12px;align-items:flex-start}.section{border-top:1px solid var(--line);margin-top:18px;padding-top:14px}.image-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}.image-card{border:1px solid var(--line);border-radius:10px;overflow:hidden;background:var(--surface)}.image-card img{width:100%;aspect-ratio:1;object-fit:contain;background:var(--surface-2)}.image-card button{width:100%;border:0;border-top:1px solid var(--line);background:var(--surface);color:var(--accent)}.gate-grid,.evidence-grid{display:grid;grid-template-columns:repeat(2,1fr);gap:8px}.gate-card,.evidence-card,.summary-grid div{padding:10px;background:var(--surface-2);border-radius:9px}.summary-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}.summary-grid dd{margin:0;overflow-wrap:anywhere}.summary-grid dt,small{color:var(--muted)}.state,.gate-status,.asset-status{font-weight:800}.viewer{position:fixed;inset:0;background:#000e;display:grid;place-items:center;z-index:20}.viewer[hidden]{display:none}.viewer img{max-width:90vw;max-height:80vh}.viewer-controls{position:absolute;top:12px;right:12px;display:flex;gap:6px}.viewer-controls button{background:#fff;border:0;border-radius:8px;padding:0 12px}.skip{position:absolute;left:-9999px}.skip:focus{left:8px;top:8px;z-index:30}.empty{padding:18px;color:var(--muted)}footer{padding:24px 0;color:var(--muted)}@media(max-width:980px){.catalog-grid{grid-template-columns:repeat(3,minmax(0,1fr))}}@media(max-width:800px){.controls,.summary-grid,.image-grid,.gate-grid,.evidence-grid,.journey ol{grid-template-columns:1fr}.catalog-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:520px){.catalog-grid{grid-template-columns:1fr}.detail-head{display:block}}@media(prefers-reduced-motion:reduce){*{scroll-behavior:auto!important;transition:none!important}}
"""

SCRIPT = """
(()=>{'use strict';const DATA=window.REVIEW_CONSOLE_DATA;const state={q:'',status:'all',blockers:'all',decision:'all',slug:new URLSearchParams(location.search).get('product')||'',assetIndex:0};const $=s=>document.querySelector(s);const esc=v=>String(v??'').replace(/[&<>\"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;',"'":'&#39;'})[c]);const order={READY_TO_REVIEW:0,HOLD:1,CANDIDATE_OUT:2};const records=[...(DATA.products||[])].sort((a,b)=>(order[a.selection?.status]??3)-(order[b.selection?.status]??3)||a.slug.localeCompare(b.slug));const bySlug=s=>records.find(r=>r.slug===s);function filtered(){const q=state.q.toLowerCase();return records.filter(r=>(!q||JSON.stringify(r).toLowerCase().includes(q))&&(state.status==='all'||r.state===state.status)&&(state.blockers==='all'||(state.blockers==='yes'?r.blocker_count>0:r.blocker_count===0))&&(state.decision==='all'||r.selection?.status===state.decision))}function writeUrl(){const p=new URLSearchParams;if(state.slug)p.set('product',state.slug);history.replaceState(null,'',`${location.pathname}${p.size?'?'+p:''}`)}function decisionLabel(v){return({READY_TO_REVIEW:'Ready for human review',HOLD:'Hold for evidence',CANDIDATE_OUT:'Temporarily out of shortlist'})[v]||'Unknown'}function stageLabel(v){return({IDEA:'企画',PROTOTYPE:'試作',WEAR_TRIAL:'着用検証',SELECTION:'採否確認',REASSESS:'再判定'})[v]||'企画'}function badge(v,k='gate'){return`<span class="${k}-status ${k}-status-${esc(v)}">${esc(v)}</span>`}function heroAsset(r){return(r.assets||[]).find(a=>a.href&&/front/i.test(a.name))||(r.assets||[]).find(a=>a.href)}function renderCatalog(){const list=filtered();$('#product-count').textContent=`${list.length}/${records.length}`;$('#catalog-grid').innerHTML=list.map(r=>{const hero=heroAsset(r);return`<button class="catalog-card" data-product="${esc(r.slug)}" aria-label="${esc(r.slug)} を見る">${hero?`<img class="catalog-image" src="${esc(hero.href)}" alt="${esc(r.slug)} ${esc(hero.name)}">`:'<span class="catalog-placeholder">preview unavailable</span>'}<span class="catalog-copy"><strong>${esc(r.slug)}</strong><span class="catalog-meta"><span class="state">${esc(r.state)}</span><span class="decision decision-${esc(r.selection?.status)}">${esc(decisionLabel(r.selection?.status))}</span><span>blocker ${r.blocker_count}</span></span></span></button>`}).join('')||'<div class="empty">該当製品なし</div>';document.querySelectorAll('[data-product]').forEach(b=>b.onclick=()=>{state.slug=b.dataset.product;writeUrl();renderDetail();$('#product-detail').scrollIntoView({block:'start',behavior:'smooth'})})}function renderDetail(){const r=bySlug(state.slug);$('#detail-empty').hidden=!!r;$('#detail-content').hidden=!r;if(!r)return;$('#product-title').textContent=r.slug;$('#product-state').textContent=r.state;$('#updated').textContent=r.updated_at;$('#manifest-link').href=r.manifest_href;for(const[k,v]of Object.entries({blockers:r.blocker_count,resume:r.resume_point,hash:r.candidate_hash,review:r.human_review_url||'未登録'}))document.querySelector(`[data-summary="${k}"]`).textContent=v;$('#selection-reason').textContent=r.selection?.reason||'No decision evidence';$('#selection-stage').textContent=stageLabel(r.selection?.journey_stage);$('#selection-value').textContent=`購入理由（購入者発言）: ${r.selection?.customer_value_evidence?.purchase_reason||'MISSING'}; 着用経験: ${r.selection?.customer_value_evidence?.wear_experience||'MISSING'}`;$('#selection-next').textContent=[r.selection?.next_action||'Review canonical evidence','独立審査 '+(r.selection?.independent_review?.status||'PENDING'),'対象版 '+(r.selection?.independent_review?.candidate_version_sha256||'MISSING'),'制作 '+(r.selection?.independent_review?.maker||'MISSING'),'判定者 '+(r.selection?.independent_review?.reviewer||'MISSING'),'理由 '+(r.selection?.independent_review?.reason||'MISSING'),'修正点 '+(r.selection?.independent_review?.next_action||'MISSING'),'画像 '+((r.selection?.independent_review?.evidence_images||[]).map(x=>x.path+'#'+x.sha256).join(', ')||'MISSING'),'候補反映 '+(r.selection?.sales_candidate_ready?'OWNER_APPROVED':'NO')].join(' | ');$('#selection-sales').textContent=r.selection?.sales_evidence==='NOT_RECORDED'?'No sales records; hypotheses are not sales':'Sales evidence recorded';$('#selection-missing').textContent=(r.selection?.missing_assets||[]).join(', ')||'No required view/pose image missing';$('#blockers-list').innerHTML=r.blockers.map(b=>`<li><strong>${esc(b.severity)}</strong> ${esc(b.message)}</li>`).join('')||'<li>未解決blockerなし</li>';$('#image-grid').innerHTML=r.assets.map((a,i)=>`<article class="image-card">${a.href?`<img src="${esc(a.href)}" alt="${esc(a.name)}"><button data-viewer="${i}">拡大</button>`:'<div class="empty">画像なし</div>'}<div>${esc(a.kind)} / ${esc(a.name)} ${badge(a.status,'asset')}</div></article>`).join('');document.querySelectorAll('[data-viewer]').forEach(b=>b.onclick=()=>openViewer(Number(b.dataset.viewer)));$('#gate-grid').innerHTML=r.gates.map(g=>`<article class="gate-card"><strong>${esc(g.name)}</strong> ${badge(g.status)}<div>${esc(g.detail)}</div>${g.href?`<a href="${esc(g.href)}">ログを開く</a>`:''}</article>`).join('');$('#evidence-grid').innerHTML=r.evidence.map(e=>`<article class="evidence-card"><strong>${esc(e.label)}</strong> ${badge(e.status)}${e.sha256?`<small>SHA-256 ${esc(e.sha256)}</small>`:''}${e.href?`<div><a href="${esc(e.href)}">証拠を開く</a></div>`:''}</article>`).join('')}function openViewer(i){const r=bySlug(state.slug),a=(r?.assets||[]).filter(x=>x.href);if(!a.length)return;state.assetIndex=(i+a.length)%a.length;$('#viewer-image').src=a[state.assetIndex].href;$('#viewer').hidden=false}function move(d){openViewer(state.assetIndex+d)}$('#q').oninput=e=>{state.q=e.target.value;renderCatalog()};$('#status-filter').onchange=e=>{state.status=e.target.value;renderCatalog()};$('#blocker-filter').onchange=e=>{state.blockers=e.target.value;renderCatalog()};$('#decision-filter').onchange=e=>{state.decision=e.target.value;renderCatalog()};$('#clear').onclick=()=>{state.q='';state.status='all';state.blockers='all';state.decision='all';$('#q').value='';$('#decision-filter').value='all';renderCatalog()};$('#viewer-close').onclick=()=>$('#viewer').hidden=true;$('#viewer-prev').onclick=()=>move(-1);$('#viewer-next').onclick=()=>move(1);document.addEventListener('keydown',e=>{if(e.key==='Escape')$('#viewer').hidden=true;if(e.key==='ArrowLeft')move(-1);if(e.key==='ArrowRight')move(1)});for(const s of DATA.states){const o=document.createElement('option');o.value=s;o.textContent=s;$('#status-filter').append(o)}if(!bySlug(state.slug))state.slug=bySlug(DATA.featured_product)?.slug||records[0]?.slug||'';renderCatalog();renderDetail();writeUrl()})();
"""


def render_html(data: dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>image2outfit</title><style>{STYLE}</style></head><body><a class="skip" href="#catalog">作品一覧へ移動</a><header><strong>image2outfit</strong><nav><a href="#catalog">作品</a><a href="#assets">画像</a><a href="#gates-section">検証</a><a href="#evidence-section">証拠</a></nav></header><main><section class="hero"><p class="hero-kicker">READ ONLY · 3D OUTFIT CATALOG</p><h1>作品から選ぶ。状態と証拠はあとから確認する。</h1><p>現在のProductManifestとレンダリングを同じ正準projectionから公開しています。まず見た目を確認し、必要ならblocker・gate・evidenceまで掘り下げられます。</p></section><section class="journey" aria-label="企画から再判定まで"><p class="hero-kicker">IDEA → WEAR TRIAL → DECISION</p><h2>企画から選別まで</h2><ol><li><strong>企画</strong><p>誰が、どの場面で、なぜ着るかを仮説と観測に分ける。</p></li><li><strong>試作</strong><p>編集可能な衣装と角度別画像を作り、形の破綻を探す。</p></li><li><strong>着用検証</strong><p>実アバターと動作の結果を記録。マネキン画像は代用しない。</p></li><li><strong>採否・再判定</strong><p>不足は保留、失敗は候補外。証拠が加わる・撤回されるたび同じ根拠から再評価。</p></li></ol><p>購入者の実績は発売後の判断材料です。発売前は需要仮説と着用観察を別々に示します。</p></section><section class="controls" aria-label="作品を絞り込む"><input id="q" type="search" aria-label="作品を検索" placeholder="作品を検索"><select id="status-filter"><option value="all">すべての状態</option></select><select id="decision-filter" aria-label="Shortlist decision"><option value="all">All decisions</option><option value="READY_TO_REVIEW">Ready for human review</option><option value="HOLD">Hold for evidence</option><option value="CANDIDATE_OUT">Temporarily out of shortlist</option></select><select id="blocker-filter"><option value="all">blockerすべて</option><option value="yes">あり</option><option value="no">なし</option></select><button id="clear">条件解除</button></section><section id="catalog"><div class="catalog-heading"><div><p class="hero-kicker">CURRENT OUTPUT</p><h2>作品 <span id="product-count"></span></h2></div><small>レンダリング画像を選ぶと詳細を確認できます</small></div><div class="catalog-grid" id="catalog-grid"></div></section><section class="product-detail" id="product-detail"><div id="detail-empty" class="empty">製品なし</div><div id="detail-content" hidden><div class="detail-head"><div><p class="hero-kicker">PRODUCT DETAIL</p><h2 id="product-title"></h2><span id="product-state" class="state"></span><p id="updated"></p></div><a id="manifest-link">ProductManifestを開く</a></div><dl class="summary-grid"><div><dt>blocker</dt><dd data-summary="blockers"></dd></div><div><dt>再開地点</dt><dd data-summary="resume"></dd></div><div><dt>candidate hash</dt><dd data-summary="hash"></dd></div><div><dt>human review</dt><dd data-summary="review"></dd></div></dl><section class="section" id="assets"><h3>レンダリング</h3><div class="image-grid" id="image-grid"></div></section><section class="section" id="selection-section"><h3>Shortlist decision and next action</h3><p>現在の段階: <strong id="selection-stage">企画</strong></p><p id="selection-reason"></p><p id="selection-next"></p><p>Missing required previews: <span id="selection-missing"></span></p><p>Customer value: <span id="selection-value"></span></p><p>Demand: <span id="selection-sales"></span></p><small>Exclusion is reversible; reassess from the same manifest and evidence.</small></section><section class="section"><h3>未解決blocker</h3><ul id="blockers-list"></ul></section><section class="section" id="gates-section"><h3>release gate</h3><div class="gate-grid" id="gate-grid"></div></section><section class="section" id="evidence-section"><h3>証拠 · QualitySpec release projection</h3><div class="evidence-grid" id="evidence-grid"></div></section></div></section></main><div class="viewer" id="viewer" hidden><img id="viewer-image" alt=""><div class="viewer-controls"><button id="viewer-prev">前</button><button id="viewer-next">次</button><button id="viewer-close">閉じる</button></div></div><footer>image2outfit · canonical renders and release evidence · 読み取り専用。</footer><script>window.REVIEW_CONSOLE_DATA={payload};</script><script>{SCRIPT}</script></body></html>"""


def build(root: Path, output: Path) -> dict[str, Any]:
    root = root.resolve()
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    policy = load_json(root / "config" / "release-policy.json", {})
    required_views, required_poses = policy_requirements(policy)
    products: list[Product] = []
    product_root = root / "Assets" / "GenWorks"
    if product_root.is_dir():
        for workspace in sorted(product_root.iterdir()):
            if workspace.is_dir() and (workspace / "ProductManifest.json").is_file():
                products.append(
                    collect_product(
                        root, workspace, output, required_views, required_poses
                    )
                )
    data = {
        "schema_version": "review-console.v2",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "states": list(STATES),
        "featured_product": FEATURED_PRODUCT,
        "required_views": required_views,
        "required_poses": required_poses,
        "products": [asdict(product) for product in products],
    }
    (output / "review-console.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (output / "index.html").write_text(render_html(data), encoding="utf-8")
    return data


def serve(root: Path, port: int) -> None:
    os.chdir(root)
    with socketserver.ThreadingTCPServer(
        ("127.0.0.1", port), SimpleHTTPRequestHandler
    ) as server:
        print(f"Review console: http://127.0.0.1:{port}/.image2outfit/review-console/")
        server.serve_forever()


def parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--output", type=Path, default=Path(".image2outfit/review-console")
    )
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--port", type=int, default=8765)
    return parser.parse_args(argv)


def main(argv: Iterable[str] | None = None) -> int:
    args = parse_args(argv)
    root = args.root.resolve()
    output = args.output if args.output.is_absolute() else root / args.output
    data = build(root, output)
    print(f"review_console=PASS products={len(data['products'])} output={output}")
    if args.serve:
        serve(root, args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
