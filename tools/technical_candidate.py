#!/usr/bin/env python3
"""Execute technical Blender/Unity checks and materialize a candidate."""

from __future__ import annotations

import argparse
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

# Blender executes this file as a standalone script and does not guarantee
# that its sibling tools directory is on sys.path.
TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import audit_toolchain
import blender_python_env
import candidate_manifest as candidate_contract
import product_manifest_state
from contract_io import required_pose_paths

ROOT = candidate_contract.ROOT


def find_executable(
    env_name: str,
    names: tuple[str, ...],
    candidates: tuple[str, ...],
) -> str:
    configured = os.environ.get(env_name)
    if configured and Path(configured).is_file():
        return configured
    for candidate in candidates:
        expanded = Path(os.path.expandvars(candidate))
        if expanded.is_file():
            return str(expanded)
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    raise FileNotFoundError(f"{env_name} is not set and executable was not found")


def run_command(
    command: list[str],
    log_path: Path,
    environment: dict[str, str] | None = None,
) -> int:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w", encoding="utf-8", errors="replace") as log:
        process = subprocess.run(
            command,
            cwd=ROOT,
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=False,
            text=True,
        )
    return process.returncode


def find_unity() -> str:
    return find_executable(
        "UNITY_EXE",
        ("Unity", "unity-editor", "unity"),
        (
            r"%ProgramFiles%\Unity\Hub\Editor\2022.3.22f1\Editor\Unity.exe",
            r"%ProgramFiles%\Unity Hub\Editor\2022.3.22f1\Editor\Unity.exe",
        ),
    )


def run_play_check(job_path: Path, reports: Path) -> dict[str, Any]:
    """Play the integrated avatar through fixed poses, photograph it and check the bake."""
    output = reports / "play-check"
    exit_code = run_command(
        [
            find_unity(),
            "-batchmode",
            "-projectPath",
            str(ROOT),
            "-executeMethod",
            "Image2Outfit.Editor.OutfitPlayModeCheck.Run",
            "-image2outfitJob",
            str(job_path),
            "-logFile",
            str(output / "unity.log"),
        ],
        output / "unity-process.log",
    )
    report = candidate_contract.read(output / "play-check.json")
    return {
        "passed": exit_code == 0 and report.get("passed") is True,
        "exitCode": exit_code,
        "errors": report.get("errors", []),
        "performance": report.get("performance"),
        "visualAcceptance": "UNVERIFIED",
    }


def sewn_mesh_exchange(job: dict[str, Any]) -> tuple[Path, str, int]:
    """Resolve the current checkpoint-bound sewn mesh for a candidate build."""
    pipeline = job.get("garmentPipeline")
    if (
        not isinstance(pipeline, dict)
        or pipeline.get("meshSource") != "garmentcode-boxmesh"
    ):
        raise ValueError("job does not declare the GarmentCode BoxMesh source")

    state_path = (
        ROOT / ".image2outfit" / "products" / str(job["id"]) / "pipeline-state.json"
    )
    state = candidate_contract.read(state_path)
    if state.get("product_id") != job.get("id") or state.get("status") != "EXECUTED":
        raise ValueError("an executed product checkpoint is required for the sewn mesh")

    pattern_path = candidate_contract.path(pipeline["patternContractPath"])
    stitch_path = candidate_contract.path(pipeline["stitchGraphPath"])
    expected_inputs = {
        "patternSha256": candidate_contract.digest(pattern_path),
        "stitchGraphSha256": candidate_contract.digest(stitch_path),
    }
    records = state.get("stage_records")
    if not isinstance(records, list):
        raise ValueError("product checkpoint has no stage evidence")

    for record in reversed(records):
        if not isinstance(record, dict) or record.get("stage") != "build-blender":
            continue
        evidence = record.get("evidence")
        if not isinstance(evidence, list):
            continue
        for item in evidence:
            if not isinstance(item, dict) or not str(item.get("path", "")).endswith(
                "/sewn-mesh.json"
            ):
                continue
            mesh_path = candidate_contract.path(item["path"])
            if not mesh_path.is_file() or candidate_contract.digest(
                mesh_path
            ) != item.get("sha256"):
                continue
            mesh = candidate_contract.read(mesh_path)
            topology = mesh.get("topology")
            if (
                mesh.get("productId") != job.get("id")
                or mesh.get("units") != "meter"
                or mesh.get("coordinateSystem") != "blender-z-up"
                or mesh.get("canonicalInputs") != expected_inputs
                or not isinstance(mesh.get("vertices"), list)
                or not mesh["vertices"]
                or not isinstance(mesh.get("faces"), list)
                or not mesh["faces"]
                or not isinstance(topology, dict)
                or topology.get("degenerateFaceCount") != 0
                or topology.get("nonManifoldEdgeCount") != 0
            ):
                continue
            return mesh_path, item["sha256"], int(record.get("sequence", 0))

    raise ValueError(
        "checkpoint has no hash-current, topology-valid sewn-mesh exchange"
    )


