#if UNITY_EDITOR
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using UnityEditor;
using UnityEditor.Animations;
using UnityEditor.SceneManagement;
using UnityEngine;
using VRC.SDKBase.Validation.Performance;
using VRC.SDKBase.Validation.Performance.Stats;

namespace Image2Outfit.Editor
{
    /// <summary>
    /// Plays the integrated avatar through fixed poses with the real Modular Avatar bake, constraints and PhysBones,
    /// photographs every pose and records the numeric failures. Poses named by job.posePaths are also delivered there.
    /// The pictures still need a human eye; this report never states visual acceptance.
    /// </summary>
    [InitializeOnLoad]
    internal static class OutfitPlayModeCheck
    {
        private const string Key = "Image2Outfit.OutfitPlayModeCheck";
        private const string Work = "Assets/_Local/PlayModeCheck";

        private const float PoseSeconds = 2.5f;

        private sealed class Pose
        {
            public string name;
            public float height = 1f;
            public float pitch;
            public Dictionary<string, float> muscles = new Dictionary<string, float>();
        }

        // Muscle values per pose. "* " stands for both sides; anything not listed keeps the standing value.
        private static readonly Dictionary<string, float> Standing = new Dictionary<string, float>
        {
            { "* Arm Down-Up", -0.75f }, { "* Arm Front-Back", 0f }, { "* Shoulder Down-Up", 0f },
            { "* Shoulder Front-Back", 0f }, { "* Arm Twist In-Out", 0f }, { "* Forearm Stretch", 0.9f },
            { "* Upper Leg Front-Back", 0.6f }, { "* Lower Leg Stretch", 1f }, { "* Foot Up-Down", 0f },
            { "Spine Front-Back", 0f },
        };

        private static readonly Pose[] Poses =
        {
            new Pose { name = "neutral" },
            new Pose
            {
                name = "arms-up",
                muscles = { { "* Arm Down-Up", 1f }, { "* Shoulder Down-Up", 0.6f } },
            },
            new Pose
            {
                name = "step",
                muscles =
                {
                    { "Left Upper Leg Front-Back", 0.95f }, { "Right Upper Leg Front-Back", 0.25f },
                    { "* Forearm Stretch", 0.5f },
                },
            },
            new Pose
            {
                name = "one-arm",
                muscles = { { "Left Arm Down-Up", 1f }, { "Left Shoulder Down-Up", 0.6f } },
            },
            new Pose
            {
                name = "arm-cross",
                muscles =
                {
                    { "* Arm Down-Up", -0.55f }, { "* Arm Front-Back", -0.4f }, { "* Forearm Stretch", -0.2f },
                    { "* Arm Twist In-Out", -0.8f },
                },
            },
            new Pose
            {
                name = "arms-forward",
                muscles = { { "* Arm Down-Up", 0.1f }, { "* Arm Front-Back", -0.55f } },
            },
            new Pose
            {
                name = "arms-back",
                muscles = { { "* Arm Down-Up", -0.5f }, { "* Arm Front-Back", 0.45f }, { "* Forearm Stretch", 0.5f } },
            },
            new Pose
            {
                name = "arms-back-bent",
                muscles = { { "* Arm Down-Up", -0.5f }, { "* Arm Front-Back", 0.45f }, { "* Forearm Stretch", -0.8f } },
            },
            new Pose
            {
                name = "sit",
                height = 0.62f,
                muscles =
                {
                    { "* Arm Down-Up", -0.6f }, { "* Forearm Stretch", 0.5f },
                    { "* Upper Leg Front-Back", -0.75f }, { "* Lower Leg Stretch", -0.35f },
                },
            },
            new Pose
            {
                name = "crouch",
                height = 0.45f,
                muscles =
                {
                    { "* Arm Down-Up", -0.6f }, { "* Forearm Stretch", 0.4f }, { "Spine Front-Back", -0.3f },
                    { "* Upper Leg Front-Back", -0.95f }, { "* Lower Leg Stretch", -0.9f }, { "* Foot Up-Down", -0.4f },
                },
            },
            new Pose
            {
                name = "prone",
                height = 0.14f,
                pitch = 90f,
                muscles = { { "* Arm Down-Up", 0.6f }, { "* Forearm Stretch", 0.6f } },
            },
        };

        private static readonly (string name, float yaw)[] Views =
        {
            ("front", 0f), ("three-quarter", 35f), ("left", 90f), ("back", 180f),
        };

        [Serializable]
        private sealed class Job
        {
            public string id;
            public string prefabAssetPath;
            public string integratedPrefabAssetPath;
            public string productRoot;
            public string poseInspectionBodyRenderer;
            public string fbxAssetPath;
            public string[] requiredFitShapeKeys;
            public bool forearmClearancePlanes;
        }

        [Serializable]
        private sealed class Report
        {
            public bool passed;
            public string visualAcceptance = "UNVERIFIED";
            public string performance;
            public int triangles;
            public List<string> errors = new List<string>();
            public List<string> images = new List<string>();
            public List<string> inspectionImages = new List<string>();
            public string candidateManifestSha256;
            public string outfitFbxSha256;
            public List<InspectionRecord> inspectionImageHashes = new List<InspectionRecord>();
            public List<OverlapRecord> projectedOverlap = new List<OverlapRecord>();
            public List<SurfaceDistanceRecord> surfaceDistances = new List<SurfaceDistanceRecord>();
            public string surfaceCorrectionSha256;
            public List<StretchRecord> garmentStretch = new List<StretchRecord>();
            public List<HalfArmMotionRecord> halfArmMotion = new List<HalfArmMotionRecord>();
            public List<FitShapeKeyRecord> fitShapeKeys = new List<FitShapeKeyRecord>();
            public List<FitPoseRecord> fitPoseComparisons = new List<FitPoseRecord>();
            public List<FitPoseRecord> forearmFitComparisons = new List<FitPoseRecord>();
        }

        [Serializable]
        private sealed class FitPoseRecord
        {
            public string pose;
            public string key;
            public float weight;
            public int baselineOuter;
            public int adjustedOuter;
            public int baselineLining;
            public int adjustedLining;
            public int baselineForearmHand;
            public int adjustedForearmHand;
        }

        [Serializable]
        private sealed class FitShapeKeyRecord
        {
            public string renderer;
            public string name;
            public float maximumDisplacementMm;
            public int movedVertices;
            public float restoredWeight;
        }

        [Serializable]
        private sealed class SurfaceDistanceRecord
        {
            public string pose;
            public int garmentVertices;
            public int within30Mm;
            public int behindSurface1Mm;
            public int behindSurface3Mm;
            public float minimumSignedMm;
            public int minimumVertexIndex;
            public Vector3 minimumWorldPosition;
            public float nearestAbsoluteMm;
            public Vector3 bodyWorldCentre;
            public Vector3 bodyWorldSize;
            public Vector3 garmentWorldCentre;
            public Vector3 garmentWorldSize;
            public List<SurfaceRegionRecord> regions = new List<SurfaceRegionRecord>();
            public int intersectingGarmentTriangles;
            public int intersectingOuterTriangles;
            public int intersectingOuterForearmHandTriangles;
            public int intersectingCollarTriangles;
            public int intersectingLiningTriangles;
            public List<Vector2> intersectionOuterUvs = new List<Vector2>();
            public List<IntersectionUvBin> intersectionOuterUvBins = new List<IntersectionUvBin>();
            public float skinReconstructionP95Mm;
            public float skinReconstructionMaximumMm;
        }

