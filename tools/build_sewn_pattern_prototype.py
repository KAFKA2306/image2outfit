"""Import a hash-bound GarmentCode sewn surface into an editable Blender prototype.

This stage deliberately reports unweighted/untested geometry as rejected. It does
not substitute a body shell for the submitted pattern or claim product fit.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def resolve(value):
    path = (ROOT / value).resolve()
    if ROOT not in path.parents:
        raise ValueError(f"Path escapes repository: {value}")
    return path


def add_prototype_edge_trim(mesh, job, pieces, recipe):
    """Build explicit bevelled trim on declared open panel edges only.

    This is a visual prototype aid. It does not add seam allowance or establish
    collision, fit, construction, or runtime acceptance.
    """
    spec = recipe.get("prototypeEdgeTrim")
    if spec is None:
        return {"applied": False, "reason": "not-declared"}
    if not isinstance(spec, dict):
        raise ValueError("prototypeEdgeTrim must be an object")
    if spec.get("enabled") is False:
        return {"applied": False, "reason": "disabled-unmapped-panel-boundaries"}
    piece_ids = spec.get("pieceIds")
    if not isinstance(piece_ids, list) or not piece_ids or not set(piece_ids) <= set(pieces):
        raise ValueError("prototypeEdgeTrim pieceIds must name existing canonical pieces")
    radius = float(spec.get("bevelRadiusM", 0.0))
    color = spec.get("baseColorLinearRgb")
    if not (0.0001 <= radius <= 0.005):
        raise ValueError("prototypeEdgeTrim bevelRadiusM must be between 0.1 and 5 mm")
    if (not isinstance(color, list) or len(color) != 3
            or any(not isinstance(channel, (int, float)) or not 0 <= channel <= 1 for channel in color)):
        raise ValueError("prototypeEdgeTrim baseColorLinearRgb must be three channels in [0, 1]")

    edge_faces = {}
    for face_index, face in enumerate(mesh["faces"]):
        owner = mesh["facePieceIds"][face_index]
        for offset, first in enumerate(face):
            second = face[(offset + 1) % len(face)]
            edge = tuple(sorted((int(first), int(second))))
            edge_faces.setdefault(edge, []).append(owner)
    boundaries = {piece_id: set() for piece_id in piece_ids}
    for edge, adjacent_owners in edge_faces.items():
        if len(adjacent_owners) == 1 and adjacent_owners[0] in boundaries:
            boundaries[adjacent_owners[0]].add(edge)

    material = bpy.data.materials.new(str(spec.get("name", "lilac-edge-trim-prototype")))
    material.use_nodes = True
    shader = material.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Roughness"].default_value = float(spec.get("roughness", 0.5))
    shader.inputs["Metallic"].default_value = float(spec.get("metallic", 0.0))
    material["evidenceBoundary"] = spec.get("evidenceBoundary", "Prototype visual hypothesis; not approved trim or fit.")

    audits = {}
    for piece_id, edges in boundaries.items():
        if not edges:
            audits[piece_id] = {"boundaryEdgeCount": 0, "polylineCount": 0}
            continue
        adjacency = {}
        remaining = set(edges)
        for first, second in edges:
            adjacency.setdefault(first, set()).add(second)
            adjacency.setdefault(second, set()).add(first)
        chains = []
        while remaining:
            degrees = {vertex: sum(tuple(sorted((vertex, other))) in remaining for other in neighbors)
                       for vertex, neighbors in adjacency.items()}
            endpoints = sorted(vertex for vertex, degree in degrees.items() if degree == 1)
            start = endpoints[0] if endpoints else min(min(edge) for edge in remaining)
            chain = [start]
            current = start
            while True:
                choices = sorted(other for other in adjacency.get(current, ())
                                 if tuple(sorted((current, other))) in remaining)
                if not choices:
                    break
                following = choices[0]
                remaining.remove(tuple(sorted((current, following))))
                chain.append(following)
                current = following
                if current == start:
                    break
            if len(chain) >= 2:
                chains.append(chain)

        curve = bpy.data.curves.new(f"{job['id']}-{piece_id}-prototype-piping", "CURVE")
        curve.dimensions = "3D"
        curve.resolution_u = 1
        curve.bevel_depth = radius
        curve.bevel_resolution = 2
        curve.use_fill_caps = True
        for chain in chains:
            spline = curve.splines.new("POLY")
            spline.points.add(len(chain) - 1)
            for point, vertex_index in zip(spline.points, chain):
                point.co = (*mesh["vertices"][vertex_index], 1)
        trim = bpy.data.objects.new(f"{job['id']}-prototype-piping-{piece_id}", curve)
        bpy.context.collection.objects.link(trim)
        trim.data.materials.append(material)
        bpy.ops.object.select_all(action="DESELECT")
        bpy.context.view_layer.objects.active = trim
        trim.select_set(True)
        bpy.ops.object.convert(target="MESH")
        trim = bpy.context.view_layer.objects.active
        trim["prototypeRole"] = "unfitted-prototype-edge-trim"
        trim["canonicalPieceIds"] = json.dumps(pieces)
        ownership = trim.data.attributes.new("canonical_piece_index", "INT", "FACE")
        owner_index = pieces.index(piece_id)
        for item in ownership.data:
            item.value = owner_index
        # Preserve attachment to the sewn edge across cloth component splitting.
        # Independent nearest-body weights can detach trim from its cloth surface.
        from mathutils import Vector
        bindings = []
        segments = [(a, b, Vector(mesh["vertices"][a]), Vector(mesh["vertices"][b]))
                    for a, b in sorted(edges)]
        for vertex in trim.data.vertices:
            best = None
            for a, b, first, second in segments:
                direction = second - first
                if direction.length_squared <= 1e-16:
                    raise ValueError("Prototype piping contains a zero-length source edge")
                fraction = max(0.0, min(1.0, (vertex.co-first).dot(direction)/direction.length_squared))
                offset = vertex.co - first.lerp(second, fraction)
                record = (offset.length_squared, a, b, fraction, list(offset), list(direction))
                if best is None or record[0] < best[0]:
                    best = record
            bindings.append({"first": best[1], "second": best[2], "fraction": best[3],
                             "restOffset": best[4], "restDirection": best[5]})
        trim["prototypeTrimBindings"] = json.dumps(bindings)
        trim["prototypeTrimPieceId"] = piece_id
        trim.select_set(False)
        audits[piece_id] = {
            "boundaryEdgeCount": len(edges),
            "polylineCount": len(chains),
            "meshVertexCount": len(trim.data.vertices),
            "bindingMethod": "canonical-sewn-edge-interpolation",
            "grantsFitAcceptance": False,
        }
    return {
        "applied": True,
        "materialName": material.name,
        "bevelRadiusM": radius,
        "pieceAudits": audits,
        "grantsFitAcceptance": False,
        "evidenceBoundary": spec.get("evidenceBoundary", "Prototype visual hypothesis; not approved trim or fit."),
    }


def add_prototype_surface_motifs(mesh, job, recipe):
    """Place provisional plastron and elbow quilting on the sewn garment surface."""
    spec = recipe.get("prototypeSurfaceMotifs")
    if spec is None:
        return {"applied": False, "reason": "not-declared"}
    if not isinstance(spec, dict):
        raise ValueError("prototypeSurfaceMotifs must be an object")

    from mathutils import Vector
    from mathutils.bvhtree import BVHTree

    points = [Vector(value) for value in mesh["vertices"]]
    owners = mesh["facePieceIds"]

    def locator(piece_ids):
        faces = []
        selected = set(piece_ids)
        face_owners = []
        for face, owner in zip(mesh["faces"], owners):
            if owner not in selected or len(face) != 3:
                continue
            center_y = sum(points[index].y for index in face) / 3
            if center_y < -0.004:
                faces.append(face)
                face_owners.append(owner)
        if not faces:
            raise ValueError(f"No front-facing garment triangles for {sorted(selected)}")
        return BVHTree.FromPolygons(points, faces, all_triangles=True), face_owners

    def surface_point(locator_value, x, z, query_y, offset):
        tree, face_owners = locator_value
        origin = Vector((x, query_y, z))
        result = tree.ray_cast(origin, Vector((0.0, 1.0, 0.0)), 0.5)
        if result is None or result[0] is None:
            raise ValueError(f"Prototype motif ray missed front panel at x={x:.4f}, z={z:.4f}")
        location, normal, face_index, _distance = result
        if location.y >= -0.002 or normal.y > -0.05:
            raise ValueError("Prototype motif ray did not hit an outward-facing front surface")
        return location + normal.normalized() * offset, face_owners[face_index]

    def bind_piece_ownership(obj, piece_ids, face_piece_ids):
        obj["canonicalPieceIds"] = json.dumps(piece_ids)
        ownership = obj.data.attributes.new("canonical_piece_index", "INT", "FACE")
        piece_indices = {piece_id: index for index, piece_id in enumerate(piece_ids)}
        for face, piece_id in zip(ownership.data, face_piece_ids):
            face.value = piece_indices[piece_id]
        obj["prototypeRole"] = "unfitted-unweighted-sewn-pattern"

    color = spec.get("baseColorLinearRgb")
    if (not isinstance(color, list) or len(color) != 3
            or any(not isinstance(channel, (int, float)) or not 0 <= channel <= 1 for channel in color)):
        raise ValueError("prototypeSurfaceMotifs baseColorLinearRgb must be three channels in [0, 1]")
    material = bpy.data.materials.new(str(spec.get("materialName", "lilac-surface-motif-hypothesis")))
    material.use_nodes = True
    shader = material.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Roughness"].default_value = float(spec.get("roughness", 0.55))
    shader.inputs["Metallic"].default_value = float(spec.get("metallic", 0.0))
    material["evidenceBoundary"] = spec.get(
        "evidenceBoundary", "Unfitted surface-placement hypothesis; appearance acceptance remains pending."
    )

    plastron = spec.get("plastron")
    if not isinstance(plastron, dict):
        raise ValueError("prototypeSurfaceMotifs plastron must be an object")
    start = plastron.get("pathStartXZ")
    end = plastron.get("pathEndXZ")
    sample_count = int(plastron.get("sampleCount", 32))
    half_width = float(plastron.get("halfWidthM", 0.018))
    surface_offset = float(plastron.get("surfaceOffsetM", 0.0015))
    if (not isinstance(start, list) or len(start) != 2
            or not isinstance(end, list) or len(end) != 2
            or sample_count < 4 or not 0.001 <= half_width <= 0.04
            or not 0.0002 <= surface_offset <= 0.005):
        raise ValueError("Invalid prototype plastron path, width, or surface offset")
    front_tree = locator(plastron.get("hostPieceIds", []))
    dx, dz = float(end[0]) - float(start[0]), float(end[1]) - float(start[1])
    length = (dx * dx + dz * dz) ** 0.5
    if length <= 0.02:
        raise ValueError("Prototype plastron path is too short")
    normal_x, normal_z = -dz / length, dx / length
    band_vertices = []
    band_sample_owners = []
    for index in range(sample_count + 1):
        fraction = index / sample_count
        center_x = float(start[0]) + dx * fraction
        center_z = float(start[1]) + dz * fraction
        for side in (-1.0, 1.0):
            x = center_x + normal_x * half_width * side
            z = center_z + normal_z * half_width * side
            point, owner = surface_point(
                front_tree, x, z, float(plastron.get("frontQueryYM", -0.16)), surface_offset
            )
            band_vertices.append(list(point))
            band_sample_owners.append(owner)
    band_faces = []
    band_face_owners = []
    preferred_owner = "jacket-overlap-front"
    cross_owner_transition_quads = []
    for index in range(sample_count):
        first = index * 2
        quad = (first, first + 1, first + 3, first + 2)
        quad_owners = {band_sample_owners[item] for item in quad}
        if len(quad_owners) > 1:
            cross_owner_transition_quads.append(index)
        owner = preferred_owner if preferred_owner in quad_owners else next(iter(quad_owners))
        band_faces.append(quad)
        band_face_owners.append(owner)
    band_data = bpy.data.meshes.new(f"{job['id']}-prototype-plastron-surface")
    band_data.from_pydata(band_vertices, [], band_faces)
    band_data.update()
    band = bpy.data.objects.new(f"{job['id']}-prototype-plastron-hypothesis", band_data)
    bpy.context.collection.objects.link(band)
    band.data.materials.append(material)
    band_pieces = sorted(set(band_face_owners))
    bind_piece_ownership(band, band_pieces, band_face_owners)
    band["prototypeRole"] = "unfitted-unweighted-sewn-pattern"
    band["canonicalHostPieceIds"] = json.dumps(plastron["hostPieceIds"])
    band["uvStatus"] = "NOT_CREATED"

    # A narrow centerline accent reads as piping in the wear render. Keep the
    # panel surface as a distinct, broad hypothesis and add visible closures
    # so this feature can be reviewed as a plastron rather than inferred from
    # a colored seam. These meshes remain unweighted until the skin/export
    # stage and confer no fit or appearance acceptance.
    panel_color = plastron.get("baseColorLinearRgb", [0.70, 0.59, 0.82])
    if (not isinstance(panel_color, list) or len(panel_color) != 3
            or any(not isinstance(channel, (int, float)) or not 0 <= channel <= 1 for channel in panel_color)):
        raise ValueError("prototype plastron baseColorLinearRgb must be three channels in [0, 1]")
    panel_material = bpy.data.materials.new(str(plastron.get("materialName", "lilac-plastron-hypothesis")))
    panel_material.use_nodes = True
    panel_shader = panel_material.node_tree.nodes.get("Principled BSDF")
    panel_shader.inputs["Base Color"].default_value = (*panel_color, 1)
    panel_shader.inputs["Roughness"].default_value = float(plastron.get("roughness", 0.48))
    panel_material["evidenceBoundary"] = "Visible panel placement hypothesis only; fit and design are unapproved."
    band.data.materials.clear()
    band.data.materials.append(panel_material)

    fastener_spec = plastron.get("fasteners", {})
    fractions = fastener_spec.get("pathFractions", [0.22, 0.48, 0.74, 0.94])
    radius = float(fastener_spec.get("radiusM", 0.005))
    depth = float(fastener_spec.get("depthM", 0.002))
    fastener_offset = float(fastener_spec.get("surfaceOffsetM", 0.004))
    if (not isinstance(fractions, list) or not fractions
            or any(not isinstance(value, (int, float)) or not 0.08 <= value <= 0.98 for value in fractions)
            or not 0.002 <= radius <= 0.012 or not 0.0005 <= depth <= 0.005
            or not 0.001 <= fastener_offset <= 0.008):
        raise ValueError("Invalid prototype plastron fastener dimensions or path fractions")
    hardware_color = fastener_spec.get("baseColorLinearRgb", [0.43, 0.31, 0.16])
    if (not isinstance(hardware_color, list) or len(hardware_color) != 3
            or any(not isinstance(channel, (int, float)) or not 0 <= channel <= 1 for channel in hardware_color)):
        raise ValueError("prototype fastener baseColorLinearRgb must be three channels in [0, 1]")
    hardware_material = bpy.data.materials.new(str(fastener_spec.get("materialName", "plastron-fastener-hypothesis")))
    hardware_material.use_nodes = True
    hardware_shader = hardware_material.node_tree.nodes.get("Principled BSDF")
    hardware_shader.inputs["Base Color"].default_value = (*hardware_color, 1)
    hardware_shader.inputs["Metallic"].default_value = float(fastener_spec.get("metallic", 0.65))
    hardware_shader.inputs["Roughness"].default_value = float(fastener_spec.get("roughness", 0.32))
    fastener_audits = []
    for index, fraction in enumerate(fractions):
        center_x = float(start[0]) + dx * float(fraction)
        center_z = float(start[1]) + dz * float(fraction)
        center, owner = surface_point(
            front_tree, center_x, center_z,
            float(plastron.get("frontQueryYM", -0.16)), fastener_offset,
        )
        bpy.ops.mesh.primitive_uv_sphere_add(
            segments=16, ring_count=8, radius=1, location=center,
        )
        fastener = bpy.context.object
        fastener.name = f"{job['id']}-prototype-plastron-fastener-{index + 1}"
        fastener.scale = (radius, depth, radius)
        fastener.data.materials.append(hardware_material)
        bind_piece_ownership(fastener, [owner], [owner] * len(fastener.data.polygons))
        fastener_audits.append({"object": fastener.name, "pathFraction": float(fraction),
                                "hostPieceId": owner, "centerM": list(center),
                                "radiusM": radius, "depthM": depth,
                                "grantsFitOrAppearanceAcceptance": False})

    # Add one visible bridge across the overlap itself. The round studs above
    # are decorative; this bounded bar is the retained closure hypothesis and
    # must have sampled vertices on both canonical front panels. Keeping this
    # fail-closed prevents a button-only plastron from being mislabeled as a
    # fastening when the overlap moves in a later construction revision.
    bridge = fastener_spec.get("retainedBridge")
    bridge_audit = None
    if bridge is not None:
        if not isinstance(bridge, dict):
            raise ValueError("prototype retainedBridge must be an object")
        bridge_fraction = float(bridge.get("pathFraction", 0.5))
        bridge_length = float(bridge.get("lengthM", 0.032))
        bridge_width = float(bridge.get("widthM", 0.012))
        bridge_thickness = float(bridge.get("thicknessM", 0.0025))
        bridge_offset = float(bridge.get("surfaceOffsetM", 0.006))
        expected_hosts = bridge.get("requiredHostPieceIds")
        if (not 0.08 <= bridge_fraction <= 0.98
                or not 0.01 <= bridge_length <= 0.06
                or not 0.004 <= bridge_width <= 0.024
                or not 0.0005 <= bridge_thickness <= 0.006
                or not 0.001 <= bridge_offset <= 0.01
                or not isinstance(expected_hosts, list) or len(set(expected_hosts)) != 2):
            raise ValueError("Invalid retained closure bridge dimensions or hosts")
        tangent = Vector((dx / length, 0.0, dz / length))
        across = Vector((normal_x, 0.0, normal_z))
        center_x = float(start[0]) + dx * bridge_fraction
        center_z = float(start[1]) + dz * bridge_fraction
        corners = []
        corner_owners = []
        for along, side in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            xz = (Vector((center_x, 0.0, center_z))
                  + tangent * (along * bridge_length / 2)
                  + across * (side * bridge_width / 2))
            point, owner = surface_point(
                front_tree, xz.x, xz.z,
                float(plastron.get("frontQueryYM", -0.16)), bridge_offset,
            )
            corners.append(point)
            corner_owners.append(owner)
        observed_hosts = sorted(set(corner_owners))
        if not set(expected_hosts).issubset(observed_hosts):
            raise ValueError(
                "Retained closure bridge does not cross both declared panels: "
                f"expected={sorted(expected_hosts)}, observed={observed_hosts}"
            )
        # A shallow solid bar reads as a small textile clasp and remains above
        # the two cloth layers. Coordinates already include the measured ray
        # hit and explicit normal clearance; no surface is substituted.
        bridge_vertices = [list(point) for point in corners]
        bridge_vertices.extend([[point.x, point.y + bridge_thickness, point.z]
                                for point in corners])
        bridge_faces = [
            (0, 1, 2, 3), (7, 6, 5, 4),
            (0, 4, 5, 1), (1, 5, 6, 2),
            (2, 6, 7, 3), (3, 7, 4, 0),
        ]
        bridge_data = bpy.data.meshes.new(f"{job['id']}-prototype-retained-closure")
        bridge_data.from_pydata(bridge_vertices, [], bridge_faces)
        bridge_data.update()
        bridge_obj = bpy.data.objects.new(
            f"{job['id']}-prototype-retained-closure", bridge_data
        )
        bpy.context.collection.objects.link(bridge_obj)
        bridge_obj.data.materials.append(hardware_material)
        face_owners = [corner_owners[0], corner_owners[0],
                       corner_owners[0], corner_owners[1],
                       corner_owners[2], corner_owners[3]]
        bind_piece_ownership(bridge_obj, expected_hosts, face_owners)
        bridge_obj["prototypeRole"] = "unfitted-overlap-closure-bridge-hypothesis"
        bridge_obj["retainedClosure"] = True
        bridge_audit = {
            "object": bridge_obj.name,
            "hostPieceIds": observed_hosts,
            "pathFraction": bridge_fraction,
            "lengthM": bridge_length,
            "widthM": bridge_width,
            "thicknessM": bridge_thickness,
            "surfaceOffsetM": bridge_offset,
            "grantsFitOrAppearanceAcceptance": False,
        }

    quilt = spec.get("elbowQuilting")
    if not isinstance(quilt, dict):
        raise ValueError("prototypeSurfaceMotifs elbowQuilting must be an object")
    sleeve_ids = quilt.get("hostPieceIds")
    if not isinstance(sleeve_ids, list) or len(sleeve_ids) != 2:
        raise ValueError("Elbow quilting requires two declared sleeve host pieces")
    sleeve_trees = {piece_id: locator([piece_id]) for piece_id in sleeve_ids}
    center_abs_x = float(quilt.get("centerAbsXM", 0.275))
    center_z = float(quilt.get("centerZM", 1.012))
    half_length = float(quilt.get("halfLengthM", 0.035))
    half_height = float(quilt.get("halfHeightM", 0.024))
    curve_depth = float(quilt.get("threadRadiusM", 0.001))
    query_y = float(quilt.get("frontQueryYM", -0.08))
    if not (0.01 <= half_length <= 0.08 and 0.01 <= half_height <= 0.06
            and 0.0002 <= curve_depth <= 0.003):
        raise ValueError("Invalid prototype elbow quilting dimensions")
    quilt_audits = {}
    for piece_id in sleeve_ids:
        curve_data = bpy.data.curves.new(f"{job['id']}-{piece_id}-prototype-elbow-quilting", "CURVE")
        curve_data.dimensions = "3D"
        curve_data.resolution_u = 1
        curve_data.bevel_depth = curve_depth
        curve_data.bevel_resolution = 2
        curve_data.use_fill_caps = True
        sign = 1.0 if "left" in piece_id else -1.0
        center_x = sign * center_abs_x
        raw_paths = [
            [(center_x, center_z + half_height),
             (center_x + sign * half_length, center_z),
             (center_x, center_z - half_height),
             (center_x - sign * half_length, center_z),
             (center_x, center_z + half_height)],
            [(center_x, center_z + half_height), (center_x, center_z - half_height)],
            [(center_x - sign * half_length, center_z), (center_x + sign * half_length, center_z)],
        ]
        tree = sleeve_trees[piece_id]
        projected_count = 0
        for raw_path in raw_paths:
            sampled = []
            for first, second in zip(raw_path, raw_path[1:]):
                for step in range(5):
                    fraction = step / 5
                    sampled.append((
                        first[0] + (second[0] - first[0]) * fraction,
                        first[1] + (second[1] - first[1]) * fraction,
                    ))
            sampled.append(raw_path[-1])
            spline = curve_data.splines.new("POLY")
            spline.points.add(len(sampled) - 1)
            for point, (x, z) in zip(spline.points, sampled):
                bound, _ = surface_point(tree, x, z, query_y, surface_offset)
                point.co = (*bound, 1)
                projected_count += 1
        quilting = bpy.data.objects.new(f"{job['id']}-{piece_id}-prototype-elbow-quilting-hypothesis", curve_data)
        bpy.context.collection.objects.link(quilting)
        quilting.data.materials.append(material)
        bpy.ops.object.select_all(action="DESELECT")
        bpy.context.view_layer.objects.active = quilting
        quilting.select_set(True)
        bpy.ops.object.convert(target="MESH")
        quilting = bpy.context.view_layer.objects.active
        bind_piece_ownership(quilting, [piece_id], [piece_id] * len(quilting.data.polygons))
        quilting["prototypeRole"] = "unfitted-unweighted-sewn-pattern"
        quilting["hostPieceIds"] = json.dumps([piece_id])
        quilting.select_set(False)
        quilt_audits[piece_id] = {
            "surfaceSampleCount": projected_count,
            "pathCount": len(raw_paths),
            "hostPieceId": piece_id,
            "grantsAppearanceAcceptance": False,
        }
    return {
        "applied": True,
        "plastron": {
            "vertexCount": len(band_vertices),
            "quadCount": len(band_faces),
            "pathStartXZ": start,
            "pathEndXZ": end,
            "halfWidthM": half_width,
            "hostPieceIds": plastron["hostPieceIds"],
            "surfaceBinding": "positive-y-raycast-with-sewn-panel-transition",
            "crossOwnerTransitionQuadCount": len(cross_owner_transition_quads),
            "uvStatus": "NOT_CREATED",
            "grantsAppearanceAcceptance": False,
        },
        "fasteners": fastener_audits,
            "retainedClosureBridge": bridge_audit,
        "elbowQuilting": quilt_audits,
        "grantsFitOrAppearanceAcceptance": False,
        "evidenceBoundary": spec.get(
            "evidenceBoundary", "Unfitted visual hypothesis; requires direct image review."
        ),
    }


def preserved_seam_factors(mesh, spec):
    """Fade placement displacement continuously away from preserved seams."""
    from collections import defaultdict
    from mathutils import Vector
    import math
    preserve = set(spec.get("preserveSharedPieceIds", []))
    preserve_internal = spec.get("preserveInternalSelectedSeams", False)
    if not isinstance(preserve_internal, bool):
        raise ValueError("preserveInternalSelectedSeams must be boolean")
    if not preserve and not preserve_internal:
        return {}
    owners = defaultdict(set)
    for face, piece in zip(mesh["faces"], mesh["facePieceIds"]):
        for i in face:
            owners[i].add(piece)
    if not preserve.issubset(set(mesh["facePieceIds"])):
        raise ValueError("Preserved seam pieces missing")
    selected = set(spec["pieceIds"])
    shared = [i for i, pieces in owners.items()
              if pieces.intersection(preserve) and pieces.intersection(selected)]
    if preserve_internal:
        shared.extend(i for i, pieces in owners.items()
                      if len(pieces.intersection(selected)) > 1)
    shared = sorted(set(shared))
    fade = spec.get("preservedSeamFadeDistanceM")
    if fade is None:
        if preserve_internal:
            raise ValueError("preservedSeamFadeDistanceM is required for internal selected seams")
        return {i: 0.0 for i in shared}
    if not shared or not math.isfinite(fade) or fade <= 0:
        raise ValueError("Invalid preserved seam fade configuration")
    points = [Vector(mesh["vertices"][i]) for i in shared]
    result = {}
    for i, pieces in owners.items():
        if not pieces.intersection(spec["pieceIds"]):
            continue
        point = Vector(mesh["vertices"][i])
        fraction = min(1.0, min((point-q).length for q in points)/fade)
        result[i] = fraction*fraction*(3-2*fraction)
    return result


def place_on_measured_contours(mesh, body_objects, pose, target_path, *, angular_source_vertices=None):
    """Place original garment vertices against measured neutral cross-sections.

    Retain canonical faces, piece ownership and sewing vertices. The body only
    supplies coordinate measurements; no body faces are copied to the garment.
    """
    import math
    from collections import defaultdict
    from bisect import bisect_right
    from mathutils import Vector

    spec = pose.get("bodyContourPlacement")
    if spec is None:
        return {"applied": False}
    envelope = spec["method"] == "measured-horizontal-body-envelope-minimum-clearance"
    if spec["method"] not in {"measured-horizontal-body-contour-radial-placement", "measured-horizontal-body-envelope-minimum-clearance"} or spec["outsideSampleRange"] != "hold-nearest-contour":
        raise ValueError("Unknown body contour placement method")
    zs = spec["sampleZM"]
    clearance = spec["radialClearanceM"]
    if len(zs) < 2 or any(not math.isfinite(z) for z in zs) or any(a >= b for a,b in zip(zs,zs[1:])) or not math.isfinite(clearance) or clearance < 0:
        raise ValueError("Invalid measured contour configuration")
    height_blend = spec.get("heightBlendM")
    if height_blend is not None:
        if (len(height_blend) != 2 or not all(math.isfinite(v) for v in height_blend)
                or height_blend[0] >= height_blend[1] or envelope):
            raise ValueError("Invalid contour height blend")
        if digest(target_path) != pose["targetSourceSha256"]:
            raise ValueError("Contour transition target hash mismatch")
        if angular_source_vertices is None or len(angular_source_vertices) != len(mesh["vertices"]):
            raise ValueError("Contour transition requires common native angular coordinates")
    bodies = [o for o in body_objects if o.type == "MESH" and o.name.startswith(spec["bodyMeshNamePrefix"])]
    if len(bodies) != 1:
        raise ValueError("Measured contour placement requires one explicit body mesh")
    body = bodies[0]
    if height_blend is not None and body.data.shape_keys and any(abs(k.value) > 1e-8 for k in body.data.shape_keys.key_blocks):
        raise ValueError("Contour transition requires explicit Neutral Shape Keys")
    if envelope:
        if digest(target_path) != pose["targetSourceSha256"]:
            raise ValueError("Body envelope target hash mismatch")
        if body.data.shape_keys and any(abs(k.value) > 1e-8 for k in body.data.shape_keys.key_blocks):
            raise ValueError("Body envelope requires explicit neutral Shape Keys")
    evaluated = body.evaluated_get(bpy.context.evaluated_depsgraph_get())
    data = evaluated.to_mesh()
    try:
        data.calc_loop_triangles()
        coords = [evaluated.matrix_world @ v.co for v in data.vertices]
        triangles = [tuple(t.vertices) for t in data.loop_triangles]
    finally:
        evaluated.to_mesh_clear()
    sections = []
    for z in zs:
        segments = []
        for tri in triangles:
            points = [coords[i] for i in tri]
            crossings = []
            for a,b in zip(points, points[1:]+points[:1]):
                if (a.z < z <= b.z) or (b.z < z <= a.z):
                    f = (z-a.z)/(b.z-a.z)
                    q = a + f*(b-a)
                    crossings.append((float(q.x),float(q.y)))
            if len(crossings)==2 and math.dist(*crossings)>1e-9:
                segments.append(crossings)
        graph = defaultdict(list)
        for i,(a,b) in enumerate(segments):
            for point in (a,b):graph[tuple(round(c,6) for c in point)].append(i)
        unseen = set(range(len(segments))); loops=[]
        while unseen:
            stack=[unseen.pop()]; ids=set(stack)
            while stack:
                i=stack.pop()
                for point in segments[i]:
                    for neighbor in graph[tuple(round(c,6) for c in point)]:
                        if neighbor in unseen:
                            unseen.remove(neighbor);ids.add(neighbor);stack.append(neighbor)
            selected=[segments[i] for i in ids]
            nodes={tuple(round(c,6) for c in point) for seg in selected for point in seg}
            closed=all(len(graph[n])==2 for n in nodes)
            xs=[point[0] for seg in selected for point in seg];ys=[point[1] for seg in selected for point in seg]
            if closed and (envelope or min(xs)<0<max(xs)):
                loops.append((sum(math.dist(a,b) for a,b in selected),selected,[(min(xs)+max(xs))/2,(min(ys)+max(ys))/2]))
        if not loops:
            raise ValueError(f"No closed central body contour at Z={z}")
        if envelope:
            # The skirt surrounds both thighs. Measure the convex envelope of
            # all closed section loops rather than selecting a single leg.
            points = sorted(set(tuple(p) for loop in loops for segment in loop[1] for p in segment))
            def cross(o, a, b):
                return (a[0]-o[0])*(b[1]-o[1])-(a[1]-o[1])*(b[0]-o[0])
            lower, upper = [], []
            for point in points:
                while len(lower) >= 2 and cross(lower[-2], lower[-1], point) <= 0:
                    lower.pop()
                lower.append(point)
            for point in reversed(points):
                while len(upper) >= 2 and cross(upper[-2], upper[-1], point) <= 0:
                    upper.pop()
                upper.append(point)
            hull = lower[:-1]+upper[:-1]
            if len(hull) < 3:
                raise ValueError("Body envelope section collapsed")
            selected = list(zip(hull, hull[1:]+hull[:1]))
            center = [(min(p[i] for p in hull)+max(p[i] for p in hull))/2 for i in range(2)]
            perimeter = sum(math.dist(a,b) for a,b in selected)
        else:
            perimeter,selected,center=max(loops,key=lambda x:x[0])
        maximum_perimeter = spec.get("maximumSectionCircumferenceM")
        if maximum_perimeter is not None:
            if not math.isfinite(maximum_perimeter) or maximum_perimeter <= 0 or perimeter > maximum_perimeter:
                raise ValueError(f"Body contour exceeds declared circumference bound at Z={z}: {perimeter}")
        sections.append({"zM":z,"centerM":center,"circumferenceM":perimeter,"segmentsM":selected,"closed":True})

    def radial_point(section, direction, layer_offset):
        c=section["centerM"];dx,dy=direction; distances=[]
        for a,b in section["segmentsM"]:
            ex,ey=b[0]-a[0],b[1]-a[1];qx,qy=a[0]-c[0],a[1]-c[1]
            den=dx*ey-dy*ex
            if abs(den)<1e-12:continue
            distance=(qx*ey-qy*ex)/den
            u=(qx*dy-qy*dx)/den
            if distance>0 and -1e-8<=u<=1+1e-8:distances.append(distance)
        if not distances:raise ValueError("Contour radial intersection missing")
        distance=max(distances)+clearance+layer_offset
        return Vector((c[0]+dx*distance,c[1]+dy*distance))

    ids=set(spec["pieceIds"])
    if not ids.issubset(set(mesh["facePieceIds"])):raise ValueError("Contour placement pieces missing")
    layer_offsets = spec.get("exclusivePieceLayerOffsetM", {})
    if not set(layer_offsets).issubset(ids) or any(not math.isfinite(v) or v < 0 for v in layer_offsets.values()):
        raise ValueError("Invalid exclusive panel layer offsets")
    vertex_owners = defaultdict(set)
    for face, piece in zip(mesh["faces"], mesh["facePieceIds"]):
        for vertex in face:
            vertex_owners[vertex].add(piece)
    vertex_ids={v for face,piece in zip(mesh["faces"],mesh["facePieceIds"]) if piece in ids for v in face}
    seam_factors = preserved_seam_factors(mesh, spec)
    before=json.dumps(mesh["vertices"],separators=(",",":"))
    extrapolated=0
    layered=0
    height_blend_skipped = 0
    for i in sorted(vertex_ids):
        if seam_factors.get(i, 1.0) == 0:
            continue
        x,y,z=mesh["vertices"][i];length=math.hypot(x,y)
        height_weight = 1.0
        if height_blend is not None:
            fraction = min(1.0, max(0.0, (z-height_blend[0])/(height_blend[1]-height_blend[0])))
            height_weight = fraction*fraction*(3-2*fraction)
            if height_weight == 0:
                height_blend_skipped += 1
                continue
        if length<1e-9:raise ValueError("Torso angular coordinate collapsed")
        direction=(x/length,y/length)
        origin = spec.get("angularOriginBlenderXYM")
        if origin is not None:
            if len(origin) != 2 or any(not math.isfinite(v) for v in origin):
                raise ValueError("Invalid contour angular origin")
            angular_x, angular_y = (angular_source_vertices[i][:2] if angular_source_vertices is not None else (x,y))
            angular_length = math.hypot(angular_x-origin[0], angular_y-origin[1])
            if angular_length < 1e-9:
                raise ValueError("Contour angular origin collapsed")
            direction = ((angular_x-origin[0])/angular_length, (angular_y-origin[1])/angular_length)
        j=max(0,min(len(zs)-2,bisect_right(zs,z)-1))
        f=min(1,max(0,(z-zs[j])/(zs[j+1]-zs[j])))
        if envelope:
            center = [sections[j]["centerM"][k]*(1-f)+sections[j+1]["centerM"][k]*f for k in range(2)]
            length = math.hypot(x-center[0],y-center[1])
            if length < 1e-9:
                raise ValueError("Skirt envelope angular coordinate collapsed")
            direction = ((x-center[0])/length,(y-center[1])/length)
        if z<zs[0] or z>zs[-1]:extrapolated+=1
        # Keep shared sewing vertices on their common surface. Only the
        # exclusive vertices of an explicitly declared outer panel move out.
        owners = vertex_owners[i]
        offset = layer_offsets.get(next(iter(owners)), 0) if len(owners) == 1 else 0
        if offset:
            layered += 1
        q=radial_point(sections[j],direction,offset).lerp(radial_point(sections[j+1],direction,offset),f)
        if envelope and length >= math.hypot(q.x-center[0],q.y-center[1]):
            continue
        weight = seam_factors.get(i, 1.0)*height_weight
        mesh["vertices"][i]=[x+(float(q.x)-x)*weight,y+(float(q.y)-y)*weight,z]
    # Reject newly collapsed geometry instead of deleting or repairing faces.
    for face in mesh["faces"]:
        a,b,c=[Vector(mesh["vertices"][v]) for v in face]
        if (b-a).cross(c-a).length/2<=1e-12:raise ValueError("Body contour placement collapsed a triangle")
    return {"applied":True,"targetSourceSha256":digest(target_path),"bodyObject":body.name,"configuration":spec,"sections":sections,"placedVertexCount":len(vertex_ids),"heightBlendSkippedVertexCount":height_blend_skipped,"angularSourceVerticesSha256":hashlib.sha256(json.dumps(angular_source_vertices,separators=(",",":")).encode()).hexdigest() if angular_source_vertices is not None else None,"layerOffsetVertexCount":layered,"sharedSeamVerticesLayerOffsetM":0,"heightExtrapolatedVertexCount":extrapolated,"beforeVerticesSha256":hashlib.sha256(before.encode()).hexdigest(),"afterVerticesSha256":hashlib.sha256(json.dumps(mesh["vertices"],separators=(",",":")).encode()).hexdigest(),"bodyFacesCopied":False,"grantsFitAcceptance":False}


def place_on_measured_upper_surface(
    mesh, body_objects, pose, target_path, *, placement_key="upperSurfacePlacement"
):
    """Move selected original garment vertices toward evaluated body surface.

    Shared sewn vertices move once. No body topology is copied and no garment
    faces are removed when a projection fails or collapses a triangle.
    """
    import math
    from collections import defaultdict
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree

    spec = pose
    for key in placement_key.split("."):
        if not isinstance(spec, dict):
            spec = None
            break
        spec = spec.get(key)
    if spec is None:
        return {"applied": False}
    if spec["method"] != "evaluated-body-nearest-surface-blended-placement":
        raise ValueError(f"Unknown {placement_key} method")
    if digest(target_path) != pose["targetSourceSha256"]:
        raise ValueError(f"{placement_key} target source is stale")
    z0, z1, zmax = spec["fadeStartZM"], spec["fullWeightStartZM"], spec["maximumZM"]
    x1, x0 = spec["fullWeightAbsXM"], spec["fadeEndAbsXM"]
    clearance, limit = spec["normalClearanceM"], spec["maximumProjectionDistanceM"]
    maximum_weight = spec["maximumBlendWeight"]
    if (not all(math.isfinite(v) for v in (z0, z1, zmax, x1, x0, clearance, limit))
            or not z0 < z1 < zmax or not 0 < x1 < x0 or clearance <= 0 or limit <= 0
            or not math.isfinite(maximum_weight) or not 0 < maximum_weight < 1):
        raise ValueError(f"Invalid {placement_key} bounds")
    bodies = [o for o in body_objects if o.type == "MESH" and o.name.startswith(spec["bodyMeshNamePrefix"])]
    if len(bodies) != 1:
        raise ValueError(f"{placement_key} requires one explicit target body")
    body = bodies[0]
    shape_values = {k.name: float(k.value) for k in body.data.shape_keys.key_blocks} if body.data.shape_keys else {}
    if any(abs(v) > 1e-8 for v in shape_values.values()):
        raise ValueError(f"{placement_key} requires zero-valued target Shape Keys")
    evaluated = body.evaluated_get(bpy.context.evaluated_depsgraph_get())
    data = evaluated.to_mesh()
    try:
        data.calc_loop_triangles()
        coordinates = [evaluated.matrix_world @ v.co for v in data.vertices]
        triangles = [tuple(t.vertices) for t in data.loop_triangles]
    finally:
        evaluated.to_mesh_clear()
    tree = BVHTree.FromPolygons(coordinates, triangles, all_triangles=True)
    owners = defaultdict(set)
    for face, piece in zip(mesh["faces"], mesh["facePieceIds"]):
        for i in face:
            owners[i].add(piece)
    selected = set(spec["pieceIds"])
    if not selected.issubset(set(mesh["facePieceIds"])):
        raise ValueError(f"{placement_key} pieces are missing")
    preserve = set(spec.get("preserveSharedPieceIds", []))
    if not preserve.issubset(set(mesh["facePieceIds"])):
        raise ValueError(f"{placement_key} preserved seam pieces missing")
    seam_factors = preserved_seam_factors(mesh, spec)
    records = []
    owner_matches = height_matches = lateral_matches = 0
    for i, pieces in sorted(owners.items()):
        if pieces.intersection(preserve):
            continue
        point = Vector(mesh["vertices"][i])
        if not pieces.intersection(selected):
            continue
        owner_matches += 1
        if not z0 < point.z <= zmax:
            continue
        height_matches += 1
        if abs(point.x) >= x0:
            continue
        lateral_matches += 1
        # Bounded relaxation retains a declared fraction of the original
        # garment coordinates; full projection can merge vertices at body
        # triangle edges. Degenerate triangles are still rejected below.
        weight = maximum_weight * min(1, (point.z-z0)/(z1-z0)) * min(1, (x0-abs(point.x))/(x0-x1))
        weight *= seam_factors.get(i, 1.0)
        location, normal, _, distance = tree.find_nearest(point)
        if location is None or distance > limit or normal.length < .99:
            raise ValueError(
                f"{placement_key} projection unavailable/out of bounds at vertex {i}: "
                f"pieceIds={sorted(pieces)}, pointM={tuple(round(float(v), 9) for v in point)}, "
                f"nearestBodyPointM={tuple(round(float(v), 9) for v in location) if location is not None else None}, "
                f"distanceM={round(float(distance), 9) if distance is not None else None}, "
                f"maximumProjectionDistanceM={limit}, "
                f"normal={tuple(round(float(v), 9) for v in normal) if normal is not None else None}, "
                f"normalLength={round(float(normal.length), 9) if normal is not None else None}"
            )
        offset = clearance + (spec["outerLayerOffsetM"] if pieces == {spec["outerPieceId"]} else 0)
        result = point.lerp(location + normal*offset, weight)
        mesh["vertices"][i] = list(result)
        records.append({"vertexIndex": i, "pieceIds": sorted(pieces), "beforeM": list(point),
                        "nearestBodyPointM": list(location), "normal": list(normal),
                        "distanceM": distance, "blendWeight": weight, "afterM": list(result)})
    if not records:
        raise ValueError(
            f"{placement_key} selected no vertices: owners={owner_matches}, "
            f"height={height_matches}, lateral={lateral_matches}, "
            f"bounds=z({z0},{zmax}] x(abs<{x0})"
        )
    for face in mesh["faces"]:
        a, b, c = [Vector(mesh["vertices"][v]) for v in face]
        if (b-a).cross(c-a).length/2 <= 1e-12:
            raise ValueError(f"{placement_key} collapsed a triangle")
    return {"applied": True, "configuration": spec, "targetSourceSha256": digest(target_path),
            "targetShapeKeyValues": shape_values, "bodyObject": body.name,
            "placedVertexCount": len(records), "records": records,
            "bodyFacesCopied": False, "garmentFacesRemoved": 0, "grantsFitAcceptance": False}


def measure_final_short_surface(mesh, body_objects, pose, target_path):
    """Summarize final shorts distances after every declared geometry pass.

    The earlier placement report describes vertices immediately after that
    operation. Later panel, skirt, waistband, or fold passes can move those
    coordinates again, so this measures the exact positions about to be
    serialized. Nearest-surface distance is diagnostic only, not fit or
    collision acceptance.
    """
    import math
    from collections import defaultdict
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree

    spec = pose
    for key in "upperSurfacePlacement.shortsSurfacePlacement".split("."):
        if not isinstance(spec, dict):
            spec = None
            break
        spec = spec.get(key)
    if spec is None:
        return {"applied": False, "reason": "not-declared"}
    if digest(target_path) != pose["targetSourceSha256"]:
        raise ValueError("Final shorts surface measurement target source is stale")
    bodies = [o for o in body_objects if o.type == "MESH" and o.name.startswith(spec["bodyMeshNamePrefix"])]
    if len(bodies) != 1:
        raise ValueError("Final shorts surface measurement requires one explicit target body")
    body = bodies[0]
    shape_values = {k.name: float(k.value) for k in body.data.shape_keys.key_blocks} if body.data.shape_keys else {}
    if any(abs(v) > 1e-8 for v in shape_values.values()):
        raise ValueError("Final shorts surface measurement requires zero-valued target Shape Keys")
    evaluated = body.evaluated_get(bpy.context.evaluated_depsgraph_get())
    data = evaluated.to_mesh()
    try:
        data.calc_loop_triangles()
        coordinates = [evaluated.matrix_world @ vertex.co for vertex in data.vertices]
        triangles = [tuple(triangle.vertices) for triangle in data.loop_triangles]
    finally:
        evaluated.to_mesh_clear()
    tree = BVHTree.FromPolygons(coordinates, triangles, all_triangles=True)
    owners = defaultdict(set)
    for face, piece in zip(mesh["faces"], mesh["facePieceIds"]):
        for index in face:
            owners[index].add(piece)
    selected = set(spec["pieceIds"])
    if not selected.issubset(set(mesh["facePieceIds"])):
        raise ValueError("Final shorts surface measurement pieces are missing")
    distances, signed_offsets = defaultdict(list), defaultdict(list)
    sample_count = 0
    for index, pieces in sorted(owners.items()):
        matching = sorted(pieces.intersection(selected))
        if not matching:
            continue
        point = Vector(mesh["vertices"][index])
        nearest, normal, _, distance = tree.find_nearest(point)
        if nearest is None or normal is None or distance is None or not math.isfinite(distance):
            raise ValueError(f"Final shorts surface measurement failed at sewn vertex {index}")
        signed = (point-nearest).dot(normal)
        if not math.isfinite(signed):
            raise ValueError(f"Final shorts signed normal measurement is nonfinite at sewn vertex {index}")
        sample_count += 1
        for piece in matching:
            distances[piece].append(float(distance))
            signed_offsets[piece].append(float(signed))

    def percentile(sorted_values, fraction):
        return sorted_values[min(len(sorted_values)-1, round((len(sorted_values)-1)*fraction))]

    def summarize(values, signed_values):
        values, signed_values = sorted(values), sorted(signed_values)
        if not values:
            raise ValueError("Final shorts surface measurement produced an empty piece")
        return {"vertexCount": len(values),
                "nearestDistanceM": {"min": values[0], "p50": percentile(values, .5),
                                     "p95": percentile(values, .95), "max": values[-1]},
                "signedNormalOffsetM": {"min": signed_values[0], "p50": percentile(signed_values, .5),
                                        "p95": percentile(signed_values, .95), "max": signed_values[-1]}}

    return {"applied": True, "measurementStage": "after-all-declared-geometry-passes-before-mesh-serialization",
            "targetSourceSha256": digest(target_path), "bodyObject": body.name,
            "targetShapeKeyValues": shape_values, "vertexCount": sample_count,
            "configuredNormalClearanceM": spec["normalClearanceM"],
            "byPiece": {piece: summarize(values, signed_offsets[piece]) for piece, values in sorted(distances.items())},
            "diagnosticBoundary": "Nearest-surface and signed-normal distances measure the exact final shorts vertices only. They do not establish minimum collision clearance, avatar fit, pose coverage, material response, or runtime acceptance.",
            "grantsFitAcceptance": False, "grantsVisualAcceptance": False}


def split_declared_skirt_creases(mesh, pose):
    """Cut canonical skirt/band faces at fold extrema before body placement."""
    import bmesh
    import math
    from mathutils import Vector

    spec = pose.get("skirtPleatPlacement")
    if spec is None or spec["method"] not in {
        "crease-aligned-triangular-radial-fold",
        "supported-alternating-radial-pleat-rails-v2",
    }:
        return {"applied": False}
    count = spec["foldCount"]
    origin = spec["axisOriginBlenderXYM"]
    phase = spec["phaseRadians"]
    selected = set(spec["pieceIds"]) | set(spec["seamContinuationPieceIds"])
    if (not isinstance(count, int) or isinstance(count, bool) or not 2 <= count <= 64
            or len(origin) != 2 or not all(math.isfinite(v) for v in [*origin, phase])
            or not selected.issubset(set(mesh["facePieceIds"]))):
        raise ValueError("Invalid explicit crease topology declaration")
    pieces = sorted(set(mesh["facePieceIds"]))
    bm = bmesh.new()
    owner = bm.faces.layers.int.new("canonical_owner")
    original_id = bm.verts.layers.int.new("original_vertex_id")
    initial_count = len(mesh["vertices"])
    initial_face_count = len(mesh["faces"])
    vertices = []
    for index, point in enumerate(mesh["vertices"]):
        vertex = bm.verts.new(point)
        vertex[original_id] = index + 1
        vertices.append(vertex)
    for indices, piece in zip(mesh["faces"], mesh["facePieceIds"]):
        face = bm.faces.new([vertices[i] for i in indices])
        face[owner] = pieces.index(piece) + 1
    cuts = []
    try:
        for i in range(count):
            angle = phase + i * math.pi / count
            faces = [f for f in bm.faces if pieces[f[owner]-1] in selected]
            edges = {e for f in faces for e in f.edges}
            verts = {v for f in faces for v in f.verts}
            old_vertices = set(bm.verts)
            result = bmesh.ops.bisect_plane(
                bm, geom=[*verts, *edges, *faces], dist=1e-6,
                plane_co=Vector((origin[0], origin[1], 0)),
                plane_no=Vector((math.cos(angle), math.sin(angle), 0)),
                clear_inner=False, clear_outer=False)
            added = [v for v in bm.verts if v not in old_vertices]
            for vertex in added:
                vertex[original_id] = 0
            cuts.append({"planeAngleRadians": angle, "newVertexCount": len(added),
                         "cutEdgeCount": sum(isinstance(g, bmesh.types.BMEdge) for g in result["geom_cut"])})
        bmesh.ops.triangulate(bm, faces=list(bm.faces))
        refinement = spec.get("simulationSurfaceRefinement")
        refinement_evidence = {"applied": False}
        if refinement is not None:
            if refinement != {
                "method": "uniform-one-cut-per-sewn-edge",
                "cuts": 1,
                "target": "all-garment-panels",
            }:
                raise ValueError("Unsupported simulation surface refinement contract")
        original = {v[original_id]-1: v for v in bm.verts if v[original_id] > 0}
        if set(original) != set(range(initial_count)):
            raise ValueError("Crease cuts lost original sewn vertex identity")
        ordered = [original[i] for i in range(initial_count)] + [v for v in bm.verts if v[original_id] == 0]
        remap = {v: i for i, v in enumerate(ordered)}
        result_vertices = [list(v.co) for v in ordered]
        result_faces, result_owners = [], []
        for face in bm.faces:
            if not 1 <= face[owner] <= len(pieces):
                raise ValueError("Crease cut lost canonical face ownership")
            if len(face.verts) != 3 or face.calc_area() <= 1e-12:
                raise ValueError("Crease cut produced a degenerate triangle")
            result_faces.append([remap[v] for v in face.verts])
            result_owners.append(pieces[face[owner]-1])
        edges_by_piece = {}
        for piece in spec["pieceIds"]:
            group_faces = [f for f in bm.faces if pieces[f[owner]-1] == piece]
            edges_by_piece[piece] = {e for f in group_faces for e in f.edges}
        band_edges = {e for f in bm.faces if pieces[f[owner]-1] in set(spec["seamContinuationPieceIds"]) for e in f.edges}
        skirt_edges = set().union(*edges_by_piece.values())
        seam_edges = skirt_edges & band_edges
        if not seam_edges or any(len(e.link_faces) != 2 for e in seam_edges):
            raise ValueError("Crease cuts broke sewn skirt/waistband adjacency")
        non_manifold = sum(len(e.link_faces) > 2 for e in bm.edges)
        if non_manifold:
            raise ValueError("Crease cuts created non-manifold edges")
        mesh.update(vertices=result_vertices, faces=result_faces, facePieceIds=result_owners)
        if refinement is not None:
            from collections import Counter

            before_vertices = mesh["vertices"]
            before_faces = mesh["faces"]
            before_owners = mesh["facePieceIds"]
            if any(len(face) != 3 for face in before_faces) or len(before_faces) != len(before_owners):
                raise ValueError("Uniform surface refinement requires complete triangular face ownership")
            before_vertex_count = len(before_vertices)
            before_triangle_count = len(before_faces)
            edge_lengths = {}
            for face in before_faces:
                for start, end in zip(face, face[1:] + face[:1]):
                    edge = tuple(sorted((start, end)))
                    a, b = Vector(before_vertices[start]), Vector(before_vertices[end])
                    edge_lengths[edge] = (b-a).length
            before_max_edge_length = max(edge_lengths.values(), default=0.0)
            midpoints = {}
            refined_vertices = [list(point) for point in before_vertices]
            refined_faces = []
            refined_owners = []

            def midpoint(start, end):
                edge = tuple(sorted((start, end)))
                if edge not in midpoints:
                    a, b = before_vertices[start], before_vertices[end]
                    midpoints[edge] = len(refined_vertices)
                    refined_vertices.append([(a[i] + b[i]) / 2 for i in range(3)])
                return midpoints[edge]

            for face, piece in zip(before_faces, before_owners):
                a, b, c = face
                ab, bc, ca = midpoint(a, b), midpoint(b, c), midpoint(c, a)
                refined_faces.extend(([a, ab, ca], [ab, b, bc], [ca, bc, c], [ab, bc, ca]))
                refined_owners.extend((piece, piece, piece, piece))
            after_edges = Counter()
            after_edge_lengths = {}
            for face in refined_faces:
                for start, end in zip(face, face[1:] + face[:1]):
                    edge = tuple(sorted((start, end)))
                    after_edges[edge] += 1
                    a, b = Vector(refined_vertices[start]), Vector(refined_vertices[end])
                    after_edge_lengths[edge] = (b-a).length
            non_manifold_refined = sum(count > 2 for count in after_edges.values())
            if non_manifold_refined:
                raise ValueError("Uniform surface refinement created non-manifold edges")
            if len(refined_faces) != len(refined_owners) or any(piece not in pieces for piece in refined_owners):
                raise ValueError("Uniform surface refinement lost canonical face ownership")
            seam_edges_after = 0
            skirt_pieces = set(spec["pieceIds"])
            band_pieces = set(spec["seamContinuationPieceIds"])
            skirt_edges_after = set()
            band_edges_after = set()
            for face, piece in zip(refined_faces, refined_owners):
                edges = {tuple(sorted((start, end))) for start, end in zip(face, face[1:] + face[:1])}
                if piece in skirt_pieces:
                    skirt_edges_after.update(edges)
                if piece in band_pieces:
                    band_edges_after.update(edges)
            seam_edges_after = len(skirt_edges_after & band_edges_after)
            if seam_edges_after != len(seam_edges) * 2:
                raise ValueError("Uniform surface refinement changed sewn skirt/waist seam pairing")
            mesh.update(vertices=refined_vertices, faces=refined_faces, facePieceIds=refined_owners)
            refinement_evidence = {
                "applied": True,
                "configuration": refinement,
                "beforeVertexCount": before_vertex_count,
                "afterVertexCount": len(refined_vertices),
                "beforeTriangleCount": before_triangle_count,
                "afterTriangleCount": len(refined_faces),
                "insertedVertexCount": len(midpoints),
                "maximumEdgeLengthBeforeM": before_max_edge_length,
                "maximumEdgeLengthAfterM": max(after_edge_lengths.values(), default=0.0),
                "canonicalPieceOwnershipPreserved": True,
                "sewnEdgeSubdivisionAppliedSymmetrically": True,
                "sharedSkirtWaistbandEdgeCountBefore": len(seam_edges),
                "sharedSkirtWaistbandEdgeCountAfter": seam_edges_after,
                "nonManifoldEdgeCountAfter": non_manifold_refined,
                "grantsFitAcceptance": False,
                "grantsVisualAcceptance": False,
            }
        return {"applied": True, "method": spec["method"], "cuts": cuts,
                "simulationSurfaceRefinement": refinement_evidence,
                "beforeVertexCount": initial_count, "afterVertexCount": len(ordered),
                "beforeTriangleCount": initial_face_count, "afterTriangleCount": len(result_faces),
                "sharedSkirtWaistbandEdgeCount": len(seam_edges),
                "degenerateTriangleCount": 0, "nonManifoldEdgeCount": non_manifold,
                "originalVertexIdentityPreserved": True,
                "grantsFitAcceptance": False, "grantsVisualAcceptance": False,
                "evidenceBoundary": "Native radial support rails align alternating pleat crests and valleys to actual mesh edges; canonical ownership and sewn waist adjacency survive. Fold count/depth remain design hypotheses; no exact fabric isometry or fit acceptance."}
    finally:
        bm.free()


def place_declared_skirt_folds(mesh, pose, native_vertices):
    """Seed explicit garment folds while retaining the sewn face topology."""
    import math
    from mathutils import Vector

    spec = pose.get("skirtPleatPlacement")
    if spec is None:
        return {"applied": False}
    if spec["method"] not in {
        "outward-triangular-radial-fold-seed",
        "crease-aligned-triangular-radial-fold",
        "supported-alternating-radial-pleat-rails-v2",
    }:
        raise ValueError("Unknown skirt fold placement")
    origin = spec["axisOriginBlenderXYM"]
    waist, hem = spec["waistZM"], spec["hemZM"]
    count, depth, phase = spec["foldCount"], spec["hemFoldDepthM"], spec["phaseRadians"]
    if (len(origin) != 2 or not all(math.isfinite(v) for v in [*origin, waist, hem, depth, phase])
            or not hem < waist or not isinstance(count, int) or isinstance(count, bool)
            or count < 2 or depth <= 0 or len(native_vertices) != len(mesh["vertices"])):
        raise ValueError("Invalid skirt fold specification")
    ids = set(spec["pieceIds"])
    if not ids or not ids.issubset(set(mesh["facePieceIds"])):
        raise ValueError("Skirt fold pieces missing")
    vertices = {i for face, owner in zip(mesh["faces"], mesh["facePieceIds"]) if owner in ids for i in face}
    before = json.dumps(mesh["vertices"], separators=(",", ":"))
    moved = 0
    displacement_max = 0.0
    for i in sorted(vertices):
        x, y, z = mesh["vertices"][i]
        if z > waist+1e-6 or z < hem-1e-6:
            raise ValueError("Skirt fold vertex outside declared height range")
        blend = min(1.0, max(0.0, (waist-z)/(waist-hem)))
        if blend == 0:
            continue
        native = native_vertices[i]
        angle = math.atan2(native[0]-origin[0], -(native[1]-origin[1]))
        position = ((angle-phase)*count/(2*math.pi)) % 1
        if spec["method"] == "supported-alternating-radial-pleat-rails-v2":
            # Native crease cuts land on both extrema. Alternate the radial
            # displacement around the circumference so each supported pleat
            # has a real valley as well as a crest; keep the amplitude inside
            # the declared neutral-body clearance budget.
            displacement = depth*blend*math.cos(2*math.pi*position)
        else:
            displacement = depth*blend*(1-abs(2*position-1))
        radius = math.hypot(x-origin[0], y-origin[1])
        if radius <= 1e-9:
            raise ValueError("Skirt fold radial coordinate collapsed")
        mesh["vertices"][i] = [x+(x-origin[0])*displacement/radius,
                                y+(y-origin[1])*displacement/radius, z]
        moved += 1
        displacement_max = max(displacement_max, displacement)
    minimum_area = math.inf
    for face in mesh["faces"]:
        a, b, c = [Vector(mesh["vertices"][i]) for i in face]
        area = (b-a).cross(c-a).length/2
        if area <= 1e-12:
            raise ValueError("Skirt fold placement collapsed a triangle")
        minimum_area = min(minimum_area, area)
    return {"applied": True, "configuration": spec, "selectedVertexCount": len(vertices),
            "movedVertexCount": moved, "maximumRadialDisplacementM": displacement_max,
            "minimumTriangleAreaM2": minimum_area,
            "beforeVerticesSha256": hashlib.sha256(before.encode()).hexdigest(),
            "afterVerticesSha256": hashlib.sha256(json.dumps(mesh["vertices"], separators=(",", ":")).encode()).hexdigest(),
            "foldProfile": (
                "alternating-signed-cosine-rails"
                if spec["method"] == "supported-alternating-radial-pleat-rails-v2"
                else "outward-triangular"
            ),
            "canonicalFacesChanged": False, "sewnWaistDisplacementM": 0,
            "grantsFitAcceptance": False, "grantsVisualAcceptance": False}


def reconstruct_sewn_panel_interiors(mesh, pose, body_objects=None, target_path=None):
    """Harmonically place exclusive panel vertices inside their sewn boundary."""
    import hashlib
    import json
    import math
    from collections import defaultdict, deque
    from mathutils import Vector

    spec = pose.get("panelInteriorReconstruction")
    if spec is None:
        return {"applied": False}
    method = spec.get("method")
    if method not in {
        "harmonic-sewn-boundary-interpolation-v1",
        "bounded-sewn-panel-interior-relaxation-v1",
        "body-clearance-constrained-panel-relaxation-v1",
        "body-surface-wrap-exclusive-panel-interiors-v1",
        "triangle-preserving-body-surface-wrap-v1",
        "triangle-preserving-wrap-and-clearance-fairing-v1",
    }:
        raise ValueError("Unknown sewn-panel interior reconstruction method")
    piece_ids = spec.get("pieceIds")
    iterations = spec.get("maxIterations")
    tolerance = spec.get("toleranceM")
    max_displacement = spec.get("maximumDisplacementM")
    relaxation_strength = spec.get("relaxationStrength", 1.0)
    normal_clearance = spec.get("normalClearanceM")
    body_tree = None
    body_name = None
    if method in {
        "body-clearance-constrained-panel-relaxation-v1",
        "body-surface-wrap-exclusive-panel-interiors-v1",
        "triangle-preserving-body-surface-wrap-v1",
        "triangle-preserving-wrap-and-clearance-fairing-v1",
    }:
        from mathutils.bvhtree import BVHTree

        if not isinstance(body_objects, list) or not target_path:
            raise ValueError("Body-constrained panel relaxation requires explicit body inputs")
        shorts_spec = pose.get("upperSurfacePlacement", {}).get("shortsSurfacePlacement", {})
        if digest(target_path) != pose.get("targetSourceSha256"):
            raise ValueError("Body-constrained panel relaxation target source is stale")
        bodies = [
            obj for obj in body_objects
            if obj.type == "MESH" and obj.name.startswith(shorts_spec.get("bodyMeshNamePrefix", ""))
        ]
        if len(bodies) != 1:
            raise ValueError("Body-constrained panel relaxation requires one explicit target body")
        body = bodies[0]
        shape_values = {
            key.name: float(key.value)
            for key in body.data.shape_keys.key_blocks
        } if body.data.shape_keys else {}
        if any(abs(value) > 1e-8 for value in shape_values.values()):
            raise ValueError("Body-constrained panel relaxation requires zero-valued target Shape Keys")
        evaluated = body.evaluated_get(bpy.context.evaluated_depsgraph_get())
        data = evaluated.to_mesh()
        try:
            data.calc_loop_triangles()
            coordinates = [evaluated.matrix_world @ vertex.co for vertex in data.vertices]
            triangles = [tuple(triangle.vertices) for triangle in data.loop_triangles]
        finally:
            evaluated.to_mesh_clear()
        body_tree = BVHTree.FromPolygons(coordinates, triangles, all_triangles=True)
        body_name = body.name
    if (
        not isinstance(piece_ids, list)
        or not piece_ids
        or len(set(piece_ids)) != len(piece_ids)
        or not isinstance(iterations, int)
        or isinstance(iterations, bool)
        or not 1 <= iterations <= 10000
        or not isinstance(tolerance, (int, float))
        or isinstance(tolerance, bool)
        or not math.isfinite(tolerance)
        or tolerance <= 0
        or not isinstance(max_displacement, (int, float))
        or isinstance(max_displacement, bool)
        or not math.isfinite(max_displacement)
        or max_displacement <= 0
        or not isinstance(relaxation_strength, (int, float))
        or isinstance(relaxation_strength, bool)
        or not math.isfinite(relaxation_strength)
        or not 0 < relaxation_strength <= 1
        or (method == "body-clearance-constrained-panel-relaxation-v1"
            and (not isinstance(normal_clearance, (int, float))
                 or isinstance(normal_clearance, bool)
                 or not math.isfinite(normal_clearance)
                 or normal_clearance <= 0))
        or (method == "triangle-preserving-wrap-and-clearance-fairing-v1"
            and (not isinstance(normal_clearance, (int, float))
                 or isinstance(normal_clearance, bool)
                 or not math.isfinite(normal_clearance)
                 or normal_clearance <= 0))
    ):
        raise ValueError("Invalid sewn-panel interior reconstruction bounds")

    owners = defaultdict(set)
    adjacency = defaultdict(set)
    selected_faces = []
    for face, piece_id in zip(mesh["faces"], mesh["facePieceIds"]):
        for vertex in face:
            owners[vertex].add(piece_id)
        if piece_id in piece_ids:
            selected_faces.append(face)
            for first, second in zip(face, face[1:] + face[:1]):
                adjacency[first].add(second)
                adjacency[second].add(first)
    if not selected_faces:
        raise ValueError("Sewn-panel interior reconstruction found no selected faces")

    original = [Vector(point) for point in mesh["vertices"]]
    before = json.dumps(mesh["vertices"], separators=(",", ":"))
    moved_records = []
    total_iterations = 0
    piece_results = []
    clipped_vertex_count = 0
    maximum_requested_displacement = 0.0
    for piece_id in piece_ids:
        piece_vertices = {
            vertex
            for face, owner in zip(mesh["faces"], mesh["facePieceIds"])
            if owner == piece_id
            for vertex in face
        }
        boundary = {vertex for vertex in piece_vertices if len(owners[vertex]) > 1}
        interior = sorted(vertex for vertex in piece_vertices if owners[vertex] == {piece_id})
        if not boundary or not interior:
            raise ValueError(
                f"{piece_id} requires both sewn boundary and exclusive interior vertices"
            )
        reachable = set(boundary)
        queue = deque(sorted(boundary))
        while queue:
            current = queue.popleft()
            for neighbor in adjacency[current]:
                if neighbor in piece_vertices and neighbor not in reachable:
                    reachable.add(neighbor)
                    queue.append(neighbor)
        if reachable != piece_vertices:
            raise ValueError(
                f"{piece_id} has an interior component disconnected from its sewn boundary"
            )

        positions = {vertex: original[vertex].copy() for vertex in piece_vertices}
        converged = False
        triangle_limited_vertex_count = 0
        if method in {
            "triangle-preserving-body-surface-wrap-v1",
            "triangle-preserving-wrap-and-clearance-fairing-v1",
        }:
            interior_set = set(interior)
            incident_faces = defaultdict(list)
            for face in selected_faces:
                for vertex in face:
                    if vertex in interior_set:
                        incident_faces[vertex].append(face)

            def safe_candidate(vertex, candidate, current_positions):
                for face in incident_faces[vertex]:
                    points = [
                        candidate if index == vertex else current_positions[index]
                        for index in face
                    ]
                    first, second, third = points
                    trial_normal = (second - first).cross(third - first)
                    reference = [original[index] for index in face]
                    ref_normal = (reference[1] - reference[0]).cross(reference[2] - reference[0])
                    if trial_normal.length <= 2e-12 or trial_normal.dot(ref_normal) <= 0.0:
                        return False
                return True

            limited_vertices = set()
            maximum_delta = 0.0
            for vertex in interior:
                nearest, normal, _, distance = body_tree.find_nearest(original[vertex])
                if (nearest is None or normal is None or distance is None
                        or not math.isfinite(distance) or normal.length < .99):
                    raise ValueError(
                        f"{piece_id} triangle-preserving body wrap failed at sewn vertex {vertex}"
                    )
                target = nearest + normal * normal_clearance
                accepted = None
                fraction = 1.0
                for _ in range(25):
                    candidate = positions[vertex].lerp(target, fraction)
                    if safe_candidate(vertex, candidate, positions):
                        accepted = candidate
                        break
                    fraction *= 0.5
                if accepted is None:
                    limited_vertices.add(vertex)
                    continue
                maximum_delta = max(
                    maximum_delta, (accepted - positions[vertex]).length
                )
                positions[vertex] = accepted
            total_iterations += 1
            if method == "triangle-preserving-wrap-and-clearance-fairing-v1":
                converged = False
                for iteration in range(1, iterations + 1):
                    maximum_delta = 0.0
                    step_positions = {
                        vertex: point.copy() for vertex, point in positions.items()
                    }
                    for vertex in interior:
                        neighbors = [index for index in adjacency[vertex] if index in piece_vertices]
                        if not neighbors:
                            raise ValueError(f"{piece_id} has an isolated interior vertex {vertex}")
                        target = sum((positions[index] for index in neighbors), Vector()) / len(neighbors)
                        candidate = positions[vertex].lerp(target, relaxation_strength)
                        nearest, normal, _, distance = body_tree.find_nearest(candidate)
                        if (nearest is None or normal is None or distance is None
                                or not math.isfinite(distance) or normal.length < .99):
                            raise ValueError(
                                f"{piece_id} fairing projection failed at sewn vertex {vertex}"
                            )
                        signed_offset = (candidate - nearest).dot(normal)
                        if not math.isfinite(signed_offset):
                            raise ValueError(
                                f"{piece_id} fairing projection is nonfinite at sewn vertex {vertex}"
                            )
                        if signed_offset < normal_clearance:
                            candidate = nearest + normal * normal_clearance
                        accepted = None
                        fraction = 1.0
                        for _ in range(25):
                            trial = positions[vertex].lerp(candidate, fraction)
                            if safe_candidate(vertex, trial, positions):
                                accepted = trial
                                break
                            fraction *= 0.5
                        if accepted is None:
                            limited_vertices.add(vertex)
                            continue
                        limited_vertices.discard(vertex)
                        maximum_delta = max(
                            maximum_delta, (accepted - positions[vertex]).length
                        )
                        step_positions[vertex] = accepted
                    positions = step_positions
                    if maximum_delta <= tolerance and not limited_vertices:
                        converged = True
                        break
                total_iterations += iteration
            triangle_limited_vertex_count = len(limited_vertices)
        elif method == "body-surface-wrap-exclusive-panel-interiors-v1":
            maximum_delta = 0.0
            for vertex in interior:
                nearest, normal, _, distance = body_tree.find_nearest(original[vertex])
                if (nearest is None or normal is None or distance is None
                        or not math.isfinite(distance) or normal.length < .99):
                    raise ValueError(
                        f"{piece_id} direct body wrap failed at sewn vertex {vertex}"
                    )
                candidate = nearest + normal * normal_clearance
                if any(not math.isfinite(float(component)) for component in candidate):
                    raise ValueError(
                        f"{piece_id} direct body wrap produced nonfinite vertex {vertex}"
                    )
                maximum_delta = max(
                    maximum_delta, (candidate - original[vertex]).length
                )
                positions[vertex] = candidate
            converged = True
            total_iterations += 1
        else:
            for iteration in range(1, iterations + 1):
                maximum_delta = 0.0
                step_positions = (
                    {vertex: point.copy() for vertex, point in positions.items()}
                    if body_tree is not None else positions
                )
                for vertex in interior:
                    neighbors = [index for index in adjacency[vertex] if index in piece_vertices]
                    if not neighbors:
                        raise ValueError(f"{piece_id} has an isolated interior vertex {vertex}")
                    target = sum((positions[index] for index in neighbors), Vector()) / len(neighbors)
                    candidate = positions[vertex] + (target - positions[vertex]) * relaxation_strength
                    if body_tree is not None:
                        nearest, normal, _, distance = body_tree.find_nearest(candidate)
                        if (nearest is None or normal is None or distance is None
                                or not math.isfinite(distance) or normal.length < .99):
                            raise ValueError(
                                f"{piece_id} body-clearance projection failed at sewn vertex {vertex}"
                            )
                        signed_offset = (candidate - nearest).dot(normal)
                        if not math.isfinite(signed_offset):
                            raise ValueError(
                                f"{piece_id} body-clearance projection is nonfinite at sewn vertex {vertex}"
                            )
                        if signed_offset < normal_clearance:
                            candidate = nearest + normal * normal_clearance
                    delta = (candidate - positions[vertex]).length
                    maximum_delta = max(maximum_delta, delta)
                    step_positions[vertex] = candidate
                if body_tree is not None:
                    positions = step_positions
                if maximum_delta <= tolerance:
                    converged = True
                    total_iterations += iteration
                    break
        if not converged and method == "harmonic-sewn-boundary-interpolation-v1":
            raise ValueError(f"{piece_id} harmonic interpolation did not converge")
        if not converged:
            # The bounded relaxation method is intentionally a finite trial,
            # not a claim that the entire panel reached harmonic equilibrium.
            total_iterations += iterations
        piece_results.append({
            "pieceId": piece_id,
            "converged": converged,
            "iterations": 1 if method in {"body-surface-wrap-exclusive-panel-interiors-v1", "triangle-preserving-body-surface-wrap-v1"} else (iteration if converged else iterations),
            "maximumFinalDeltaM": 0.0 if method == "body-surface-wrap-exclusive-panel-interiors-v1" else maximum_delta,
            "triangleLimitedVertexCount": triangle_limited_vertex_count,
        })
        for vertex in interior:
            requested = positions[vertex] - original[vertex]
            requested_displacement = requested.length
            maximum_requested_displacement = max(
                maximum_requested_displacement, requested_displacement
            )
            clipped = requested_displacement > max_displacement
            if clipped and method != "bounded-sewn-panel-interior-relaxation-v1":
                raise ValueError(
                    f"{piece_id} interior vertex {vertex} displacement "
                    f"{requested_displacement:.6f} m exceeds {max_displacement:.6f} m"
                )
            if clipped and method == "bounded-sewn-panel-interior-relaxation-v1":
                positions[vertex] = (
                    original[vertex]
                    + requested * (max_displacement / requested_displacement)
                )
                clipped_vertex_count += 1
            displacement = (positions[vertex] - original[vertex]).length
            mesh["vertices"][vertex] = list(positions[vertex])
            moved_records.append(
                {
                    "pieceId": piece_id,
                    "vertexIndex": vertex,
                    "requestedDisplacementM": requested_displacement,
                    "displacementM": displacement,
                    "clippedToConfiguredMaximum": clipped,
                }
            )

    minimum_area = math.inf
    for face in selected_faces:
        first, second, third = [Vector(mesh["vertices"][index]) for index in face[:3]]
        area = (second - first).cross(third - first).length / 2
        if area <= 1e-12:
            raise ValueError("Sewn-panel interior reconstruction collapsed a triangle")
        minimum_area = min(minimum_area, area)
    after = json.dumps(mesh["vertices"], separators=(",", ":"))
    return {
        "applied": True,
        "method": method,
        "pieceIds": piece_ids,
        "movedExclusiveVertexCount": len(moved_records),
        "iterations": total_iterations,
        "relaxationStrength": relaxation_strength,
        "normalClearanceM": normal_clearance if body_tree is not None else None,
        "bodyObject": body_name,
        "converged": all(result["converged"] for result in piece_results),
        "terminationReason": (
            "direct-surface-projection-completed"
            if method == "body-surface-wrap-exclusive-panel-interiors-v1"
            else "local-triangle-backoff-completed"
            if method == "triangle-preserving-body-surface-wrap-v1"
            else "tolerance-reached"
            if all(result["converged"] for result in piece_results)
            else "configured-iteration-budget-reached"
        ),
        "maximumFinalDeltaM": max(result["maximumFinalDeltaM"] for result in piece_results),
        "pieceResults": piece_results,
        "maximumDisplacementM": max(record["displacementM"] for record in moved_records),
        "maximumRequestedDisplacementM": maximum_requested_displacement,
        "clippedVertexCount": clipped_vertex_count,
        "triangleLimitedVertexCount": sum(item["triangleLimitedVertexCount"] for item in piece_results),
        "minimumTriangleAreaM2": minimum_area,
        "sewnBoundaryVerticesMoved": 0,
        "beforeVerticesSha256": hashlib.sha256(before.encode()).hexdigest(),
        "afterVerticesSha256": hashlib.sha256(after.encode()).hexdigest(),
        "records": moved_records,
        "grantsFitOrAppearanceAcceptance": False,
        "evidenceBoundary": spec["evidenceBoundary"],
    }


def main():
    raw = sys.argv[sys.argv.index("--") + 1:]
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", required=True)
    job = read(Path(parser.parse_args(raw).job))
    mesh_path = resolve(os.environ["IMAGE2OUTFIT_SEWN_MESH_PATH"])
    mesh = read(mesh_path)
    pipeline = job["garmentPipeline"]
    expected = {
        "patternSha256": digest(resolve(pipeline["patternContractPath"])),
        "stitchGraphSha256": digest(resolve(pipeline["stitchGraphPath"])),
    }
    for name, value in expected.items():
        if mesh["canonicalInputs"][name] != value:
            raise ValueError(f"Sewn mesh input is stale: {name}")
    if mesh["topology"]["degenerateFaceCount"] or mesh["topology"]["nonManifoldEdgeCount"]:
        raise ValueError("Rejected sewn topology cannot be imported as a product prototype")
    if mesh["productId"] != job["id"] or mesh.get("coordinateSystem") != "blender-z-up":
        raise ValueError("Sewn mesh product or coordinate frame mismatch")
    if mesh["units"] != "meter" or not mesh["vertices"] or not mesh["faces"]:
        raise ValueError("Sewn mesh must contain nonempty geometry in meters")
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    bpy.ops.import_scene.fbx(filepath=str(resolve(job["targetSourcePath"])))
    body_objects = list(bpy.context.scene.objects)
    for obj in body_objects:
        obj["prototypeRole"] = "target-avatar-reference-only"
    pose = read(resolve(pipeline["assemblyPosePath"]))
    crease_evidence = split_declared_skirt_creases(mesh, pose)
    # Preserve bounded, stable vertex trajectories in the existing build report.
    from collections import defaultdict
    trace_owners = defaultdict(set)
    for face, owner in zip(mesh["faces"], mesh["facePieceIds"]):
        for vertex in face:
            trace_owners[vertex].add(owner)
    trace_ids = [i for i, point in enumerate(mesh["vertices"]) if point[2] >= .98 and abs(point[0]) <= .12 and any(p.startswith("jacket-") or p == "stand-collar" for p in trace_owners[i])]
    neck_trace = {i: {"vertexIndex": i, "pieceIds": sorted(trace_owners[i]), "coordinatesByStageM": {"native-sewn": list(mesh["vertices"][i])}} for i in trace_ids}
    def trace_stage(name):
        for i in trace_ids:
            neck_trace[i]["coordinatesByStageM"][name] = list(mesh["vertices"][i])
    collar_evidence = {"applied": False}
    if "collarContourPlacement" in pose:
        collar_pose = dict(pose, bodyContourPlacement=pose["collarContourPlacement"])
        collar_evidence = place_on_measured_contours(mesh, body_objects, collar_pose, resolve(job["targetSourcePath"]))
    trace_stage("collar-contour")
    contour_evidence = place_on_measured_contours(mesh, body_objects, pose, resolve(job["targetSourcePath"]))
    trace_stage("torso-contour")
    upper_surface_evidence = place_on_measured_upper_surface(mesh, body_objects, pose, resolve(job["targetSourcePath"]))
    trace_stage("upper-surface")
    shorts_surface_evidence = place_on_measured_upper_surface(
        mesh, body_objects, pose, resolve(job["targetSourcePath"]),
        placement_key="upperSurfacePlacement.shortsSurfacePlacement",
    )
    trace_stage("shorts-surface")
    panel_interior_evidence = reconstruct_sewn_panel_interiors(
        mesh, pose, body_objects=body_objects, target_path=resolve(job["targetSourcePath"])
    )
    skirt_envelope_evidence = {"applied": False}
    native_angular_vertices = [list(point) for point in mesh["vertices"]]
    if "skirtEnvelopePlacement" in pose:
        skirt_pose = dict(pose, bodyContourPlacement=pose["skirtEnvelopePlacement"])
        skirt_envelope_evidence = place_on_measured_contours(mesh, body_objects, skirt_pose, resolve(job["targetSourcePath"]))
    waistband_evidence = {"applied": False}
    if "waistbandContourPlacement" in pose:
        waistband_pose = dict(pose, bodyContourPlacement=pose["waistbandContourPlacement"])
        waistband_evidence = place_on_measured_contours(mesh, body_objects, waistband_pose, resolve(job["targetSourcePath"]), angular_source_vertices=native_angular_vertices)
    fold_evidence = place_declared_skirt_folds(mesh, pose, native_angular_vertices)
    final_shorts_evidence = measure_final_short_surface(
        mesh, body_objects, pose, resolve(job["targetSourcePath"])
    )
    data = bpy.data.meshes.new(job["id"] + "-sewn-surface")
    data.from_pydata(mesh["vertices"], [], mesh["faces"])
    data.update()
    # The garment panels are triangulated, but their visible cloth surfaces
    # are continuous. Flat face normals made the current jacket read as hard
    # triangular facets in the directly inspected V20 renders. Smooth only
    # the garment surface normals; this does not move vertices or change the
    # sewn topology and does not grant appearance acceptance.
    for polygon in data.polygons:
        polygon.use_smooth = True
    owners = mesh["facePieceIds"]
    pieces = sorted(set(owners))
    if len(owners) != len(data.polygons):
        raise ValueError("Sewn face ownership is incomplete")
    ownership = data.attributes.new("canonical_piece_index", "INT", "FACE")
    for face, owner in zip(ownership.data, owners):
        face.value = pieces.index(owner)
    garment = bpy.data.objects.new(job["id"], data)
    bpy.context.collection.objects.link(garment)
    garment["prototypeRole"] = "unfitted-unweighted-sewn-pattern"
    garment["sewnMeshSha256"] = digest(mesh_path)
    garment["sourcePatternSha256"] = expected["patternSha256"]
    garment["canonicalPieceIds"] = json.dumps(pieces)
    bpy.ops.object.select_all(action="DESELECT")
    garment.select_set(True)
    bpy.context.view_layer.objects.active = garment
    recipe = read(resolve(pipeline["materialRecipePath"]))
    spec = recipe["prototypeMaterial"]
    material = bpy.data.materials.new(spec["name"])
    material.use_nodes = True
    shader = material.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*spec["baseColorLinearRgb"], 1)
    shader.inputs["Roughness"].default_value = spec["roughness"]
    material["evidenceBoundary"] = recipe["evidenceBoundary"]
    garment.data.materials.append(material)
    prototype_edge_trim = add_prototype_edge_trim(mesh, job, pieces, recipe)
    prototype_surface_motifs = add_prototype_surface_motifs(mesh, job, recipe)
    source = resolve(job.get("manufacturingBlendPath", job["blendPath"]))
    source.parent.mkdir(parents=True, exist_ok=True)
    # The workflow transaction owns rollback; avoid undeclared .blend1 writes.
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(source))
    report = {
        "schemaVersion": 1, "productId": job["id"], "passed": False,
        "buildInvocationId": os.environ.get("IMAGE2OUTFIT_BUILD_INVOCATION_ID"),
        "measuredWaistbandPlacement": waistband_evidence,
        "declaredSkirtFoldPlacement": fold_evidence,
        "declaredSkirtCreaseTopology": crease_evidence,
        "buildDisposition": "EDITABLE_SEWN_PROTOTYPE_ONLY",
        "prototypeEdgeTrim": prototype_edge_trim,
        "prototypeSurfaceMotifs": prototype_surface_motifs,
        "sourceBlendSha256": digest(source), "sewnMeshSha256": digest(mesh_path),
        "canonicalInputs": expected,
        "measuredContourPlacement": contour_evidence,
        "measuredUpperSurfacePlacement": upper_surface_evidence,
        "measuredShortsSurfacePlacement": shorts_surface_evidence,
        "finalShortSurfaceMeasurement": final_shorts_evidence,
        "sewnPanelInteriorReconstruction": panel_interior_evidence,
        "measuredSkirtEnvelopePlacement": skirt_envelope_evidence,
        "measuredCollarPlacement": collar_evidence,
        "necklinePlacementTrace": {"coordinateSystem": "blender-z-up", "selection": {"nativeMinimumZM": .98, "nativeMaximumAbsXM": .12}, "records": list(neck_trace.values()), "evidenceBoundary": "Original sewn vertex IDs/face ownership and per-stage coordinates; diagnostic only, not fit or appearance acceptance."},
        "metrics": {"vertices": len(data.vertices), "triangles": len(data.polygons),
                    "unweightedVertices": len(data.vertices),
                    "degenerateTriangles": mesh["topology"]["degenerateFaceCount"]},
        "surfaceShading": {"mode": "SMOOTH", "smoothPolygonCount": len(data.polygons),
                            "flatPolygonCount": sum(not polygon.use_smooth for polygon in data.polygons),
                            "vertexCoordinatesChanged": False, "grantsVisualAcceptance": False},
        "geometryGate": {"checks": {"sewnTopologyValid": True,
            "avatarFitVerified": False, "deformWeightsVerified": False}},
        "pending": ["panel placement and physical cloth settling", "avatar fit",
            "deform weights and Shape Keys", "FBX export", "rendered appearance",
            "Unity and VRChat runtime"],
    }
    private_report_path = os.environ.get("IMAGE2OUTFIT_PRIVATE_BUILD_REPORT_PATH")
    if not private_report_path:
        raise ValueError("pipeline must provide a private build-report destination")
    report_path = Path(private_report_path).expanduser().resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