def pipeline_skin_export_exchange(
    job: dict[str, Any],
) -> tuple[Path, Path, dict[str, Any], int]:
    """Resolve the exact post-skin assets recorded by the product checkpoint.

    The GarmentCode product builder intentionally produces an unweighted visual
    prototype and exits nonzero. Candidate validation must consume the later
    skin/export stage instead of treating that prototype script as the final
    product build. Its UNVERIFIED fit disposition remains explicitly separate
    from technical skin/export evidence.
    """
    pipeline = job.get("garmentPipeline")
    if not isinstance(pipeline, dict) or pipeline.get("meshSource") != "garmentcode-boxmesh":
        raise ValueError("job does not declare the GarmentCode BoxMesh source")

    state_path = ROOT / ".image2outfit" / "products" / str(job["id"]) / "pipeline-state.json"
    state = candidate_contract.read(state_path)
    if state.get("product_id") != job.get("id") or state.get("status") != "EXECUTED":
        raise ValueError("an executed product checkpoint is required for skin/export assets")
    records = state.get("stage_records")
    if not isinstance(records, list):
        raise ValueError("product checkpoint has no stage evidence")

    record = next(
        (
            item
            for item in reversed(records)
            if isinstance(item, dict) and item.get("stage") == "skin-and-export"
        ),
        None,
    )
    if not isinstance(record, dict) or record.get("status") not in {"PASS", "REUSED"}:
        raise ValueError("checkpoint has no passing skin-and-export stage")
    evidence = record.get("evidence")
    if not isinstance(evidence, list):
        raise ValueError("skin-and-export checkpoint has no artifact evidence")
    expected_paths = {
        "weightedBlend": f".image2outfit/products/{job['id']}/skin/weighted-prototype.blend",
        "skinReport": f".image2outfit/products/{job['id']}/skin/skin-export-report.json",
        "fbx": str(job["fbxAssetPath"]),
    }
    evidence_by_path = {
        item["path"]: item
        for item in evidence
        if isinstance(item, dict) and isinstance(item.get("path"), str)
    }
    if not set(expected_paths.values()) <= evidence_by_path.keys():
        raise ValueError("skin-and-export evidence is missing a required output")

    resolved: dict[str, Path] = {}
    for role, relative_path in expected_paths.items():
        item = evidence_by_path[relative_path]
        path = candidate_contract.path(item["path"])
        if not path.is_file() or candidate_contract.digest(path) != item.get("sha256"):
            raise ValueError(f"skin-and-export output is stale or changed: {role}")
        resolved[role] = path

    report_path = resolved["skinReport"]
    report = candidate_contract.read(report_path)
    construction_path = candidate_contract.path(pipeline["constructionPath"])
    target_source_path = candidate_contract.path(job["targetSourcePath"])
    audits = report.get("audits")
    if (
        report.get("schemaVersion") != 1
        or report.get("productId") != job.get("id")
        or report.get("executionStatus") != "PASS"
        or report.get("qualityDecision") != "UNVERIFIED"
        or report.get("grantsFitAcceptance") is not False
        or report.get("bodyGeometryExported") is not False
        or report.get("unweightedVertices") != 0
        or report.get("targetSourceSha256") != candidate_contract.digest(target_source_path)
        or report.get("constructionSha256") != candidate_contract.digest(construction_path)
        or report.get("weightedBlendPath") != candidate_contract.rel(resolved["weightedBlend"])
        or report.get("weightedBlendSha256") != candidate_contract.digest(resolved["weightedBlend"])
        or report.get("fbxSha256") != candidate_contract.digest(resolved["fbx"])
        or not isinstance(audits, dict)
        or not audits
        or any(not isinstance(item, dict) or item.get("passed") is not True for item in audits.values())
    ):
        raise ValueError("skin-and-export report failed identity, hash, or technical checks")

    return (
        resolved["weightedBlend"],
        resolved["fbx"],
        report,
        int(record.get("sequence", 0)),
    )