        [Serializable]
        private sealed class IntersectionUvBin
        {
            public Vector2 minimum;
            public Vector2 maximum;
            public int triangles;
        }

        [Serializable]
        private sealed class SurfaceCorrection
        {
            public Vector3 rest;
            public Vector2 uv;
            public Vector3 delta;
            public float requestedWorldMm;
        }

        [Serializable]
        private sealed class SurfaceCorrections
        {
            public string outfitFbxSha256;
            public List<SurfaceCorrection> vertices = new List<SurfaceCorrection>();
        }

        private static SurfaceCorrections corrections;
        private struct ClearancePlane
        {
            public Vector3 gradient;
            public float minimum;
        }
        private static List<ClearancePlane>[] clearancePlanes;
        private static bool forearmClearancePlanes;
        private static bool[] forearmAffected;

        [Serializable]
        private sealed class SurfaceRegionRecord
        {
            public string region;
            public int vertices;
            public int within30Mm;
            public int behindSurface1Mm;
            public int behindSurface3Mm;
            public float minimumSignedMm;
            public int minimumVertexIndex = -1;
            public Vector2 minimumUv;
            public Vector3 minimumWorldPosition;
        }

        [Serializable]
        private sealed class HalfArmMotionRecord
        {
            public string pose;
            public string side;
            public string status;
            public float sourceAngleDegrees;
            public float helperAngleDegrees;
            public float expectedHalfAngleErrorDegrees;
        }

        [Serializable]
        private sealed class StretchRecord
        {
            public string pose;
            public string renderer;
            public string meshAssetPath;
            public int edgeSamples;
            public int edgesAboveDouble;
            public float percentile95;
            public float maximum;
            public Vector3 worstRestLocal;
            public float worstRestLengthMm;
            public float worstPosedLengthMm;
            public string worstVertexAWeights;
            public string worstVertexBWeights;
            public int worstVertexAIndex;
            public int worstVertexBIndex;
            public Vector2 worstVertexAUv;
            public Vector2 worstVertexBUv;
            public bool weightProbeMeasured;
            public float worstWeightDrivenDisplacementMm;
            public float worstSameWeightsPosedLengthMm;
            public float worstProbeBakeResidualMm;
        }

        [Serializable]
        private sealed class InspectionRecord
        {
            public string path;
            public string sha256;
        }

        [Serializable]
        private sealed class OverlapRecord
        {
            public string pose;
            public string view;
            public string image;
            public int garmentPixels;
            public int bodyOverGarmentPixels;
        }

        private static string FileHash(string path)
        {
            using (var sha = SHA256.Create())
            using (var stream = File.OpenRead(path))
                return BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
        }

        private static readonly Report Result = new Report();
        private static GameObject avatar;
        private static string[] outfitRenderers;
        private static string output;
        private static string delivery;
        private static string inspectionBody;
        private static Vector3[] neutralHaoriVertices;
        private static readonly Dictionary<string, Quaternion> neutralArmRotations =
            new Dictionary<string, Quaternion>();
        private static int shot;

        static OutfitPlayModeCheck()
        {
            if (SessionState.GetBool(Key, false))
                EditorApplication.update += Tick;
        }

        private static string Argument(string name)
        {
            var arguments = Environment.GetCommandLineArgs();
            var index = Array.IndexOf(arguments, name);
            return index >= 0 && index + 1 < arguments.Length
                ? arguments[index + 1]
                : throw new ArgumentException(name + " is required");
        }

        private static Job ReadJob()
        {
            return JsonUtility.FromJson<Job>(File.ReadAllText(Argument("-image2outfitJob")));
        }

        public static void Run()
        {
            corrections = null;
            clearancePlanes = null;
            var job = ReadJob();
            Directory.CreateDirectory(Work);
            AssetDatabase.Refresh();
            var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            var instance = (GameObject)PrefabUtility.InstantiatePrefab(
                AssetDatabase.LoadAssetAtPath<GameObject>(job.integratedPrefabAssetPath));
            instance.name = "Avatar";
            var clip = PoseClip();
            AssetDatabase.CreateAsset(clip, Work + "/pose.anim");
            var animator = instance.GetComponent<Animator>();
            animator.runtimeAnimatorController =
                AnimatorController.CreateAnimatorControllerAtPathWithClip(Work + "/pose.controller", clip);
            // Batch mode has no camera between shots. Culled animation would freeze the bones that PhysBones react to.
            animator.cullingMode = AnimatorCullingMode.AlwaysAnimate;

            var light = new GameObject("Light").AddComponent<Light>();
            light.type = LightType.Directional;
            light.intensity = 0.62f;
            light.shadows = LightShadows.Soft;
            light.transform.rotation = Quaternion.Euler(38f, 205f, 0f);
            RenderSettings.ambientMode = UnityEngine.Rendering.AmbientMode.Flat;
            RenderSettings.ambientLight = new Color(0.30f, 0.32f, 0.36f);
            EditorSceneManager.SaveScene(scene, Work + "/check.unity");
            SessionState.SetBool(Key, true);
            EditorApplication.EnterPlaymode();
        }

        private static AnimationClip PoseClip()
        {
            var clip = new AnimationClip();
            void Curve(string property, Func<Pose, float> value)
            {
                var curve = new AnimationCurve();
                for (var i = 0; i < Poses.Length; i++)
                {
                    curve.AddKey(new Keyframe(i * PoseSeconds + (i == 0 ? 0f : 0.9f), value(Poses[i]), 0f, 0f));
                    curve.AddKey(new Keyframe((i + 1) * PoseSeconds, value(Poses[i]), 0f, 0f));
                }
                clip.SetCurve("", typeof(Animator), property, curve);
            }

            foreach (var pair in Standing)
            {
                foreach (var side in pair.Key[0] == '*' ? new[] { "Left", "Right" } : new[] { "" })
                {
                    var muscle = pair.Key.Replace("*", side);
                    Curve(muscle, pose =>
                        pose.muscles.TryGetValue(muscle, out var own) ? own
                        : pose.muscles.TryGetValue(pair.Key, out var both) ? both : pair.Value);
                }
            }
            Curve("RootT.x", _ => 0f);
            Curve("RootT.y", pose => pose.height);
            Curve("RootT.z", _ => 0f);
            Curve("RootQ.x", pose => Mathf.Sin(0.5f * pose.pitch * Mathf.Deg2Rad));
            Curve("RootQ.y", _ => 0f);
            Curve("RootQ.z", _ => 0f);
            Curve("RootQ.w", pose => Mathf.Cos(0.5f * pose.pitch * Mathf.Deg2Rad));
            return clip;
        }

        private static void Tick()
        {
            if (!EditorApplication.isPlaying)
                return;
            try
            {
                if (avatar == null)
                    Begin();
                if (Time.time >= (shot + 1) * PoseSeconds - 0.05f)
                {
                    CheckBounds(Poses[shot].name);
                    Photograph(Poses[shot].name);
                    shot++;
                }
                if (shot < Poses.Length)
                    return;
            }
            catch (Exception exception)
            {
                Result.errors.Add(exception.ToString());
            }

            EditorApplication.update -= Tick;
            SessionState.SetBool(Key, false);
            Result.passed = Result.errors.Count == 0;
            if (Result.passed && corrections != null)
            {
                SolveClearancePlanes();
                corrections.outfitFbxSha256 = Result.outfitFbxSha256;
                var path = Path.Combine(output, "surface-corrections.json");
                File.WriteAllText(path, JsonUtility.ToJson(corrections));
                Result.surfaceCorrectionSha256 = FileHash(path);
            }
            if (output != null)
                File.WriteAllText(Path.Combine(output, "play-check.json"), JsonUtility.ToJson(Result, true));
            foreach (var error in Result.errors)
                Debug.LogError("OutfitPlayModeCheck: " + error);
            EditorApplication.Exit(Result.passed ? 0 : 2);
        }

