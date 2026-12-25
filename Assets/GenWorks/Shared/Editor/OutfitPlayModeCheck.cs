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
            public List<StretchRecord> garmentStretch = new List<StretchRecord>();
            public List<HalfArmMotionRecord> halfArmMotion = new List<HalfArmMotionRecord>();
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
                    MeasureStretch(renderer, pose);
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