def run_hosted_pose_render(
    job_path: Path,
    job: dict[str, Any],
    policy: dict[str, Any],
    prepared: blender_python_env.PreparedEnvironment,
    artifact: Path,
    scene_path: Path | None = None,
) -> dict[str, Any]:
    pose_script = job.get("hostedPoseScript")
    if not pose_script:
        return {"passed": True, "status": "NOT_REQUESTED"}
    if not isinstance(pose_script, str):
        return {
            "passed": False,
            "status": "INVALID",
            "error": "hostedPoseScript must be a string",
        }

    script_path = candidate_contract.path(pose_script)
    blend_path = scene_path or candidate_contract.path(job["blendPath"])
    if not script_path.is_file():
        return {
            "passed": False,
            "status": "MISSING_SCRIPT",
            "error": f"hosted pose script missing: {pose_script}",
        }

    exit_code = run_command(
        [
            *prepared.command_prefix,
            "--background",
            str(blend_path),
            "--python-exit-code",
            "1",
            "--python",
            str(script_path),
            "--",
            "--job",
            str(job_path),
        ],
        artifact / "blender-poses.log",
        prepared.environment,
    )
    pose_paths = required_pose_paths(job, policy)
    missing = [
        value
        for value in pose_paths.values()
        if not candidate_contract.path(value).is_file()
    ]
    return {
        "passed": exit_code == 0 and not missing,
        "status": "PASS" if exit_code == 0 and not missing else "FAIL",
        "script": pose_script,
        "exitCode": exit_code,
        "requiredPoses": list(pose_paths),
        "missingPoses": missing,
    }


def unity_ready_material_roles(job: dict[str, Any]) -> dict[str, str]:
    declared_roles = job["unityReady"].get("materialRoles")
    if isinstance(declared_roles, list):
        material_roles: dict[str, str] = {}
        for item in declared_roles:
            if not isinstance(item, dict):
                raise ValueError("unity-ready materialRoles contains a non-object")
            material = item.get("material")
            role = item.get("role")
            if not isinstance(material, str) or not material:
                raise ValueError(
                    "unity-ready materialRoles contains an invalid material"
                )
            if not isinstance(role, str) or not role:
                raise ValueError("unity-ready materialRoles contains an invalid role")
            if material in material_roles:
                raise ValueError(
                    f"unity-ready materialRoles contains duplicate material: {material}"
                )
            material_roles[material] = role
        return material_roles
    if isinstance(declared_roles, dict):
        return dict(declared_roles)
    raise ValueError("unity-ready materialRoles must be a list or object")


def publish_unity_ready_product_state(
    job: dict[str, Any],
    report: dict[str, Any],
    artifact: Path,
    candidate_manifest_path: Path,
    run_id: str,
) -> Path:
    """Publish the Unity-ready state once, after the candidate manifest is committed.

    The canonical ProductManifest writer verifies the candidate identity. If the
    transition is refused, the tracked Unity-ready evidence is restored byte-for-byte.
    """
    if report.get("unityReadyStatus") != "VERIFIED":
        raise ValueError("cannot record Unity-ready state from an unverified report")

    product_root = candidate_contract.path(job["productRoot"])
    evidence = product_root / "Evidence" / "Unity" / "unity-ready.json"
    staged_evidence = artifact / "unity-ready.json"
    manifest_path = candidate_contract.path(job["productManifestPath"])
    if not manifest_path.is_file():
        raise FileNotFoundError(
            "ProductManifest.json is missing after Unity-ready validation"
        )

    payload = {
        "status": "VERIFIED",
        "multiMaterialSetup": "VERIFIED",
        "modularAvatarSetup": "VERIFIED",
        "ndmfBake": "VERIFIED",
        "reimport": "VERIFIED",
        "targetAvatarAssetPath": job["targetAvatarAssetPath"],
        "materialRoles": unity_ready_material_roles(job),
        "evidencePath": candidate_contract.rel(evidence),
        "evidenceSha256": candidate_contract.digest(staged_evidence),
    }
    intent = {
        "kind": "unity-ready",
        "productId": job["id"],
        "buildRevision": job["buildRevision"],
        "expectedManifestSha256": candidate_contract.digest(manifest_path),
        "payload": payload,
        "candidate": {
            "runId": str(run_id),
            "manifestPath": candidate_contract.rel(candidate_manifest_path),
            "manifestSha256": candidate_contract.digest(candidate_manifest_path),
        },
    }

    previous = evidence.read_bytes() if evidence.is_file() else None
    evidence.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(staged_evidence, evidence)
    try:
        product_manifest_state.apply_update(
            manifest_path=manifest_path,
            job=job,
            intent=intent,
            root=candidate_contract.ROOT,
        )
    except BaseException:
        if previous is None:
            evidence.unlink(missing_ok=True)
        else:
            evidence.write_bytes(previous)
        raise
    return evidence