        private static void Begin()
        {
            var job = ReadJob();
            output = Path.GetFullPath($".image2outfit/products/{job.id}/reports/play-check");
            inspectionBody = job.poseInspectionBodyRenderer;
            forearmClearancePlanes = job.forearmClearancePlanes;
            if (!string.IsNullOrEmpty(inspectionBody))
            {
                // The candidate is created only after the technical checks. A later
                // inspection binds to the finalized candidate manifest as well.
                var candidatePath = Path.GetFullPath(
                    $".image2outfit/products/{job.id}/candidate/candidate-manifest.json");
                Result.candidateManifestSha256 = File.Exists(candidatePath) ? FileHash(candidatePath) : null;
                Result.outfitFbxSha256 = FileHash(Path.GetFullPath(job.fbxAssetPath));
            }
            Directory.CreateDirectory(output);
            delivery = job.productRoot + "/Previews/Poses";
            Directory.CreateDirectory(delivery);
            Time.captureFramerate = 60;
            avatar = GameObject.Find("Avatar");
            outfitRenderers = AssetDatabase.LoadAssetAtPath<GameObject>(job.prefabAssetPath)
                .GetComponentsInChildren<SkinnedMeshRenderer>(true).Select(item => item.name).ToArray();

            var stats = new AvatarPerformanceStats(false);
            AvatarPerformance.CalculatePerformanceStats(job.id, avatar, stats, false);
            Result.performance = stats.GetPerformanceRatingForCategory(AvatarPerformanceCategory.Overall).ToString();
            Result.triangles = stats.polyCount ?? 0;
            var found = Outfit().ToArray();
            if (found.Length != outfitRenderers.Length)
                Result.errors.Add($"{found.Length} of {outfitRenderers.Length} outfit renderers survived the bake");
            foreach (var renderer in found)
            {
                if (renderer.bones.Any(bone => bone == null))
                    Result.errors.Add($"{renderer.name}: missing bone after the bake");
                if (renderer.sharedMaterials.Any(material => material == null))
                    Result.errors.Add($"{renderer.name}: missing material after the bake");
            }
        }

        private static IEnumerable<SkinnedMeshRenderer> Outfit()
        {
            return avatar.GetComponentsInChildren<SkinnedMeshRenderer>(true)
                .Where(item => outfitRenderers.Contains(item.name));
        }

        /// <summary>Vertices outside the culling bounds make the garment vanish at some camera angles.</summary>
        private static void CheckBounds(string pose)
        {
            if (pose == "neutral") CheckFitShapeKeys();
            if (!string.IsNullOrEmpty(inspectionBody))
                MeasureHalfArmMotion(pose);
            foreach (var renderer in Outfit())
            {
                var mesh = new Mesh();
                renderer.BakeMesh(mesh, true);
                var bounds = renderer.bounds;
                bounds.Expand(0.002f);
                var matrix = renderer.transform.localToWorldMatrix;
                var outside = mesh.vertices.Count(vertex => !bounds.Contains(matrix.MultiplyPoint3x4(vertex)));
                if (outside > 0)
                    Result.errors.Add($"{pose}: {renderer.name} has {outside} vertices outside its culling bounds");
                UnityEngine.Object.Destroy(mesh);
                if (!string.IsNullOrEmpty(inspectionBody) && renderer.name == "Haori")
                {
                    MeasureStretch(renderer, pose);
                    MeasureBodySurface(renderer, pose);
                }
            }
        }

        private static void CheckFitShapeKeys()
        {
            var required = ReadJob().requiredFitShapeKeys;
            if (required == null || required.Length == 0) return;
            foreach (var name in required)
            {
                var matches = Outfit().SelectMany(r => Enumerable.Range(0, r.sharedMesh.blendShapeCount)
                    .Where(i => r.sharedMesh.GetBlendShapeName(i) == name ||
                                r.sharedMesh.GetBlendShapeName(i).EndsWith("_" + name, StringComparison.Ordinal))
                    .Select(i => (renderer: r, index: i))).ToArray();
                if (matches.Length != 1)
                    throw new InvalidOperationException("Expected one imported fit shape key: " + name);
                var (renderer, index) = matches[0];
                var original = renderer.GetBlendShapeWeight(index);
                var baseline = new Mesh();
                var changed = new Mesh();
                try
                {
                    renderer.SetBlendShapeWeight(index, 0f);
                    renderer.BakeMesh(baseline);
                    renderer.SetBlendShapeWeight(index, 100f);
                    renderer.BakeMesh(changed);
                    var a = baseline.vertices;
                    var b = changed.vertices;
                    var record = new FitShapeKeyRecord { renderer = renderer.name, name = name };
                    for (var i = 0; i < a.Length; i++)
                    {
                        // BakeMesh without useScale returns the same coordinates
                        // used by MeasureStretch. Applying the FBX transform
                        // again would count its import scale twice.
                        var mm = Vector3.Distance(b[i], a[i]) * 1000f;
                        record.maximumDisplacementMm = Mathf.Max(record.maximumDisplacementMm, mm);
                        if (mm > 0.01f) record.movedVertices++;
                    }
                    renderer.SetBlendShapeWeight(index, original);
                    record.restoredWeight = renderer.GetBlendShapeWeight(index);
                    if (record.maximumDisplacementMm < 1f || record.movedVertices == 0)
                        throw new InvalidOperationException("Fit shape key has insufficient baked displacement: " + name);
                    Result.fitShapeKeys.Add(record);
                }
                finally
                {
                    renderer.SetBlendShapeWeight(index, original);
                    UnityEngine.Object.Destroy(baseline);
                    UnityEngine.Object.Destroy(changed);
                }
            }
        }

        // Inspect the actual baked avatar's helper motion. A static helper can
        // make a fitted half-arm skin stretch even when its weights are smooth.
        private static void MeasureHalfArmMotion(string pose)
        {
            var animator = avatar.GetComponent<Animator>();
            foreach (var side in new[] { "L", "R" })
            {
                var source = animator.GetBoneTransform(side == "L"
                    ? HumanBodyBones.LeftUpperArm : HumanBodyBones.RightUpperArm);
                var helper = Outfit().SelectMany(renderer => renderer.bones)
                    .FirstOrDefault(bone => bone != null && bone.name.StartsWith("Haori_HalfArm_" + side, StringComparison.Ordinal));
                var record = new HalfArmMotionRecord { pose = pose, side = side, status = "MISSING_BONE" };
                if (source != null && helper != null)
                {
                    if (pose == "neutral")
                    {
                        neutralArmRotations[side + "_source"] = source.localRotation;
                        neutralArmRotations[side + "_helper"] = helper.localRotation;
                    }
                    if (neutralArmRotations.TryGetValue(side + "_source", out var sourceRest) &&
                        neutralArmRotations.TryGetValue(side + "_helper", out var helperRest))
                    {
                        record.status = "MEASURED";
                        record.sourceAngleDegrees = Quaternion.Angle(sourceRest, source.localRotation);
                        record.helperAngleDegrees = Quaternion.Angle(helperRest, helper.localRotation);
                        record.expectedHalfAngleErrorDegrees =
                            Mathf.Abs(record.helperAngleDegrees - 0.5f * record.sourceAngleDegrees);
                    }
                }
                Result.halfArmMotion.Add(record);
            }
        }

