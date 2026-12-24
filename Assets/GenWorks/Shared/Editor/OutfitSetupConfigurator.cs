#if UNITY_EDITOR
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEngine;
using VRC.Dynamics;
using VRC.SDK3.Dynamics.Constraint.Components;
using VRC.SDK3.Dynamics.PhysBone.Components;

namespace Image2Outfit.Editor
{
    /// <summary>
    /// Applies the materials and runtime motion declared in config/products/&lt;id&gt;/unity-setup.json to an outfit prefab.
    /// Products without that file are left untouched.
    /// </summary>
    internal static class OutfitSetupConfigurator
    {
        [Serializable]
        private sealed class Spec
        {
            public float boundsExtent;
            public MaterialSpec[] materials;
            public HalfRotation[] halfRotations;
            public ColliderSpec[] colliders;
            public PhysBoneSpec[] physBones;
        }

        [Serializable]
        private sealed class MaterialSpec
        {
            public string name;
            public string shader;
            public string texture;
            public string shadowColor;
            public float shadowBorder;
            public float shadowBlur;
        }

        [Serializable]
        private sealed class HalfRotation
        {
            public string bone;
            public string source;
            public float weight;
        }

        [Serializable]
        private sealed class ColliderSpec
        {
            public string bone;
            public float radius;
            public float length;
        }

        [Serializable]
        private sealed class PhysBoneSpec
        {
            public string root;
            public float pull;
            public float spring;
            public float stiffness;
            public float gravity;
            public float gravityFalloff;
            public float immobile;
            public float maxAngle;
            public float radius;
            public bool useColliders;
            public bool handCollision;
        }

        private static Spec Load(string productId)
        {
            var path = $"config/products/{productId}/unity-setup.json";
            return File.Exists(path) ? JsonUtility.FromJson<Spec>(File.ReadAllText(path)) : null;
        }

        /// <summary>
        /// Creates the declared materials and maps the FBX material slots onto them. The import options are the ones the
        /// VRChat SDK panel demands; with other values "Build &amp; Publish" stops until the user presses Auto Fix.
        /// </summary>
        internal static void ConfigureMaterials(
            ModelImporter importer,
            string productRoot,
            string productId,
            List<string> errors)
        {
            var spec = Load(productId);
            if (spec?.materials == null || spec.materials.Length == 0)
                return;

            var folder = productRoot + "/Materials";
            if (!AssetDatabase.IsValidFolder(folder))
                AssetDatabase.CreateFolder(productRoot, "Materials");
            foreach (var item in spec.materials)
            {
                var shader = Shader.Find(item.shader);
                var texturePath = productRoot + "/" + item.texture;
                AssetDatabase.ImportAsset(texturePath, ImportAssetOptions.ForceSynchronousImport);
                if (AssetImporter.GetAtPath(texturePath) is TextureImporter { streamingMipmaps: false } textureImporter)
                {
                    textureImporter.streamingMipmaps = true;
                    textureImporter.SaveAndReimport();
                }
                var texture = AssetDatabase.LoadAssetAtPath<Texture2D>(texturePath);
                if (shader == null || texture == null)
                {
                    errors.Add($"material {item.name}: shader or texture not found");
                    continue;
                }

                var path = $"{folder}/{item.name}.mat";
                var material = AssetDatabase.LoadAssetAtPath<Material>(path);
                if (material == null)
                {
                    material = new Material(shader);
                    AssetDatabase.CreateAsset(material, path);
                }
                material.shader = shader;
                material.SetTexture("_MainTex", texture);
                material.SetFloat("_Cull", 0f);
                if (ColorUtility.TryParseHtmlString(item.shadowColor, out var shadow))
                {
                    material.SetFloat("_UseShadow", 1f);
                    material.SetColor("_ShadowColor", shadow);
                    material.SetFloat("_ShadowBorder", item.shadowBorder);
                    material.SetFloat("_ShadowBlur", item.shadowBlur);
                    material.SetColor("_Shadow2ndColor", new Color(shadow.r, shadow.g, shadow.b, 0f));
                }
                EditorUtility.SetDirty(material);
                importer.AddRemap(new AssetImporter.SourceAssetIdentifier(typeof(Material), item.name), material);
            }
            AssetDatabase.SaveAssets();
            importer.isReadable = true;
            importer.importBlendShapeNormals = ModelImporterNormals.Import;
            importer.SaveAndReimport();
        }

