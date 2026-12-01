#!/usr/bin/env python3
"""Canonical image2outfit validation and release-packaging contract."""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from contract_io import (
    PRODUCT_ID,
    SHA256,
    STABLE_SCRIPT,
    canonical_manifest_path,
    canonical_product_root,
    digest,
    read_json,
    relative,
    repo_path,
    required_pose_paths,
    valid_review_reference,
    validate_schema_file,
    write_json,
)


def _owned_path_error(*, root: Path, value: Any, owner: str, field: str) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        resolved = repo_path(root, value)
        owner_root = repo_path(root, owner)
    except ValueError as exc:
        return f"job.{field}: {exc}"
    if resolved != owner_root and owner_root not in resolved.parents:
        return f"job.{field} must belong to {owner}"
    return None


def _human_evidence_identity_errors(job: dict[str, Any], *, root: Path) -> list[str]:
    errors: list[str] = []
    evidence = job.get("humanEvidence")
    if not isinstance(evidence, dict):
        return errors
    for kind, value in evidence.items():
        if not isinstance(value, str) or not value:
            continue
        try:
            path = repo_path(root, value)
        except ValueError as exc:
            errors.append(f"job.humanEvidence.{kind}: {exc}")
            continue
        if not path.is_file():
            continue
        try:
            document = read_json(path)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            errors.append(f"job.humanEvidence.{kind} is unreadable: {exc}")
            continue
        if document.get("jobId") != job.get("id"):
            errors.append(f"job.humanEvidence.{kind} jobId must match job.id")
        if document.get("adapterId") != job.get("adapterId"):
            errors.append(
                f"job.humanEvidence.{kind} adapterId must match job.adapterId"
            )
        candidate_hash = document.get("candidateManifestSha256")
        if not isinstance(candidate_hash, str) or not SHA256.fullmatch(candidate_hash):
            errors.append(
                f"job.humanEvidence.{kind} candidateManifestSha256 must be a lowercase SHA-256"
            )
    return errors


def validate_job(job: dict[str, Any], policy: dict[str, Any], root: Path) -> list[str]:
    errors = validate_schema_file(job, root / "config" / "job.schema.v2.json", "job")
    product_id = job.get("id")
    if not isinstance(product_id, str) or not PRODUCT_ID.fullmatch(product_id):
        errors.append("job.id must be a canonical product slug")
        product_id = ""
    if product_id:
        expected_root = canonical_product_root(product_id)
        if job.get("productRoot") != expected_root:
            errors.append(f"job.productRoot must be {expected_root}")
        expected_manifest = canonical_manifest_path(product_id)
        if job.get("productManifestPath") != expected_manifest:
            errors.append(f"job.productManifestPath must be {expected_manifest}")

    build_script = job.get("buildScript")
    if isinstance(build_script, str):
        if STABLE_SCRIPT.search(Path(build_script).stem):
            errors.append(
                "job.buildScript must use a stable product entrypoint without "
                "version, entry, refit, or legacy naming"
            )
        else:
            try:
                if not repo_path(root, build_script).is_file():
                    errors.append(f"job.buildScript does not exist: {build_script}")
            except ValueError as exc:
                errors.append(str(exc))

    hosted_pose = job.get("hostedPoseScript")
    if isinstance(hosted_pose, str):
        try:
            if not repo_path(root, hosted_pose).is_file():
                errors.append(f"job.hostedPoseScript does not exist: {hosted_pose}")
        except ValueError as exc:
            errors.append(str(exc))

    previews = job.get("previewPaths")
    for view in policy.get("minimumPreview", {}).get("requiredViews", []):
        expected = f"{job.get('productRoot')}/Previews/{view}.png"
        if not isinstance(previews, dict) or previews.get(view) != expected:
            errors.append(f"job.previewPaths.{view} must be {expected}")

    human = job.get("humanEvidence")
    for kind in policy.get("requiredHumanEvidenceKinds", []):
        if not isinstance(human, dict) or not human.get(kind):
            errors.append(f"job.humanEvidence.{kind} is required")

    declared_pose_paths = job.get("posePaths")
    canonical_poses = required_pose_paths(job, policy)
    if declared_pose_paths is not None and declared_pose_paths != canonical_poses:
        errors.append(
            "job.posePaths must exactly match the canonical release-policy pose paths"
        )

    if product_id:
        product_root = canonical_product_root(product_id)
        for field in (
            "blendPath",
            "fbxAssetPath",
            "prefabAssetPath",
            "integratedPrefabAssetPath",
            "patternLayoutPath",
        ):
            error = _owned_path_error(
                root=root,
                value=job.get(field),
                owner=product_root,
                field=field,
            )
            if error:
                errors.append(error)


        manufacturing_blend = job.get("manufacturingBlendPath")
        if manufacturing_blend is not None:
            error = _owned_path_error(
                root=root,
                value=manufacturing_blend,
                owner=f".image2outfit/products/{product_id}/manufacturing",
                field="manufacturingBlendPath",
            )
            if error:
                errors.append(error)

        delivery_assets = job.get("deliveryAssets")
        if isinstance(delivery_assets, list):
            for index, value in enumerate(delivery_assets):
                error = _owned_path_error(
                    root=root,
                    value=value,
                    owner=product_root,
                    field=f"deliveryAssets[{index}]",
                )
                if error:
                    errors.append(error)

        error = _owned_path_error(
            root=root,
            value=job.get("licenseEvidence"),
            owner=f"config/products/{product_id}",
            field="licenseEvidence",
        )
        if error:
            errors.append(error)

        errors.extend(_human_evidence_identity_errors(job, root=root))

    return list(dict.fromkeys(errors))