        // Nearest oriented body triangles provide a local clearance diagnostic.
        // Open boundaries and nearby body parts can make the sign ambiguous.
        private sealed class SurfaceTree
        {
            private struct Triangle
            {
                public Vector3 a, b, c, normal, centre;
                public Bounds bounds;
            }

            private sealed class Node
            {
                public Bounds bounds;
                public Node left, right;
                public int start, count;
            }

            private readonly Triangle[] triangles;
            private readonly Node root;

            public SurfaceTree(Vector3[] vertices, Vector3[] normals, int[] indices)
            {
                var items = new List<Triangle>();
                for (var i = 0; i < indices.Length; i += 3)
                {
                    var a = vertices[indices[i]];
                    var b = vertices[indices[i + 1]];
                    var c = vertices[indices[i + 2]];
                    if (Vector3.Cross(b - a, c - a).sqrMagnitude < 1e-18f) continue;
                    var bounds = new Bounds(a, Vector3.zero);
                    bounds.Encapsulate(b);
                    bounds.Encapsulate(c);
                    items.Add(new Triangle {
                        a = a, b = b, c = c, bounds = bounds, centre = (a + b + c) / 3f,
                        normal = (normals[indices[i]] + normals[indices[i + 1]] + normals[indices[i + 2]]).normalized
                    });
                }
                triangles = items.ToArray();
                if (triangles.Length == 0) throw new InvalidOperationException("Empty body surface");
                root = Build(0, triangles.Length);
            }

            private Node Build(int start, int count)
            {
                var bounds = triangles[start].bounds;
                for (var i = start + 1; i < start + count; i++) bounds.Encapsulate(triangles[i].bounds);
                var node = new Node { bounds = bounds, start = start, count = count };
                if (count <= 8) return node;
                var size = bounds.size;
                var axis = size.x >= size.y && size.x >= size.z ? 0 : size.y >= size.z ? 1 : 2;
                Array.Sort(triangles, start, count, Comparer<Triangle>.Create(
                    (a, b) => a.centre[axis].CompareTo(b.centre[axis])));
                var half = count / 2;
                node.left = Build(start, half);
                node.right = Build(start + half, count - half);
                return node;
            }

            private static Vector3 SegmentPoint(Vector3 p, Vector3 a, Vector3 b)
            {
                var ab = b - a;
                var t = Mathf.Clamp01(Vector3.Dot(p - a, ab) / Mathf.Max(ab.sqrMagnitude, 1e-20f));
                return a + t * ab;
            }

            private static Vector3 Closest(Vector3 p, Triangle t)
            {
                var ab = t.b - t.a;
                var ac = t.c - t.a;
                var ap = p - t.a;
                var aa = Vector3.Dot(ab, ab);
                var bb = Vector3.Dot(ab, ac);
                var cc = Vector3.Dot(ac, ac);
                var d = aa * cc - bb * bb;
                if (d > 1e-18f)
                {
                    var u = (cc * Vector3.Dot(ap, ab) - bb * Vector3.Dot(ap, ac)) / d;
                    var v = (aa * Vector3.Dot(ap, ac) - bb * Vector3.Dot(ap, ab)) / d;
                    if (u >= 0 && v >= 0 && u + v <= 1) return t.a + u * ab + v * ac;
                }
                var x = SegmentPoint(p, t.a, t.b);
                var y = SegmentPoint(p, t.b, t.c);
                var z = SegmentPoint(p, t.c, t.a);
                if ((p - y).sqrMagnitude < (p - x).sqrMagnitude) x = y;
                return (p - z).sqrMagnitude < (p - x).sqrMagnitude ? z : x;
            }

            private void Search(Node node, Vector3 p, ref float best, ref float sign, ref Vector3 normal)
            {
                if (node.bounds.SqrDistance(p) >= best) return;
                if (node.left == null)
                {
                    for (var i = node.start; i < node.start + node.count; i++)
                    {
                        var delta = p - Closest(p, triangles[i]);
                        var dist = delta.sqrMagnitude;
                        if (dist >= best) continue;
                        best = dist;
                        normal = triangles[i].normal;
                        sign = Vector3.Dot(delta, triangles[i].normal) < 0 ? -1f : 1f;
                    }
                    return;
                }
                var first = node.left;
                var second = node.right;
                if (second.bounds.SqrDistance(p) < first.bounds.SqrDistance(p))
                {
                    first = node.right;
                    second = node.left;
                }
                Search(first, p, ref best, ref sign, ref normal);
                Search(second, p, ref best, ref sign, ref normal);
            }

            public float SignedDistance(Vector3 p)
            {
                var best = float.PositiveInfinity;
                var sign = 1f;
                var normal = Vector3.zero;
                Search(root, p, ref best, ref sign, ref normal);
                return sign * Mathf.Sqrt(best);
            }

            public bool ClearancePlaneAt(Vector3 p, float radius, out Vector3 normal, out float distance)
            {
                var best = float.PositiveInfinity;
                var sign = 1f;
                normal = Vector3.zero;
                Search(root, p, ref best, ref sign, ref normal);
                distance = sign * Mathf.Sqrt(best);
                return best < radius * radius && normal.sqrMagnitude > 0.5f;
            }

            private static bool SegmentTriangle(Vector3 p, Vector3 q, Vector3 a, Vector3 b, Vector3 c)
            {
                var direction = q - p;
                var e1 = b - a;
                var e2 = c - a;
                var h = Vector3.Cross(direction, e2);
                var determinant = Vector3.Dot(e1, h);
                if (Mathf.Abs(determinant) < 1e-12f) return false;
                var inverse = 1f / determinant;
                var s = p - a;
                var u = inverse * Vector3.Dot(s, h);
                if (u < 0 || u > 1) return false;
                var r = Vector3.Cross(s, e1);
                var v = inverse * Vector3.Dot(direction, r);
                if (v < 0 || u + v > 1) return false;
                var t = inverse * Vector3.Dot(e2, r);
                return t >= 0 && t <= 1;
            }

            private bool Intersects(Node node, Bounds bounds, Vector3 a, Vector3 b, Vector3 c)
            {
                if (!node.bounds.Intersects(bounds)) return false;
                if (node.left != null)
                    return Intersects(node.left, bounds, a, b, c) || Intersects(node.right, bounds, a, b, c);
                for (var i = node.start; i < node.start + node.count; i++)
                {
                    var t = triangles[i];
                    if (!t.bounds.Intersects(bounds)) continue;
                    if (SegmentTriangle(a, b, t.a, t.b, t.c) || SegmentTriangle(b, c, t.a, t.b, t.c) ||
                        SegmentTriangle(c, a, t.a, t.b, t.c) || SegmentTriangle(t.a, t.b, a, b, c) ||
                        SegmentTriangle(t.b, t.c, a, b, c) || SegmentTriangle(t.c, t.a, a, b, c)) return true;
                }
                return false;
            }

            public bool IntersectsTriangle(Vector3 a, Vector3 b, Vector3 c)
            {
                var bounds = new Bounds(a, Vector3.zero);
                bounds.Encapsulate(b);
                bounds.Encapsulate(c);
                return Intersects(root, bounds, a, b, c);
            }
        }

