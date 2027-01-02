"""Product build entry: flat haori pattern -> multi-pose GPU drape -> fitted skin -> FBX, previews.

Runs inside Blender and drives the stages in tools/haori/. The cloth solver needs NVIDIA Warp, which
is not a Blender package, so the numeric stages run in a local virtual environment made with uv.

  blender -b -P tools/build_wamodern_haori_shiroino.py -- --job config/products/<slug>/job.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]
STAGES = ROOT / "tools" / "haori"
VENV = ROOT / ".image2outfit" / "oss-runtimes" / "haori-warp-venv"
PACKAGES = ("warp-lang==1.20.1", "numpy==2.5.5", "scipy==1.18.1", "pillow==13.0.0")
BODY_FBX = ROOT / "Assets" / "SiroinoWorks" / "SiroinoSotai" / "FBX" / "SiroinoSotai_PC.fbx"


def python() -> str:
    exe = VENV / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if not exe.is_file():
        subprocess.run(["uv", "venv", "--python", "3.12", str(VENV)], check=True)
        subprocess.run(["uv", "pip", "install", "--python", str(exe), *PACKAGES], check=True)
    return str(exe)


def stage(*command: object) -> None:
    # The candidate pipeline points PYTHONPATH at Blender's own packages, which break the virtual environment.
    environment = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    subprocess.run([str(part) for part in command], check=True, env=environment)


def digest(*paths: Path) -> str:
    h = hashlib.sha256()
    for p in paths:
        h.update(p.read_bytes())
    return h.hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", type=Path, required=True)
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1 :])
    job = json.loads(a.job.read_text(encoding="utf-8"))
    out = ROOT / ".image2outfit" / "products" / job["id"] / "build"
    out.mkdir(parents=True, exist_ok=True)
    spec = ROOT / "config" / "products" / job["id"] / "pattern"
    pattern, fabric = spec / "haori_flat_pattern.json", spec / "fabric.json"
    body, sim, fit, tex = (out / n for n in ("body.npz", "sim.npz", "fit.npz", "atlas.png"))
    py = python()

    # The drape is the slow stage; reuse it only when every input is byte-identical.
    key = digest(BODY_FBX, pattern, fabric, *(STAGES / n for n in ("blender_body.py", "pattern.py", "sim.py")))
    stamp = out / "sim.sha256"
    if not (sim.is_file() and stamp.is_file() and stamp.read_text() == key):
        stage(bpy.app.binary_path, "-b", "--factory-startup", "--python-exit-code", "1",
              "-P", STAGES / "blender_body.py", "--", BODY_FBX, body)
        stage(py, STAGES / "sim.py", "--body", body, "--pattern", pattern, "--fabric", fabric, "--out", sim)
        stamp.write_text(key)
    stage(py, STAGES / "fit.py", "--sim", sim, "--body", body, "--pattern", pattern, "--smooth", "6.4", "--out", fit)
    stage(py, STAGES / "texture.py", pattern, tex)

    product = ROOT / job["productRoot"]
    clearance_args = []
    if "surfaceClearance" in job:
        clearance = job["surfaceClearance"]
        clearance_args = [
            "--surface-corrections", ROOT / clearance["path"],
            "--surface-sha256", clearance["sha256"],
            "--surface-source-fbx", clearance["sourceFbxSha256"],
        ]
        for refinement in clearance.get("refinements", []):
            clearance_args.extend([
                "--surface-refinement", str(ROOT / refinement["path"]),
                refinement["sha256"], refinement["sourceFbxSha256"],
                str(refinement.get("maxMoveMm", 4)),
            ])
    if "forearmFit" in job:
        fit_field = job["forearmFit"]
        clearance_args.extend([
            "--forearm-fit", str(ROOT / fit_field["path"]),
            fit_field["sha256"], fit_field["sourceFbxSha256"],
        ])
    sys.argv = [
        "blender_build.py", "--", "--fbx", str(BODY_FBX), "--fit", str(fit), "--pattern", str(pattern),
        "--texture", str(tex), "--out", str(out), "--tag", "review",
        "--fbx-out", str(ROOT / job["fbxAssetPath"]), "--blend-out", str(ROOT / job["blendPath"]),
        "--texture-out", str(product / "Textures" / "Haori_BaseColor.png"),
        "--previews", str(product / "Previews"),
        *map(str, clearance_args),
    ]
    runpy.run_path(str(STAGES / "blender_build.py"), run_name="__main__")
    evidence = product / "Evidence"
    evidence.mkdir(exist_ok=True)
    shutil.copyfile(out / "metrics_review.json", evidence / "drape-metrics.json")


main()