def construction_path(root: Path, product_id: str) -> Path:
    return root / "config" / "products" / product_id / "construction.json"


def validate_construction(
    job: dict[str, Any], policy: dict[str, Any], root: Path
) -> tuple[dict[str, Any], list[str], list[str]]:
    product_id = str(job.get("id", ""))
    path = construction_path(root, product_id)
    warnings: list[str] = []
    try:
        value = read_json(path)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        return {}, [f"construction contract unreadable: {exc}"], warnings
    errors = validate_schema_file(
        value,
        root / "config" / "products" / "construction.schema.v1.json",
        "construction",
    )
    if value.get("productId") != product_id:
        errors.append("construction.productId must match job.id")
    profile = value.get("profile")
    profiles = policy.get("commercialMethodPolicy", {}).get("profiles", {})
    if not isinstance(profile, str) or profile not in profiles:
        errors.append(f"unknown construction.profile: {profile!r}")
    camera_views = value.get("poseCameraViews", {})
    if not isinstance(camera_views, dict):
        errors.append("construction.poseCameraViews must be an object")
    else:
        valid_poses = set(policy.get("requiredPoses", []))
        valid_views = set(policy.get("minimumPreview", {}).get("requiredViews", []))
        for pose, view in camera_views.items():
            if pose not in valid_poses:
                errors.append(
                    f"construction.poseCameraViews.{pose} must name a canonical pose"
                )
            if view not in valid_views:
                errors.append(
                    f"construction.poseCameraViews.{pose} must name a canonical view"
                )
    if "requiredPoses" in value:
        if value.get("requiredPoses") != policy.get("requiredPoses"):
            errors.append(
                "construction.requiredPoses conflicts with release-policy.requiredPoses"
            )
        else:
            warnings.append(
                "construction.requiredPoses is deprecated; "
                "release-policy.requiredPoses is authoritative"
            )
    return value, list(dict.fromkeys(errors)), warnings


def _normalize_gate_name(value: Any) -> str:
    return "".join(character for character in str(value).lower() if character.isalnum())