        private static void SolveClearancePlanes()
        {
            if (clearancePlanes == null) return;
            for (var i = 0; i < clearancePlanes.Length; i++)
            {
                var planes = clearancePlanes[i];
                if (planes == null || !planes.Any(p => p.minimum > 0)) continue;
                var displacement = Vector3.zero;
                // Minimize squared clearance violations with a displacement
                // penalty. Conflicting poses contribute together.
                for (var iteration = 0; iteration < 80; iteration++)
                {
                    var step = -0.02f * displacement;
                    foreach (var plane in planes)
                    {
                        var violation = plane.minimum - Vector3.Dot(plane.gradient, displacement);
                        if (violation > 0) step += plane.gradient * (violation / planes.Count);
                    }
                    displacement = Vector3.ClampMagnitude(displacement + 0.8f * step, 0.012f);
                }
                corrections.vertices[i].delta = displacement;
                corrections.vertices[i].requestedWorldMm = displacement.magnitude * 1000f;
                if (forearmClearancePlanes && !forearmAffected[i])
                {
                    corrections.vertices[i].delta = Vector3.zero;
                    corrections.vertices[i].requestedWorldMm = 0f;
                }
            }
        }

        private static void MeasureBodySurface(SkinnedMeshRenderer garment, string pose)
        {
            if (pose == "neutral")
            {
                // Exercise both signs and the tree traversal on a known surface.
                var points = new List<Vector3>();
                var normals = new List<Vector3>();
                var indices = new List<int>();
                for (var i = 0; i < 12; i++)
                {
                    var x = i * 2f;
                    var start = points.Count;
                    points.AddRange(new[] { new Vector3(x, 0, 0), new Vector3(x + 1, 0, 0), new Vector3(x, 1, 0) });
                    normals.AddRange(new[] { Vector3.forward, Vector3.forward, Vector3.forward });
                    indices.AddRange(new[] { start, start + 1, start + 2 });
                }
                var test = new SurfaceTree(points.ToArray(), normals.ToArray(), indices.ToArray());
                if (Mathf.Abs(test.SignedDistance(new Vector3(8.2f, 0.2f, 0.01f)) - 0.01f) > 1e-5f ||
                    Mathf.Abs(test.SignedDistance(new Vector3(8.2f, 0.2f, -0.01f)) + 0.01f) > 1e-5f ||
                    !test.IntersectsTriangle(new Vector3(8.2f, 0.2f, -0.01f),
                        new Vector3(8.2f, 0.2f, 0.01f), new Vector3(8.4f, 0.2f, 0.01f)) ||
                    test.IntersectsTriangle(new Vector3(8.2f, 0.2f, 0.01f),
                        new Vector3(8.3f, 0.2f, 0.01f), new Vector3(8.2f, 0.3f, 0.01f)))
                    throw new InvalidOperationException("Surface distance self-check failed");
            }
            var body = avatar.GetComponentsInChildren<SkinnedMeshRenderer>(true)
                .Single(r => r.name == inspectionBody);
            var bodyMesh = new Mesh();
            var clothMesh = new Mesh();
            try
            {
                // Use the scaled bake with the renderer's full world transform.
                // Imported outfit renderers can have a different FBX scale from the body.
                body.BakeMesh(bodyMesh, true);
                garment.BakeMesh(clothMesh, true);
                var bodyMatrix = body.transform.localToWorldMatrix;
                var normalMatrix = bodyMatrix.inverse.transpose;
                var bodyVertices = bodyMesh.vertices.Select(bodyMatrix.MultiplyPoint3x4).ToArray();
                var bodyNormals = bodyMesh.normals.Select(n => normalMatrix.MultiplyVector(n).normalized).ToArray();
                if (bodyNormals.Length != bodyVertices.Length)
                    throw new InvalidOperationException("Body surface normals are required");
                var tree = new SurfaceTree(bodyVertices, bodyNormals, bodyMesh.triangles);
                var bodyWeights = body.sharedMesh.boneWeights;
                var bodyBones = body.bones;
                if (bodyWeights.Length != bodyVertices.Length || bodyBones.Length == 0)
                    throw new InvalidOperationException("Body skin weights are required for forearm contact measurement");
                var armNames = new[] { "lowerarm", "forearm", "hand", "thumb", "index", "middle", "ring", "little" };
                var armBones = bodyBones.Select(b => b != null && armNames.Any(n =>
                    b.name.IndexOf(n, StringComparison.OrdinalIgnoreCase) >= 0)).ToArray();
                float ArmWeight(BoneWeight w) =>
                    (armBones[w.boneIndex0] ? w.weight0 : 0f) + (armBones[w.boneIndex1] ? w.weight1 : 0f) +
                    (armBones[w.boneIndex2] ? w.weight2 : 0f) + (armBones[w.boneIndex3] ? w.weight3 : 0f);
                var bodyTriangles = bodyMesh.triangles;
                var armTriangles = new List<int>();
                for (var t = 0; t < bodyTriangles.Length; t += 3)
                {
                    var a = bodyTriangles[t]; var b = bodyTriangles[t + 1]; var c = bodyTriangles[t + 2];
                    if (ArmWeight(bodyWeights[a]) + ArmWeight(bodyWeights[b]) + ArmWeight(bodyWeights[c]) < 1.5f) continue;
                    armTriangles.Add(a); armTriangles.Add(b); armTriangles.Add(c);
                }
                if (armTriangles.Count == 0)
                    throw new InvalidOperationException("No forearm or hand body triangles identified");
                var armTree = new SurfaceTree(bodyVertices, bodyNormals, armTriangles.ToArray());
                var clothMatrix = garment.transform.localToWorldMatrix;
                var vertices = clothMesh.vertices;
                var bodyBounds = new Bounds(bodyVertices[0], Vector3.zero);
                foreach (var v in bodyVertices) bodyBounds.Encapsulate(v);
                var clothBounds = new Bounds(clothMatrix.MultiplyPoint3x4(vertices[0]), Vector3.zero);
                foreach (var v in vertices) clothBounds.Encapsulate(clothMatrix.MultiplyPoint3x4(v));
                var sizeRatio = clothBounds.size.magnitude / bodyBounds.size.magnitude;
                if (sizeRatio < 0.1f || sizeRatio > 10f)
                    throw new InvalidOperationException("Body and garment bake scales disagree: " + sizeRatio);
                var record = new SurfaceDistanceRecord {
                    pose = pose, garmentVertices = vertices.Length, minimumSignedMm = float.PositiveInfinity,
                    minimumVertexIndex = -1, nearestAbsoluteMm = float.PositiveInfinity,
                    bodyWorldCentre = bodyBounds.center, bodyWorldSize = bodyBounds.size,
                    garmentWorldCentre = clothBounds.center, garmentWorldSize = clothBounds.size
                };
                var uv = garment.sharedMesh.uv;
                if (uv.Length != vertices.Length)
                    throw new InvalidOperationException("Garment UVs are required for surface regions");
                // Check whether the exported bind poses reproduce Unity's actual
                // bake before using bone transforms to map corrections to rest space.
                var source = garment.sharedMesh;
                var restVertices = source.vertices;
                var weights = source.boneWeights;
                var bindPoses = source.bindposes;
                var bones = garment.bones;
                if (restVertices.Length != vertices.Length || weights.Length != vertices.Length ||
                    bindPoses.Length != bones.Length)
                    throw new InvalidOperationException("Garment skin reconstruction inputs disagree");
                var skinMatrices = bones.Select((bone, i) => bone.localToWorldMatrix * bindPoses[i]).ToArray();
                if (pose == "neutral")
                {
                    corrections = new SurfaceCorrections();
                    clearancePlanes = new List<ClearancePlane>[vertices.Length];
                    forearmAffected = new bool[vertices.Length];
                    for (var i = 0; i < vertices.Length; i++)
                        corrections.vertices.Add(new SurfaceCorrection { rest = restVertices[i], uv = uv[i] });
                }
                if (corrections == null || corrections.vertices.Count != vertices.Length)
                    throw new InvalidOperationException("Neutral correction correspondence is required");
                var residuals = new float[vertices.Length];
                for (var i = 0; i < vertices.Length; i++)
                {
                    if ((corrections.vertices[i].rest - restVertices[i]).sqrMagnitude > 1e-10f ||
                        (corrections.vertices[i].uv - uv[i]).sqrMagnitude > 1e-10f)
                        throw new InvalidOperationException("Garment rest correspondence changed between poses");
                    var w = weights[i];
                    var p = restVertices[i];
                    var reconstructed = skinMatrices[w.boneIndex0].MultiplyPoint3x4(p) * w.weight0
                        + skinMatrices[w.boneIndex1].MultiplyPoint3x4(p) * w.weight1
                        + skinMatrices[w.boneIndex2].MultiplyPoint3x4(p) * w.weight2
                        + skinMatrices[w.boneIndex3].MultiplyPoint3x4(p) * w.weight3;
                    residuals[i] = Vector3.Distance(reconstructed, clothMatrix.MultiplyPoint3x4(vertices[i])) * 1000f;
                    if (uv[i].y < 0.5f) continue;
                    if (!tree.ClearancePlaneAt(clothMatrix.MultiplyPoint3x4(vertices[i]), 0.03f,
                        out var normal, out var distance)) continue;
                    var linear = Matrix4x4.identity;
                    for (var axis = 0; axis < 3; axis++)
                    {
                        var basis = axis == 0 ? Vector3.right : axis == 1 ? Vector3.up : Vector3.forward;
                        var column = skinMatrices[w.boneIndex0].MultiplyVector(basis) * w.weight0
                            + skinMatrices[w.boneIndex1].MultiplyVector(basis) * w.weight1
                            + skinMatrices[w.boneIndex2].MultiplyVector(basis) * w.weight2
                            + skinMatrices[w.boneIndex3].MultiplyVector(basis) * w.weight3;
                        linear.SetColumn(axis, new Vector4(column.x, column.y, column.z, 0));
                    }
                    var gradient = new Vector3(Vector3.Dot(normal, linear.GetColumn(0)),
                        Vector3.Dot(normal, linear.GetColumn(1)), Vector3.Dot(normal, linear.GetColumn(2)));
                    if (gradient.sqrMagnitude < 1e-8f) continue;
                    if (clearancePlanes[i] == null) clearancePlanes[i] = new List<ClearancePlane>();
                    clearancePlanes[i].Add(new ClearancePlane { gradient = gradient, minimum = 0.0048f - distance });
                    // The nearest full-body surface can be the torso even when a
                    // forearm is also crossing the panel. Retain both constraints.
                    if (forearmClearancePlanes && armTree.ClearancePlaneAt(
                        clothMatrix.MultiplyPoint3x4(vertices[i]), 0.012f, out var armNormal, out var armDistance))
                    {
                        if (armDistance < 0.0048f) forearmAffected[i] = true;
                        var armGradient = new Vector3(Vector3.Dot(armNormal, linear.GetColumn(0)),
                            Vector3.Dot(armNormal, linear.GetColumn(1)), Vector3.Dot(armNormal, linear.GetColumn(2)));
                        if (armGradient.sqrMagnitude >= 1e-8f)
                            clearancePlanes[i].Add(new ClearancePlane {
                                gradient = armGradient, minimum = 0.0048f - armDistance
                            });
                    }
                }
                Array.Sort(residuals);
                record.skinReconstructionP95Mm = residuals[Mathf.CeilToInt(residuals.Length * 0.95f) - 1];
                record.skinReconstructionMaximumMm = residuals[residuals.Length - 1];
                foreach (var region in new[] { "outer-panel", "collar", "lining", "cord", "other" })
                    record.regions.Add(new SurfaceRegionRecord { region = region, minimumSignedMm = float.PositiveInfinity });
                for (var i = 0; i < vertices.Length; i++)
                {
                    var world = clothMatrix.MultiplyPoint3x4(vertices[i]);
                    var mm = tree.SignedDistance(world) * 1000f;
                    record.nearestAbsoluteMm = Mathf.Min(record.nearestAbsoluteMm, Mathf.Abs(mm));
                    // Match the actual atlas regions assigned by the haori builder.
                    var regionIndex = uv[i].y >= 0.5f ? 0 : uv[i].x < 0.25f ? 1
                        : uv[i].x < 0.5f ? 2 : uv[i].x < 0.75f ? 3 : 4;
                    var region = record.regions[regionIndex];
                    region.vertices++;
                    if (Mathf.Abs(mm) >= 30f) continue;
                    record.within30Mm++;
                    region.within30Mm++;
                    if (mm < -1f) record.behindSurface1Mm++;
                    if (mm < -3f) record.behindSurface3Mm++;
                    if (mm < -1f) region.behindSurface1Mm++;
                    if (mm < -3f) region.behindSurface3Mm++;
                    if (mm < region.minimumSignedMm)
                    {
                        region.minimumSignedMm = mm;
                        region.minimumVertexIndex = i;
                        region.minimumUv = uv[i];
                        region.minimumWorldPosition = world;
                    }
                    if (mm < record.minimumSignedMm)
                    {
                        record.minimumSignedMm = mm;
                        record.minimumVertexIndex = i;
                        record.minimumWorldPosition = world;
                    }
                }
                if (record.minimumVertexIndex < 0) record.minimumSignedMm = 0f;
                foreach (var region in record.regions)
                    if (region.minimumVertexIndex < 0) region.minimumSignedMm = 0f;
                // Count actual triangle crossings separately from the signed
                // nearest-surface heuristic, which is ambiguous at open edges.
                var triangles = garment.sharedMesh.triangles;
                var bins = new Dictionary<(int x, int y), int>();
                for (var i = 0; i < triangles.Length; i += 3)
                {
                    var a = triangles[i];
                    var b = triangles[i + 1];
                    var c = triangles[i + 2];
                    if (!tree.IntersectsTriangle(clothMatrix.MultiplyPoint3x4(vertices[a]),
                        clothMatrix.MultiplyPoint3x4(vertices[b]), clothMatrix.MultiplyPoint3x4(vertices[c]))) continue;
                    record.intersectingGarmentTriangles++;
                    var centreUv = (uv[a] + uv[b] + uv[c]) / 3f;
                    if (centreUv.y >= 0.5f)
                    {
                        record.intersectingOuterTriangles++;
                        if (armTree.IntersectsTriangle(clothMatrix.MultiplyPoint3x4(vertices[a]),
                            clothMatrix.MultiplyPoint3x4(vertices[b]), clothMatrix.MultiplyPoint3x4(vertices[c])))
                            record.intersectingOuterForearmHandTriangles++;
                        if (record.intersectionOuterUvs.Count < 16) record.intersectionOuterUvs.Add(centreUv);
                        var key = (Mathf.Clamp(Mathf.FloorToInt(centreUv.x * 16), 0, 15),
                            Mathf.Clamp(Mathf.FloorToInt(centreUv.y * 16), 0, 15));
                        bins.TryGetValue(key, out var count);
                        bins[key] = count + 1;
                    }
                    else if (centreUv.x < 0.25f) record.intersectingCollarTriangles++;
                    else if (centreUv.x < 0.5f) record.intersectingLiningTriangles++;
                }
                foreach (var bin in bins.OrderByDescending(x => x.Value).ThenBy(x => x.Key.x).ThenBy(x => x.Key.y))
                {
                    var min = new Vector2(bin.Key.x / 16f, bin.Key.y / 16f);
                    record.intersectionOuterUvBins.Add(new IntersectionUvBin {
                        minimum = min, maximum = min + Vector2.one / 16f, triangles = bin.Value
                    });
                }
                var requiredFit = ReadJob().requiredFitShapeKeys ?? Array.Empty<string>();
                foreach (var fitName in requiredFit.Where(name =>
                    (name == "Fit_Hem_Ease" && (pose == "step" || pose == "sit" || pose == "crouch")) ||
                    (name == "Fit_Forearm_Ease" && (pose == "neutral" || pose == "one-arm" ||
                        pose == "arm-cross" || pose == "step" || pose == "sit" || pose == "crouch"))))
                {
                    foreach (var weight in fitName == "Fit_Forearm_Ease" ? new[] { 25f, 50f, 75f, 100f } : new[] { 100f })
                    {
                        var key = Enumerable.Range(0, garment.sharedMesh.blendShapeCount).Single(i =>
                            garment.sharedMesh.GetBlendShapeName(i) == fitName ||
                            garment.sharedMesh.GetBlendShapeName(i).EndsWith("_" + fitName, StringComparison.Ordinal));
                        var original = garment.GetBlendShapeWeight(key);
                        var adjusted = new Mesh();
                        try
                        {
                            garment.SetBlendShapeWeight(key, weight);
                            garment.BakeMesh(adjusted, true);
                            var moved = adjusted.vertices;
                            var comparison = new FitPoseRecord {
                                pose = pose, key = fitName, weight = weight, baselineOuter = record.intersectingOuterTriangles,
                                baselineLining = record.intersectingLiningTriangles,
                                baselineForearmHand = record.intersectingOuterForearmHandTriangles
                            };
                            for (var i = 0; i < triangles.Length; i += 3)
                            {
                                var a = triangles[i]; var b = triangles[i + 1]; var c = triangles[i + 2];
                                var centre = (uv[a] + uv[b] + uv[c]) / 3f;
                                if (centre.y < 0.5f && (centre.x < 0.25f || centre.x >= 0.5f)) continue;
                                if (!tree.IntersectsTriangle(clothMatrix.MultiplyPoint3x4(moved[a]),
                                    clothMatrix.MultiplyPoint3x4(moved[b]), clothMatrix.MultiplyPoint3x4(moved[c]))) continue;
                                if (centre.y >= 0.5f)
                                {
                                    comparison.adjustedOuter++;
                                    if (armTree.IntersectsTriangle(clothMatrix.MultiplyPoint3x4(moved[a]),
                                        clothMatrix.MultiplyPoint3x4(moved[b]), clothMatrix.MultiplyPoint3x4(moved[c])))
                                        comparison.adjustedForearmHand++;
                                }
                                else comparison.adjustedLining++;
                            }
                            if (fitName == "Fit_Hem_Ease") Result.fitPoseComparisons.Add(comparison);
                            else Result.forearmFitComparisons.Add(comparison);
                        }
                        finally
                        {
                            garment.SetBlendShapeWeight(key, original);
                            UnityEngine.Object.Destroy(adjusted);
                        }
                    }
                }
                Result.surfaceDistances.Add(record);
            }
            finally
            {
                UnityEngine.Object.Destroy(bodyMesh);
                UnityEngine.Object.Destroy(clothMesh);
            }
        }