def skin_binding_summary(mesh_facts: list[dict[str, Any]]) -> dict[str, Any]:
    """Classify whether every mesh is skinned to a scene armature.

    A mesh is bound only when it has vertex groups and an Armature modifier that
    targets an armature object. Anything else is UNRIGGED, so mesh-only input
    (for example a raw TripoSG GLB) cannot pass as a rigged product.
    """
    unrigged = sorted(
        str(fact["name"])
        for fact in mesh_facts
        if not (fact.get("hasVertexGroups") and fact.get("armatureTargets"))
    )
    state = "RIGGED" if mesh_facts and not unrigged else "UNRIGGED"
    return {"riggingState": state, "unriggedMeshObjects": unrigged}


def run_blender_structure_gate(job_path: Path) -> int:
    """Validate the current Blender scene without a legacy job adapter."""
    import bmesh  # type: ignore
    import bpy  # type: ignore

    job = candidate_contract.read(job_path)
    if job.get("schemaVersion") != 2:
        raise ValueError("Blender structure gate requires schemaVersion 2 job")
    artifact_value = job.get("artifactDir")
    if not isinstance(artifact_value, str) or not artifact_value:
        raise ValueError("job.artifactDir is required for Blender structure gate")
    artifact_dir = candidate_contract.path(artifact_value)
    artifact_dir.mkdir(parents=True, exist_ok=True)

    errors: list[str] = []
    warnings: list[str] = []
    metrics = {
        "meshObjects": 0,
        "vertices": 0,
        "triangles": 0,
        "materials": 0,
        "shapeKeys": 0,
        "maxBoneInfluences": 0,
        "nonFiniteValues": 0,
        "degenerateTriangles": 0,
        "nonManifoldEdges": 0,
        "unweightedVertices": 0,
        "weightSumErrors": 0,
        "unriggedMeshObjects": 0,
    }
    mesh_facts: list[dict[str, Any]] = []

    for obj in bpy.data.objects:
        if obj.type != "MESH":
            continue
        metrics["meshObjects"] += 1
        mesh_facts.append(
            {
                "name": obj.name,
                "hasVertexGroups": bool(obj.vertex_groups),
                "armatureTargets": [
                    modifier.object.name
                    for modifier in obj.modifiers
                    if modifier.type == "ARMATURE"
                    and modifier.object is not None
                    and modifier.object.type == "ARMATURE"
                ],
            }
        )
        mesh = obj.data
        metrics["vertices"] += len(mesh.vertices)
        metrics["materials"] += len(mesh.materials)
        metrics["shapeKeys"] += (
            max(0, len(mesh.shape_keys.key_blocks) - 1) if mesh.shape_keys else 0
        )
        mesh.calc_loop_triangles()
        metrics["triangles"] += len(mesh.loop_triangles)

        for vertex in mesh.vertices:
            if not all(math.isfinite(value) for value in vertex.co):
                metrics["nonFiniteValues"] += 1
            groups = [group for group in vertex.groups if group.weight > 1e-8]
            metrics["maxBoneInfluences"] = max(
                metrics["maxBoneInfluences"], len(groups)
            )
            if obj.vertex_groups:
                if not groups:
                    metrics["unweightedVertices"] += 1
                elif abs(sum(group.weight for group in groups) - 1.0) > 1e-4:
                    metrics["weightSumErrors"] += 1

        for uv_layer in mesh.uv_layers:
            for loop in uv_layer.data:
                if not all(math.isfinite(value) for value in loop.uv):
                    metrics["nonFiniteValues"] += 1

        for triangle in mesh.loop_triangles:
            a, b, c = (mesh.vertices[index].co for index in triangle.vertices)
            if (b - a).cross(c - a).length_squared <= 1e-20:
                metrics["degenerateTriangles"] += 1

        bm = bmesh.new()
        bm.from_mesh(mesh)
        metrics["nonManifoldEdges"] += sum(
            1 for edge in bm.edges if not edge.is_manifold
        )
        bm.free()

    rigging = skin_binding_summary(mesh_facts)
    metrics["unriggedMeshObjects"] = len(rigging["unriggedMeshObjects"])
    if metrics["meshObjects"] == 0:
        errors.append("no mesh objects")
    if rigging["unriggedMeshObjects"]:
        errors.append(
            "mesh objects lack armature skin binding (mesh-only input): "
            + ", ".join(rigging["unriggedMeshObjects"])
        )
    if metrics["nonFiniteValues"]:
        errors.append("non-finite geometry or UV values")
    if metrics["degenerateTriangles"]:
        errors.append("degenerate triangles")
    if metrics["unweightedVertices"]:
        errors.append("unweighted vertices")
    if metrics["weightSumErrors"]:
        errors.append("vertex weight sums outside tolerance")
    if metrics["maxBoneInfluences"] > 4:
        errors.append("more than four bone influences")
    if metrics["nonManifoldEdges"]:
        warnings.append("non-manifold edges require visual review")

    candidate_contract.write(
        artifact_dir / "blender.json",
        {
            "passed": not errors,
            "errors": errors,
            "warnings": warnings,
            "metrics": metrics,
            "riggingState": rigging["riggingState"],
            "unriggedMeshObjects": rigging["unriggedMeshObjects"],
            "blenderVersion": bpy.app.version_string,
        },
    )
    return 0 if not errors else 2