def _handoff_policy(root: Path) -> dict[str, Any]:
    try:
        value = read_json(root / "config" / "genworks-handoff-policy.json")
    except (OSError, json.JSONDecodeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


LIFECYCLE_STATES = ("WORKING", "COMPLETE", "REJECTED")
# Fallback only when the handoff policy omits canonicalGateStates.
CANONICAL_GATE_STATES = ("PASS", "FAIL", "PENDING", "UNVERIFIED", "OUT_OF_SCOPE")


def _canonical_gate_state(value: Any, handoff: dict[str, Any]) -> str | None:
    """Map a recorded gate value onto the policy's canonical gate states.

    Returns None for values the policy does not recognise, so callers can fail
    visibly instead of treating them as success.
    """
    if not isinstance(value, str):
        return None
    normalization = handoff.get("gateStateNormalization")
    if isinstance(normalization, dict) and value in normalization:
        mapped = normalization[value]
        return mapped if isinstance(mapped, str) else None
    canonical = handoff.get("canonicalGateStates")
    if not isinstance(canonical, list):
        canonical = list(CANONICAL_GATE_STATES)
    return value if value in canonical else None


def _lifecycle_state(
    manifest: dict[str, Any], handoff: dict[str, Any], errors: list[str]
) -> tuple[str | None, str | None]:
    recorded = {
        key: str(manifest[key]).upper()
        for key in ("state", "status")
        if manifest.get(key) is not None
    }
    if not recorded:
        return "WORKING", "MISSING"
    if len(set(recorded.values())) > 1:
        errors.append(
            "product lifecycle state contradicts status: "
            + ", ".join(f"{key}={value}" for key, value in recorded.items())
        )
        return None, "CONTRADICTORY"
    value = next(iter(recorded.values()))
    statuses = handoff.get("statuses")
    if not isinstance(statuses, list):
        statuses = list(LIFECYCLE_STATES)
    if value not in statuses:
        errors.append(f"unknown product lifecycle state: {value}")
        return None, "UNKNOWN"
    return value, None


def completion_projection(manifest: dict[str, Any], root: Path) -> dict[str, Any]:
    """Classify a ProductManifest from the tracked manifest and handoff policy only.

    Required completion gate names come solely from
    ``genworks-handoff-policy.json``. Out-of-scope runtime/release gates are
    reported separately and never become completion blockers. Local runtime
    reports are not read here.
    """
    handoff = _handoff_policy(root)
    errors: list[str] = []
    state, lifecycle_issue = _lifecycle_state(manifest, handoff, errors)

    completion_gates = manifest.get("completionGates")
    if completion_gates is not None and not isinstance(completion_gates, dict):
        errors.append("completionGates must be an object")
        completion_gates = None
    completion_gates = completion_gates or {}

    gates: list[dict[str, str]] = []
    blockers: list[dict[str, str]] = []
    for name in handoff.get("requiredCompletionGates", []):
        name = str(name)
        recorded = completion_gates.get(name)
        if recorded is None:
            status = "MISSING"
        else:
            status = _canonical_gate_state(recorded, handoff)
            if status is None:
                errors.append(f"unknown completion gate state: {name}={recorded}")
                status = "INVALID"
        gates.append({"gate": name, "status": status})
        if status != "PASS":
            blockers.append({"gate": name, "status": status})

    out_of_scope = {
        _normalize_gate_name(name) for name in handoff.get("outOfScopeGates", [])
    }
    technical_gates = manifest.get("technicalGates")
    runtime = [
        {"gate": name, "status": str(value)}
        for name, value in (
            technical_gates.items() if isinstance(technical_gates, dict) else []
        )
        if _normalize_gate_name(name) in out_of_scope
    ]

    return {
        "state": state,
        "lifecycleIssue": lifecycle_issue,
        "completionGates": gates,
        "completionBlockers": blockers,
        "runtimeGates": runtime,
        "errors": list(dict.fromkeys(errors)),
    }


def product_state_errors(job: dict[str, Any], root: Path) -> list[str]:
    manifest_value = job.get("productManifestPath")
    if not isinstance(manifest_value, str):
        return ["job.productManifestPath is required"]
    try:
        manifest = read_json(repo_path(root, manifest_value))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        return [f"product manifest unreadable: {exc}"]

    handoff = _handoff_policy(root)
    rules = handoff.get("rules", {})
    if not isinstance(rules, dict):
        rules = {}
    out_of_scope = {
        _normalize_gate_name(name) for name in handoff.get("outOfScopeGates", [])
    }

    errors: list[str] = []
    if manifest.get("schemaVersion") != 1:
        errors.append("product manifest schemaVersion must be 1")
    if manifest.get("productId") != job.get("id"):
        errors.append("product manifest productId must match job.id")
    if manifest.get("productRoot") != job.get("productRoot"):
        errors.append("product manifest productRoot must match job.productRoot")

    technical_gates = manifest.get("technicalGates")
    if isinstance(technical_gates, dict):
        failed = sorted(
            name
            for name, value in technical_gates.items()
            if value == "FAIL"
            and _normalize_gate_name(name) not in out_of_scope
            and not name.lower().startswith("human")
        )
        errors.extend(f"product technical gate failed: {name}" for name in failed)

    fit = manifest.get("fitAuditSummary")
    if (
        isinstance(fit, dict)
        and fit.get("pass") is False
        and rules.get("fitAuditFailureBlocksCompletion", True)
    ):
        errors.append("product fit audit is explicitly failing")

    projection = completion_projection(manifest, root)
    errors.extend(projection["errors"])
    completion_status = str(handoff.get("completionStatus", "COMPLETE")).upper()
    if projection["state"] == completion_status:
        if not isinstance(manifest.get("completionGates"), dict):
            errors.append("complete product requires completionGates")
        else:
            errors.extend(
                f"complete product gate is not PASS: {blocker['gate']}"
                for blocker in projection["completionBlockers"]
            )

    return list(dict.fromkeys(errors))


def validate_hashed_artifacts(
    values: Any, *, root: Path
) -> tuple[list[dict[str, Any]], list[str]]:
    normalized: list[dict[str, Any]] = []
    errors: list[str] = []
    if not isinstance(values, list) or not values:
        return normalized, ["sourceArtifacts must be a non-empty list"]
    seen: set[str] = set()
    for index, item in enumerate(values):
        prefix = f"sourceArtifacts[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix} must be an object with path and sha256")
            continue
        path_value = item.get("path")
        expected_hash = item.get("sha256")
        if not isinstance(path_value, str) or not path_value:
            errors.append(f"{prefix}.path is required")
            continue
        if path_value in seen:
            errors.append(f"{prefix}.path is duplicated")
            continue
        seen.add(path_value)
        if not isinstance(expected_hash, str) or not SHA256.fullmatch(expected_hash):
            errors.append(f"{prefix}.sha256 must be a lowercase SHA-256")
            continue
        try:
            source = repo_path(root, path_value)
        except ValueError as exc:
            errors.append(f"{prefix}: {exc}")
            continue
        if not source.is_file():
            errors.append(f"{prefix}.path is missing: {path_value}")
        elif digest(source) != expected_hash:
            errors.append(f"{prefix}.sha256 mismatch: {path_value}")
        else:
            normalized.append({"path": path_value, "sha256": expected_hash})
    return normalized, errors