        // Diagnostic edge lengths in mesh-local space, using the live baked pose.
        // This does not establish visual acceptance or a release gate.
        private static void MeasureStretch(SkinnedMeshRenderer renderer, string pose)
        {
            var baked = new Mesh();
            renderer.BakeMesh(baked);
            var posed = baked.vertices;
            // Imported FBX coordinates can use different units from BakeMesh.
            // Compare two baked poses in the same coordinate system.
            if (pose == "neutral") neutralHaoriVertices = posed;
            var rest = neutralHaoriVertices ?? throw new InvalidOperationException("Neutral bake is required");
            var triangles = renderer.sharedMesh.triangles;
            var ratios = new List<float>();
            var record = new StretchRecord {
                pose = pose,
                renderer = renderer.name,
                meshAssetPath = AssetDatabase.GetAssetPath(renderer.sharedMesh)
            };
            var worstA = -1;
            var worstB = -1;
            for (var i = 0; i < triangles.Length; i += 3)
            {
                for (var j = 0; j < 3; j++)
                {
                    var a = triangles[i + j];
                    var b = triangles[i + (j + 1) % 3];
                    var length = Vector3.Distance(rest[a], rest[b]);
                    if (length < 0.0001f) continue;
                    var posedLength = Vector3.Distance(posed[a], posed[b]);
                    var ratio = posedLength / length;
                    ratios.Add(ratio);
                    if (ratio > 2f) record.edgesAboveDouble++;
                    if (ratio > record.maximum)
                    {
                        record.maximum = ratio;
                        record.worstRestLocal = (rest[a] + rest[b]) * 0.5f;
                        record.worstRestLengthMm = length * 1000f;
                        record.worstPosedLengthMm = posedLength * 1000f;
                        worstA = a;
                        worstB = b;
                    }
                }
            }
            ratios.Sort();
            record.edgeSamples = ratios.Count;
            if (ratios.Count > 0) record.percentile95 = ratios[Mathf.CeilToInt(ratios.Count * 0.95f) - 1];
            if (worstA >= 0)
            {
                var weights = renderer.sharedMesh.boneWeights;
                var bones = renderer.bones;
                record.worstVertexAWeights = DescribeWeights(weights[worstA], bones);
                record.worstVertexBWeights = DescribeWeights(weights[worstB], bones);
                record.worstVertexAIndex = worstA;
                record.worstVertexBIndex = worstB;
                var uv = renderer.sharedMesh.uv;
                if (uv.Length == rest.Length)
                {
                    record.worstVertexAUv = uv[worstA];
                    record.worstVertexBUv = uv[worstB];
                }
                if (pose == "arms-up" || pose == "one-arm" || pose == "arm-cross")
                    ProbeEdgeWeights(renderer, posed, weights, worstA, worstB, record);
            }
            Result.garmentStretch.Add(record);
            UnityEngine.Object.Destroy(baked);
        }