        /// <summary>
        /// Gives every renderer the same generous culling volume around the root bone. The imported bounds
        /// fit the rest pose only, so raised arms or swinging hems would make the outfit vanish.
        /// </summary>
        private static void ConfigureBounds(GameObject outfit, float extent)
        {
            if (extent <= 0f)
                return;
            foreach (var renderer in outfit.GetComponentsInChildren<SkinnedMeshRenderer>(true))
            {
                if (renderer.rootBone == null)
                    continue;
                var scale = renderer.rootBone.lossyScale;
                renderer.localBounds = new Bounds(
                    Vector3.zero,
                    new Vector3(2f * extent / scale.x, 2f * extent / scale.y, 2f * extent / scale.z));
            }
        }

        internal static void Configure(GameObject outfit, string productId, List<string> errors)
        {
            var spec = Load(productId);
            if (spec == null)
                return;

            ConfigureBounds(outfit, spec.boundsExtent);
            var bones = outfit.GetComponentsInChildren<Transform>(true)
                .GroupBy(bone => bone.name)
                .ToDictionary(group => group.Key, group => group.First());

            Transform Find(string name)
            {
                if (bones.TryGetValue(name, out var bone))
                    return bone;
                errors.Add($"unity-setup.json names a missing bone: {name}");
                return null;
            }

            foreach (var item in spec.halfRotations ?? Array.Empty<HalfRotation>())
            {
                var bone = Find(item.bone);
                var source = Find(item.source);
                if (bone == null || source == null)
                    continue;
                // Both bones share parent, position and rest rotation, so a partial global weight
                // turns the helper the same way as the source, only less far.
                var constraint = bone.gameObject.AddComponent<VRCRotationConstraint>();
                constraint.Sources.Add(new VRCConstraintSource(source, 1f, Vector3.zero, Vector3.zero));
                constraint.RotationAtRest = bone.localEulerAngles;
                constraint.RotationOffset = Vector3.zero;
                constraint.GlobalWeight = item.weight;
                constraint.Locked = true;
                constraint.IsActive = true;
            }

            var colliders = new List<VRCPhysBoneColliderBase>();
            foreach (var item in spec.colliders ?? Array.Empty<ColliderSpec>())
            {
                var bone = Find(item.bone);
                if (bone == null)
                    continue;
                var scale = bone.lossyScale.x;
                var holder = new GameObject($"{item.bone}_HaoriCollider").transform;
                holder.SetParent(bone, false);
                var collider = holder.gameObject.AddComponent<VRCPhysBoneCollider>();
                collider.shapeType = VRCPhysBoneColliderBase.ShapeType.Capsule;
                collider.radius = item.radius / scale;
                collider.height = (item.length + 2f * item.radius) / scale;
                collider.position = new Vector3(0f, 0.5f * item.length / scale, 0f);
                colliders.Add(collider);
            }

            foreach (var item in spec.physBones ?? Array.Empty<PhysBoneSpec>())
            {
                var root = Find(item.root);
                if (root == null)
                    continue;
                var scale = root.lossyScale.x;
                var chain = root.gameObject.AddComponent<VRCPhysBone>();
                chain.rootTransform = root;
                chain.multiChildType = VRCPhysBoneBase.MultiChildType.Ignore;
                chain.integrationType = VRCPhysBoneBase.IntegrationType.Simplified;
                chain.pull = item.pull;
                chain.spring = item.spring;
                chain.stiffness = item.stiffness;
                chain.gravity = item.gravity;
                chain.gravityFalloff = item.gravityFalloff;
                chain.immobile = item.immobile;
                chain.limitType = VRCPhysBoneBase.LimitType.Angle;
                chain.maxAngleX = item.maxAngle;
                chain.radius = item.radius / scale;
                // Idle hands hang right beside the hem, so avatars usually switch the global hand colliders off here.
                chain.allowCollision = item.handCollision
                    ? VRCPhysBoneBase.AdvancedBool.True
                    : VRCPhysBoneBase.AdvancedBool.False;
                chain.allowGrabbing = VRCPhysBoneBase.AdvancedBool.False;
                chain.allowPosing = VRCPhysBoneBase.AdvancedBool.False;
                var last = root.GetComponentsInChildren<Transform>(true).First(bone => bone.childCount == 0);
                chain.endpointPosition = last.localPosition;
                if (item.useColliders)
                    chain.colliders = colliders.ToList();
            }
        }
    }
}
#endif