def _release_inventory_path(release: Path, value: str) -> Path:
    path = PurePosixPath(value)
    if (
        not value
        or "\\" in value
        or path.is_absolute()
        or path.as_posix() != value
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        raise ValueError(f"release inventory path is not canonical: {value!r}")
    target = (release / Path(*path.parts)).resolve()
    release_root = release.resolve()
    if target == release_root or release_root not in target.parents:
        raise ValueError(f"release inventory path escapes package: {value!r}")
    return target


def verify_release_package(
    *,
    root: Path,
    release: Path,
    expected_job_id: str,
    expected_adapter_id: str,
    expected_candidate_manifest_sha256: str,
) -> list[str]:
    """Independently verify a generated release manifest against packaged bytes."""
    manifest_path = release / "release-manifest.json"
    try:
        manifest = read_json(manifest_path)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        return [f"release manifest unreadable: {exc}"]

    errors = validate_schema_file(
        manifest,
        root / "contracts" / "release" / "release-manifest.schema.v2.json",
        "release-manifest",
    )
    for field, expected in (
        ("jobId", expected_job_id),
        ("adapterId", expected_adapter_id),
        ("candidateManifestSha256", expected_candidate_manifest_sha256),
    ):
        if manifest.get(field) != expected:
            errors.append(f"release manifest {field} does not match expected identity")

    excluded = {"release-manifest.json", f"{expected_job_id}.zip"}
    declared: set[str] = set()
    files = manifest.get("files")
    if isinstance(files, list):
        for index, item in enumerate(files):
            prefix = f"release-manifest.files[{index}]"
            if not isinstance(item, dict):
                continue
            value = item.get("path")
            if not isinstance(value, str):
                continue
            if value in declared:
                errors.append(f"{prefix}.path is duplicated: {value}")
                continue
            declared.add(value)
            if value in excluded:
                errors.append(f"{prefix}.path is reserved from inventory: {value}")
                continue
            try:
                target = _release_inventory_path(release, value)
            except ValueError as exc:
                errors.append(f"{prefix}: {exc}")
                continue
            if not target.is_file():
                errors.append(f"{prefix}.path is missing: {value}")
                continue
            if target.is_symlink():
                errors.append(f"{prefix}.path must not be a symlink: {value}")
                continue
            expected_bytes = item.get("bytes")
            if not isinstance(expected_bytes, int) or isinstance(expected_bytes, bool):
                continue
            if expected_bytes < 0:
                errors.append(f"{prefix}.bytes must be non-negative")
            elif target.stat().st_size != expected_bytes:
                errors.append(f"{prefix}.bytes mismatch: {value}")
            expected_hash = item.get("sha256")
            if isinstance(expected_hash, str) and SHA256.fullmatch(expected_hash):
                if digest(target) != expected_hash:
                    errors.append(f"{prefix}.sha256 mismatch: {value}")

    actual = {
        relative(release, path)
        for path in release.rglob("*")
        if path.is_file() and relative(release, path) not in excluded
    }
    for value in sorted(actual - declared):
        errors.append(f"release package file is omitted from manifest: {value}")
    for value in sorted(declared - actual):
        errors.append(f"release manifest lists non-package file: {value}")
    return list(dict.fromkeys(errors))


def _copy_evidence_document(
    source: Path,
    destination: Path,
    *,
    root: Path,
    copied: list[Path],
) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)
    copied.append(destination)
    value = read_json(source)
    screenshot = value.get("runtimeScreenshot")
    if isinstance(screenshot, str) and screenshot:
        screenshot_path = repo_path(root, screenshot)
        runtime_destination = destination.parent / "runtime" / screenshot_path.name
        runtime_destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(screenshot_path, runtime_destination)
        copied.append(runtime_destination)