        private static void ProbeEdgeWeights(SkinnedMeshRenderer renderer, Vector3[] posed,
            BoneWeight[] weights, int a, int b, StretchRecord record)
        {
            var original = renderer.sharedMesh;
            var probe = UnityEngine.Object.Instantiate(original);
            var baked = new Mesh();
            try
            {
                renderer.sharedMesh = probe;
                renderer.BakeMesh(baked);
                var baseline = baked.vertices;
                record.worstProbeBakeResidualMm = Vector3.Distance(baseline[b], posed[b]) * 1000f;
                weights[b] = weights[a];
                probe.boneWeights = weights;
                renderer.BakeMesh(baked);
                var changed = baked.vertices;
                record.worstWeightDrivenDisplacementMm = Vector3.Distance(changed[b], posed[b]) * 1000f;
                record.worstSameWeightsPosedLengthMm = Vector3.Distance(changed[a], changed[b]) * 1000f;
                record.weightProbeMeasured = true;
            }
            finally
            {
                renderer.sharedMesh = original;
                UnityEngine.Object.Destroy(probe);
                UnityEngine.Object.Destroy(baked);
            }
        }

        private static string DescribeWeights(BoneWeight weight, Transform[] bones)
        {
            var indices = new[] { weight.boneIndex0, weight.boneIndex1, weight.boneIndex2, weight.boneIndex3 };
            var values = new[] { weight.weight0, weight.weight1, weight.weight2, weight.weight3 };
            return string.Join(", ", indices.Select((index, i) => (index, value: values[i]))
                .Where(item => item.value > 0f)
                .Select(item => $"{bones[item.index].name}={item.value:F4}"));
        }