def run_candidate(job_path: Path, job: dict[str, Any], policy: dict[str, Any]) -> int:
    artifact = candidate_contract.path(job["artifactDir"])
    candidate = candidate_contract.path(job["candidateDir"])
    release = candidate_contract.path(job["releaseDir"])
    shutil.rmtree(artifact, ignore_errors=True)
    shutil.rmtree(candidate, ignore_errors=True)
    shutil.rmtree(release, ignore_errors=True)
    artifact.mkdir(parents=True)
    run_id = (
        os.environ.get("IMAGE2OUTFIT_RUN_ID")
        or os.environ.get("GITHUB_RUN_ID")
        or candidate_contract.now()
    )
    stages: dict[str, Any] = {}

    toolchain = audit_toolchain.audit(ROOT)
    candidate_contract.write(artifact / "toolchain-source.json", toolchain)
    stages["toolchainSource"] = {
        "passed": toolchain.get("passed") is True,
        "errors": toolchain.get("errors", []),
        "warnings": toolchain.get("warnings", []),
    }

    passed, errors = candidate_contract.license_gate(job)
    stages["license"] = {"passed": passed, "errors": errors}

    blender = find_executable(
        "BLENDER_EXE",
        ("blender",),
        (
            str(ROOT / ".image2outfit" / "blender-4.4.3" / "blender.exe"),
            str(ROOT / ".image2outfit" / "blender" / "blender.exe"),
            r"%ProgramFiles%\Blender Foundation\Blender 4.4\blender.exe",
        ),
    )
    try:
        prepared = blender_python_env.prepare(blender, root=ROOT)
        stages["blenderPython"] = prepared.report
    except Exception as exc:
        stages["blenderPython"] = {"passed": False, "error": str(exc)}
        stages["blenderBuild"] = {"passed": False, "error": "not run"}
        stages["blenderStructure"] = {"passed": False, "error": "not run"}
        prepared = None

    structure_scene: Path | None = None
    if prepared is None:
        build_exit = None
        stages["sewnMeshInput"] = {
            "passed": False,
            "error": "Blender runtime unavailable",
        }
    else:
        build_environment = dict(prepared.environment)
        build_environment["IMAGE2OUTFIT_RUN_ID"] = str(run_id)
        private_build_report = candidate_contract.path(
            ".image2outfit/products/"
            + str(job["id"])
            + "/build/private-build-report.json"
        )
        build_environment["IMAGE2OUTFIT_PRIVATE_BUILD_REPORT_PATH"] = str(
            private_build_report
        )
        build_environment["IMAGE2OUTFIT_BUILD_INVOCATION_ID"] = str(run_id)
        if job.get("garmentPipeline", {}).get("meshSource") == "garmentcode-boxmesh":
            try:
                mesh_path, mesh_sha256, source_sequence = sewn_mesh_exchange(job)
                weighted_blend, exported_fbx, skin_report, skin_sequence = pipeline_skin_export_exchange(job)
            except (OSError, KeyError, TypeError, ValueError) as exc:
                stages["sewnMeshInput"] = {"passed": False, "error": str(exc)}
                build_exit = None
                structure_scene = None
            else:
                build_environment["IMAGE2OUTFIT_SEWN_MESH_PATH"] = str(mesh_path)
                stages["sewnMeshInput"] = {
                    "passed": True,
                    "path": candidate_contract.rel(mesh_path),
                    "sha256": mesh_sha256,
                    "pipelineStageSequence": source_sequence,
                }
                structure_scene = weighted_blend
                stages["skinExportInput"] = {
                    "passed": True,
                    "weightedBlendPath": candidate_contract.rel(weighted_blend),
                    "weightedBlendSha256": candidate_contract.digest(weighted_blend),
                    "fbxPath": candidate_contract.rel(exported_fbx),
                    "fbxSha256": candidate_contract.digest(exported_fbx),
                    "pipelineStageSequence": skin_sequence,
                    "fitDisposition": skin_report.get("qualityDecision"),
                    "grantsFitAcceptance": skin_report.get("grantsFitAcceptance"),
                }
                build_exit = 0
                candidate_contract.write(
                    artifact / "blender-build.json",
                    {
                        "passed": True,
                        "source": "checkpoint-skin-and-export",
                        "weightedBlendPath": candidate_contract.rel(weighted_blend),
                        "weightedBlendSha256": candidate_contract.digest(weighted_blend),
                        "fbxPath": candidate_contract.rel(exported_fbx),
                        "fbxSha256": candidate_contract.digest(exported_fbx),
                        "pipelineStageSequence": skin_sequence,
                        "fitDisposition": skin_report.get("qualityDecision"),
                        "grantsFitAcceptance": False,
                    },
                )
        else:
            stages["sewnMeshInput"] = {"passed": True, "status": "NOT_REQUIRED"}
            structure_scene = candidate_contract.path(job["blendPath"])
            build_exit = run_command(
                [
                    *prepared.command_prefix,
                    "--background",
                    "--python-exit-code",
                    "1",
                    "--python",
                    str(ROOT / "tools" / "render_evidence_bootstrap.py"),
                    "--python",
                    str(candidate_contract.path(job["buildScript"])),
                    "--",
                    "--job",
                    str(job_path),
                ],
                artifact / "blender-build.log",
                build_environment,
            )
    stages["blenderBuild"] = {
        "passed": prepared is not None
        and stages["sewnMeshInput"].get("passed") is True
        and build_exit == 0
        and structure_scene is not None
        and structure_scene.is_file()
        and candidate_contract.path(job["fbxAssetPath"]).is_file(),
        "exitCode": build_exit,
    }

    if stages["blenderBuild"]["passed"]:
        stages["hostedPose"] = run_hosted_pose_render(
            job_path,
            job,
            policy,
            prepared,
            artifact,
            structure_scene,
        )
    else:
        stages["hostedPose"] = {"passed": False, "error": "not run"}

    if stages["blenderBuild"]["passed"]:
        gate_exit = run_command(
            [
                *prepared.command_prefix,
                "--background",
                str(structure_scene),
                "--python-exit-code",
                "1",
                "--python",
                str(Path(__file__).resolve()),
                "--",
                "--mode",
                "blender-structure",
                "--job",
                str(job_path),
            ],
            artifact / "blender-gate.log",
            prepared.environment,
        )
        blender_report = candidate_contract.read(artifact / "blender.json")
        expected_blender = toolchain.get("blender", {}).get("expected")
        stages["blenderStructure"] = {
            "passed": gate_exit == 0
            and blender_report.get("passed") is True
            and blender_report.get("blenderVersion") == expected_blender,
            "exitCode": gate_exit,
            "expectedVersion": expected_blender,
            "actualVersion": blender_report.get("blenderVersion"),
        }
    else:
        stages["blenderStructure"] = {"passed": False, "error": "not run"}

    if stages["blenderStructure"]["passed"]:
        unity = find_unity()
        unity_exit = run_command(
            [
                unity,
                "-batchmode",
                "-projectPath",
                str(ROOT),
                "-executeMethod",
                "Image2Outfit.Editor.Pipeline.RunStatic",
                "-image2outfitJob",
                str(job_path),
                "-logFile",
                str(artifact / "unity.log"),
            ],
            artifact / "unity-process.log",
        )
        unity_report = candidate_contract.read(artifact / "unity.json")
        stages["unityStatic"] = {
            "passed": unity_exit == 0
            and unity_report.get("passed") is True
            and unity_report.get("targetValidated") is True
            and unity_report.get("toolchainValidated") is True
            and unity_report.get("modularAvatarValidated") is True,
            "exitCode": unity_exit,
            "toolchainValidated": unity_report.get("toolchainValidated") is True,
            "modularAvatarValidated": unity_report.get("modularAvatarValidated")
            is True,
        }
    else:
        stages["unityStatic"] = {"passed": False, "error": "not run"}

    unity_setup = ROOT / "config" / "products" / str(job["id"]) / "unity-setup.json"
    if stages["unityStatic"]["passed"] and unity_setup.is_file():
        stages["unityPlayMode"] = run_play_check(job_path, artifact)

    unity_ready_report: dict[str, Any] = {}
    if stages["unityStatic"]["passed"] and isinstance(job.get("unityReady"), dict):
        immutable_before = {
            "fbx": candidate_contract.digest(
                candidate_contract.path(job["fbxAssetPath"])
            ),
            "targetAvatar": candidate_contract.digest(
                candidate_contract.path(job["targetAvatarAssetPath"])
            ),
        }
        material_exit = run_command(
            [
                unity,
                "-batchmode",
                "-projectPath",
                str(ROOT),
                "-executeMethod",
                "GenWorks.Editor.GenWorksMaterialExtractor.RunFromCommandLine",
                "-image2outfitJob",
                str(job_path),
                "-image2outfitArtifactDir",
                str(artifact),
                "-logFile",
                str(artifact / "unity-materials.log"),
            ],
            artifact / "unity-materials-process.log",
        )
        material_report = candidate_contract.read(artifact / "materials.json")
        minimum_materials = int(job["unityReady"].get("minimumDistinctMaterials", 1))
        material_assets = material_report.get("materialAssets", [])
        stages["unityMaterials"] = {
            "passed": (
                material_exit == 0
                and material_report.get("passed") is True
                and isinstance(material_assets, list)
                and len(material_assets) >= minimum_materials
            ),
            "exitCode": material_exit,
            "materialAssets": material_assets
            if isinstance(material_assets, list)
            else [],
            "errors": material_report.get("errors", []),
        }

        if stages["unityMaterials"]["passed"]:
            ready_exit = run_command(
                [
                    unity,
                    "-batchmode",
                    "-projectPath",
                    str(ROOT),
                    "-executeMethod",
                    "Image2Outfit.Editor.Pipeline.RunUnityReady",
                    "-image2outfitJob",
                    str(job_path),
                    "-logFile",
                    str(artifact / "unity-ready.log"),
                ],
                artifact / "unity-ready-process.log",
            )
            unity_ready_report = candidate_contract.read(artifact / "unity-ready.json")
            stages["unityReady"] = {
                "passed": (
                    ready_exit == 0
                    and unity_ready_report.get("passed") is True
                    and unity_ready_report.get("unityReadyStatus") == "VERIFIED"
                    and unity_ready_report.get("multiMaterialValidated") is True
                    and unity_ready_report.get("modularAvatarValidated") is True
                    and unity_ready_report.get("reimportValidated") is True
                ),
                "exitCode": ready_exit,
                "status": unity_ready_report.get("unityReadyStatus"),
                "multiMaterialValidated": unity_ready_report.get(
                    "multiMaterialValidated"
                )
                is True,
                "modularAvatarValidated": unity_ready_report.get(
                    "modularAvatarValidated"
                )
                is True,
                "reimportValidated": unity_ready_report.get("reimportValidated")
                is True,
                "metrics": unity_ready_report.get("metrics", {}),
                "errors": unity_ready_report.get("errors", []),
            }
        else:
            stages["unityReady"] = {"passed": False, "error": "material setup failed"}

        immutable_after = {
            "fbx": candidate_contract.digest(
                candidate_contract.path(job["fbxAssetPath"])
            ),
            "targetAvatar": candidate_contract.digest(
                candidate_contract.path(job["targetAvatarAssetPath"])
            ),
        }
        stages["unitySourceImmutability"] = {
            "passed": immutable_before == immutable_after,
            "before": immutable_before,
            "after": immutable_after,
        }
        if (
            stages["unityReady"]["passed"]
            and stages["unitySourceImmutability"]["passed"]
        ):
            # The canonical ProductManifest publish is deferred until the
            # candidate manifest is materialized; nothing tracked is written here.
            stages["unityReadyProductState"] = {
                "passed": True,
                "status": "PENDING_CANDIDATE_COMMIT",
            }
        else:
            stages["unityReadyProductState"] = {
                "passed": False,
                "error": "Unity-ready verification did not pass",
            }

    if stages["unityStatic"]["passed"]:
        resolved_toolchain = audit_toolchain.audit(ROOT, require_unity_lock=True)
        candidate_contract.write(
            artifact / "toolchain-resolved.json", resolved_toolchain
        )
        stages["toolchainResolved"] = {
            "passed": resolved_toolchain.get("passed") is True,
            "unityPackageLockPresent": resolved_toolchain.get("unityPackageLockPresent")
            is True,
            "errors": resolved_toolchain.get("errors", []),
        }
    else:
        stages["toolchainResolved"] = {"passed": False, "error": "not run"}

    preview_passed, previews = (
        candidate_contract.preview_gate(job, policy)
        if stages["unityStatic"]["passed"]
        else (False, {})
    )
    stages["previewSet"] = {"passed": preview_passed, "views": previews}
    technical_pass = all(value.get("passed") is True for value in stages.values())

    candidate_manifest_path = candidate / "candidate-manifest.json"
    if technical_pass:
        copied = []
        for source in candidate_contract.candidate_files(job, policy):
            destination = (
                candidate / "UnityAssets" / source.relative_to(ROOT / "Assets")
            )
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            copied.append(destination)
        for view, value in job["previewPaths"].items():
            source = candidate_contract.path(value)
            destination = candidate / "Preview" / f"{view}.png"
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            copied.append(destination)
        if isinstance(job.get("unityReady"), dict):
            for report_name in ("materials.json", "unity-ready.json"):
                source = artifact / report_name
                if not source.is_file():
                    raise FileNotFoundError(
                        f"Unity-ready evidence missing after successful gate: {report_name}"
                    )
                destination = candidate / "Evidence" / report_name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
                copied.append(destination)
        candidate_contract.write(
            candidate_manifest_path,
            {
                "schemaVersion": 2,
                "kind": "image2outfit-candidate",
                "jobId": job["id"],
                "productName": job["productName"],
                "adapterId": job["adapterId"],
                "runId": str(run_id),
                "createdAt": candidate_contract.now(),
                "sourceCommit": os.environ.get("GITHUB_SHA", "local"),
                "inputHashes": candidate_contract.inputs(job_path, job),
                "files": candidate_contract.manifest(copied, candidate),
                "unityReady": (
                    {
                        "status": unity_ready_report.get("unityReadyStatus"),
                        "multiMaterialSetup": (
                            "VERIFIED"
                            if unity_ready_report.get("multiMaterialValidated") is True
                            else "UNVERIFIED"
                        ),
                        "modularAvatarSetup": (
                            "VERIFIED"
                            if unity_ready_report.get("modularAvatarValidated") is True
                            else "UNVERIFIED"
                        ),
                        "ndmfBake": (
                            "VERIFIED"
                            if unity_ready_report.get("modularAvatarValidated") is True
                            else "UNVERIFIED"
                        ),
                        "reimport": (
                            "VERIFIED"
                            if unity_ready_report.get("reimportValidated") is True
                            else "UNVERIFIED"
                        ),
                        "targetAvatarAssetPath": job["targetAvatarAssetPath"],
                        "evidencePath": (
                            candidate_contract.rel(
                                candidate_contract.path(job["productRoot"])
                                / "Evidence"
                                / "Unity"
                                / "unity-ready.json"
                            )
                        ),
                        "metrics": unity_ready_report.get("metrics", {}),
                    }
                    if isinstance(job.get("unityReady"), dict)
                    else {"status": "NOT_REQUESTED"}
                ),
                "releaseDecision": "REVIEW_REQUIRED",
            },
        )
        if (
            stages.get("unityReadyProductState", {}).get("status")
            == "PENDING_CANDIDATE_COMMIT"
        ):
            try:
                evidence_path = publish_unity_ready_product_state(
                    job, unity_ready_report, artifact, candidate_manifest_path, run_id
                )
                stages["unityReadyProductState"] = {
                    "passed": True,
                    "evidencePath": candidate_contract.rel(evidence_path),
                    "evidenceSha256": candidate_contract.digest(evidence_path),
                }
            except (OSError, ValueError, KeyError, RuntimeError) as exc:
                # Refused publish: the candidate is not reviewable, so withdraw it.
                stages["unityReadyProductState"] = {"passed": False, "error": str(exc)}
                candidate_manifest_path.unlink(missing_ok=True)
                technical_pass = False

    decision = "REVIEW_REQUIRED" if technical_pass else "NO-GO"
    candidate_contract.write(
        artifact / "audit.json",
        {
            "schemaVersion": 2,
            "phase": "candidate",
            "jobId": job["id"],
            "adapterId": job["adapterId"],
            "checkedAt": candidate_contract.now(),
            "decision": decision,
            "releaseEligible": False,
            "stages": stages,
            "candidateManifest": (
                candidate_contract.rel(candidate_manifest_path)
                if candidate_manifest_path.is_file()
                else None
            ),
            "candidateManifestSha256": (
                candidate_contract.digest(candidate_manifest_path)
                if candidate_manifest_path.is_file()
                else None
            ),
            "note": (
                "Technical validity is not product approval. Visual, pose and "
                "VRChat runtime evidence are mandatory."
            ),
        },
    )
    return 0 if technical_pass else 2


def parse_args() -> argparse.Namespace:
    args = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("blender-structure",), required=True)
    parser.add_argument("--job", required=True)
    return parser.parse_args(args)


def main() -> int:
    options = parse_args()
    try:
        return run_blender_structure_gate(Path(options.job).resolve())
    except Exception as exc:
        print(f"image2outfit technical candidate: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