_CANONICAL_ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)
_CANONICAL_ZIP_MODE = 0o100644


def _write_canonical_zip(release: Path, archive: Path) -> None:
    members = sorted(
        (path for path in release.rglob("*") if path.is_file() and path != archive),
        key=lambda path: path.relative_to(release).as_posix(),
    )
    with zipfile.ZipFile(
        archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as output:
        for path in members:
            member_name = path.relative_to(release).as_posix()
            info = zipfile.ZipInfo(member_name, date_time=_CANONICAL_ZIP_TIMESTAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = _CANONICAL_ZIP_MODE << 16
            output.writestr(
                info,
                path.read_bytes(),
                compress_type=zipfile.ZIP_DEFLATED,
                compresslevel=9,
            )


def package_release(
    *,
    root: Path,
    job_path: Path,
    job: dict[str, Any],
    policy: dict[str, Any],
    candidate: Path,
    release: Path,
    candidate_manifest: dict[str, Any],
    candidate_hash: str,
    human_evidence: dict[str, dict[str, Any]],
    verify_candidate: Callable[[Path, dict[str, Any], Path, dict[str, Any]], list[str]],
    now: Callable[[], str],
) -> dict[str, Any]:
    """Package one already validated candidate with its raw evidence."""
    errors = verify_candidate(job_path, job, candidate, candidate_manifest)
    if job.get("adapterId") in policy.get("blockedReleaseAdapterIds", []):
        errors.append(f"adapter blocked from release: {job.get('adapterId')}")
    if errors:
        raise ValueError("release packaging refused: " + "; ".join(errors))

    package = release / "Package"
    shutil.copytree(candidate, package)
    copied = [path for path in package.rglob("*") if path.is_file()]

    human_root = package / "Evidence" / "Human"
    for kind, evidence_path_value in job.get("humanEvidence", {}).items():
        _copy_evidence_document(
            repo_path(root, evidence_path_value),
            human_root / f"{kind}.json",
            root=root,
            copied=copied,
        )

    commercial_source = repo_path(root, f"{job['productRoot']}/Evidence/Commercial")
    if commercial_source.is_dir():
        commercial_destination = package / "Evidence" / "Commercial"
        shutil.copytree(commercial_source, commercial_destination)
        copied.extend(
            path for path in commercial_destination.rglob("*") if path.is_file()
        )

    evidence_summary = package / "Evidence" / "validated-human-evidence.json"
    write_json(
        evidence_summary,
        {
            "schemaVersion": 1,
            "candidateManifestSha256": candidate_hash,
            "evidence": human_evidence,
        },
    )
    copied.append(evidence_summary)

    release.mkdir(parents=True, exist_ok=True)
    files = [
        {
            "path": relative(release, path),
            "bytes": path.stat().st_size,
            "sha256": digest(path),
        }
        for path in sorted(set(copied))
    ]
    release_manifest = release / "release-manifest.json"
    write_json(
        release_manifest,
        {
            "schemaVersion": 2,
            "kind": "image2outfit-release",
            "jobId": job["id"],
            "productName": job["productName"],
            "adapterId": job["adapterId"],
            "sourceCommit": candidate_manifest.get("sourceCommit"),
            "candidateManifestSha256": candidate_hash,
            "files": files,
            "evidence": human_evidence,
            "decision": "GO",
        },
    )
    manifest_errors = verify_release_package(
        root=root,
        release=release,
        expected_job_id=job["id"],
        expected_adapter_id=job["adapterId"],
        expected_candidate_manifest_sha256=candidate_hash,
    )
    if manifest_errors:
        raise ValueError(
            "release manifest verification failed: " + "; ".join(manifest_errors)
        )

    archive = release / f"{job['id']}.zip"
    _write_canonical_zip(release, archive)

    audit = release / "release-audit.json"
    write_json(
        audit,
        {
            "schemaVersion": 1,
            "releasedAt": now(),
        },
    )
    return {
        "releaseManifest": relative(root, release_manifest),
        "releaseManifestSha256": digest(release_manifest),
        "zip": {
            "path": relative(root, archive),
            "sha256": digest(archive),
            "bytes": archive.stat().st_size,
        },
    }


__all__ = [
    "construction_path",
    "digest",
    "package_release",
    "product_state_errors",
    "read_json",
    "repo_path",
    "required_pose_paths",
    "valid_review_reference",
    "validate_construction",
    "validate_hashed_artifacts",
    "validate_job",
    "validate_schema_file",
    "verify_release_package",
]