        private static void Photograph(string pose)
        {
            const int width = 1024;
            const int height = 1366;
            var camera = new GameObject("Camera").AddComponent<Camera>();
            camera.fieldOfView = 24f;
            camera.nearClipPlane = 0.05f;
            camera.clearFlags = CameraClearFlags.SolidColor;
            camera.backgroundColor = new Color(0.44f, 0.46f, 0.50f);
            var target = new RenderTexture(width, height, 24, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB)
            {
                antiAliasing = 8,
            };
            camera.targetTexture = target;
            var hips = avatar.GetComponent<Animator>().GetBoneTransform(HumanBodyBones.Hips);
            var centre = hips.position + Vector3.up * 0.04f;
            foreach (var (view, yaw) in Views)
            {
                var direction = Quaternion.Euler(0f, -yaw, 0f) * avatar.transform.forward;
                camera.transform.position = centre + direction * 3.9f + Vector3.up * 0.1f;
                camera.transform.LookAt(centre);
                camera.Render();
                RenderTexture.active = target;
                var image = new Texture2D(width, height, TextureFormat.RGB24, false);
                image.ReadPixels(new Rect(0, 0, width, height), 0, 0);
                image.Apply();
                var name = $"{pose}_{view}.png";
                var png = image.EncodeToPNG();
                File.WriteAllBytes(Path.Combine(output, name), png);
                if (view == "three-quarter" && pose != "arms-back-bent")
                    File.WriteAllBytes($"{delivery}/{pose}.png", png);
                Result.images.Add(name);
                UnityEngine.Object.Destroy(image);
                if (!string.IsNullOrEmpty(inspectionBody) &&
                    (pose == "arms-up" || pose == "arms-back" || pose == "arms-back-bent" ||
                     pose == "crouch" || pose == "sit" || pose == "prone") &&
                    (view == "front" || view == "left" || view == "back" || view == "three-quarter"))
                    PhotographBodyMask(camera, target, pose, view);
            }
            RenderTexture.active = null;
            camera.targetTexture = null;
            target.Release();
            UnityEngine.Object.Destroy(camera.gameObject);
        }

        // Local inspection only. Red is the posed body and black is the garment.
        private static void PhotographBodyMask(Camera camera, RenderTexture target, string pose, string view)
        {
            var renderers = avatar.GetComponentsInChildren<SkinnedMeshRenderer>(true);
            if (renderers.Count(r => r.name == inspectionBody) != 1)
                throw new InvalidOperationException("Pose inspection body renderer must resolve exactly once: " + inspectionBody);
            var shader = Shader.Find("Unlit/Color");
            if (shader == null)
                throw new InvalidOperationException("Unlit/Color is required for pose inspection");
            var bodyMaterial = new Material(shader) { color = Color.red };
            var otherMaterial = new Material(shader) { color = Color.black };
            var silhouetteMaterial = new Material(shader) { color = Color.white };
            var originals = renderers.Select(r => r.sharedMaterials).ToArray();
            var enabled = renderers.Select(r => r.enabled).ToArray();
            var background = camera.backgroundColor;
            var image = new Texture2D(target.width, target.height, TextureFormat.RGB24, false);
            try
            {
                for (var i = 0; i < renderers.Length; i++)
                    renderers[i].sharedMaterials = Enumerable.Repeat(
                        renderers[i].name == inspectionBody ? bodyMaterial : otherMaterial, originals[i].Length).ToArray();
                camera.Render();
                RenderTexture.active = target;
                image.ReadPixels(new Rect(0, 0, target.width, target.height), 0, 0);
                image.Apply();
                var name = $"{pose}_{view}_body-mask.png";
                var path = Path.Combine(output, name);
                File.WriteAllBytes(path, image.EncodeToPNG());
                Result.inspectionImages.Add(name);
                Result.inspectionImageHashes.Add(new InspectionRecord { path = name, sha256 = FileHash(path) });

                // Screen-space overlap is a review aid, not a penetration test.
                var bodyPixels = image.GetPixels32();
                if (renderers.Count(r => r.name == "Haori") != 1)
                    throw new InvalidOperationException("Overlap inspection requires one Haori renderer");
                for (var i = 0; i < renderers.Length; i++)
                {
                    renderers[i].enabled = renderers[i].name == "Haori";
                    renderers[i].sharedMaterials = Enumerable.Repeat(silhouetteMaterial, originals[i].Length).ToArray();
                }
                camera.backgroundColor = Color.black;
                camera.Render();
                RenderTexture.active = target;
                image.ReadPixels(new Rect(0, 0, target.width, target.height), 0, 0);
                image.Apply();
                var silhouette = image.GetPixels32();
                var overlap = new OverlapRecord { pose = pose, view = view, image = $"{pose}_{view}_overlap-mask.png" };
                for (var i = 0; i < silhouette.Length; i++)
                {
                    var covered = silhouette[i].r > 220;
                    var bodyVisible = bodyPixels[i].r > 220 && bodyPixels[i].g < 40 && bodyPixels[i].b < 40;
                    if (covered) overlap.garmentPixels++;
                    if (covered && bodyVisible) overlap.bodyOverGarmentPixels++;
                    silhouette[i] = covered && bodyVisible ? new Color32(255, 0, 0, 255)
                        : covered ? new Color32(110, 110, 110, 255) : new Color32(0, 0, 0, 255);
                }
                image.SetPixels32(silhouette);
                image.Apply();
                var overlapPath = Path.Combine(output, overlap.image);
                File.WriteAllBytes(overlapPath, image.EncodeToPNG());
                Result.projectedOverlap.Add(overlap);
                Result.inspectionImages.Add(overlap.image);
                Result.inspectionImageHashes.Add(new InspectionRecord { path = overlap.image, sha256 = FileHash(overlapPath) });
            }
            finally
            {
                for (var i = 0; i < renderers.Length; i++)
                {
                    renderers[i].sharedMaterials = originals[i];
                    renderers[i].enabled = enabled[i];
                }
                camera.backgroundColor = background;
                UnityEngine.Object.Destroy(image);
                UnityEngine.Object.Destroy(bodyMaterial);
                UnityEngine.Object.Destroy(otherMaterial);
                UnityEngine.Object.Destroy(silhouetteMaterial);
            }
        }
    }
}
#endif
