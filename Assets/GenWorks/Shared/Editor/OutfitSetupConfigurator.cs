#if UNITY_EDITOR
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using nadena.dev.modular_avatar.core;
using UnityEditor;
using UnityEditor.Animations;
using UnityEngine;
using VRC.SDK3.Avatars.Components;
using VRC.SDK3.Avatars.ScriptableObjects;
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
            public ToggleSpec toggle;
            public ShapeToggleSpec shapeToggle;
            public ShapeToggleSpec[] shapeToggles;
        }

        [Serializable]
        private sealed class ToggleSpec
        {
            public string label;
            public string parameter;
            public string[] renderers;
        }

        [Serializable]
        private sealed class ShapeToggleSpec
        {
            public string label;
            public string parameter;
            public string renderer;
            public string shape;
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
            if (spec.toggle != null)
                ConfigureToggle(outfit, spec.toggle, errors);
            if (spec.shapeToggle != null)
                ConfigureShapeToggle(outfit, spec.shapeToggle, errors);
            foreach (var shape in spec.shapeToggles ?? Array.Empty<ShapeToggleSpec>())
                ConfigureShapeToggle(outfit, shape, errors);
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

        private static void ConfigureToggle(GameObject outfit, ToggleSpec spec, List<string> errors)
        {
            if (string.IsNullOrWhiteSpace(spec.label) || string.IsNullOrWhiteSpace(spec.parameter) ||
                spec.renderers == null || spec.renderers.Length == 0)
            {
                errors.Add("Outfit toggle requires a label, parameter and renderers");
                return;
            }
            var renderers = outfit.GetComponentsInChildren<SkinnedMeshRenderer>(true);
            var targets = new List<ToggledObject>();
            foreach (var name in spec.renderers)
            {
                var matches = renderers.Where(r => r.name == name).ToArray();
                if (matches.Length != 1)
                {
                    errors.Add($"Outfit toggle expected one renderer named {name}, found {matches.Length}");
                    return;
                }
                // The outfit is authored before it has an avatar descriptor. Store the path it
                // will have when installed directly under the avatar root.
                var relative = AnimationUtility.CalculateTransformPath(matches[0].transform, outfit.transform);
                targets.Add(new ToggledObject {
                    Object = new AvatarObjectReference { referencePath = outfit.name + "/" + relative }, Active = false
                });
            }
            var installer = new GameObject("Outfit Menu");
            installer.transform.SetParent(outfit.transform, false);
            installer.AddComponent<ModularAvatarMenuInstaller>();
            installer.AddComponent<ModularAvatarMenuGroup>();
            var itemObject = new GameObject(spec.label);
            itemObject.transform.SetParent(installer.transform, false);
            var item = itemObject.AddComponent<ModularAvatarMenuItem>();
            item.label = spec.label;
            item.Control = new VRCExpressionsMenu.Control {
                type = VRCExpressionsMenu.Control.ControlType.Toggle, value = 1f,
                parameter = new VRCExpressionsMenu.Control.Parameter { name = spec.parameter }
            };
            item.automaticValue = false;
            item.isDefault = true;
            var toggle = itemObject.AddComponent<ModularAvatarObjectToggle>();
            toggle.Objects = targets;
            toggle.Inverted = true;
        }

        private static void ConfigureShapeToggle(GameObject outfit, ShapeToggleSpec spec, List<string> errors)
        {
            var menu = outfit.transform.Find("Outfit Menu");
            var renderers = outfit.GetComponentsInChildren<SkinnedMeshRenderer>(true)
                .Where(renderer => renderer.name == spec.renderer).ToArray();
            if (menu == null || renderers.Length != 1 || renderers[0].sharedMesh == null ||
                string.IsNullOrWhiteSpace(spec.label) || string.IsNullOrWhiteSpace(spec.parameter))
            {
                errors.Add("Shape toggle requires an outfit menu, one renderer, a label and a parameter");
                return;
            }
            var mesh = renderers[0].sharedMesh;
            var shapes = Enumerable.Range(0, mesh.blendShapeCount).Select(mesh.GetBlendShapeName)
                .Where(name => name == spec.shape || name.EndsWith("_" + spec.shape, StringComparison.Ordinal)).ToArray();
            if (shapes.Length != 1)
            {
                errors.Add($"Shape toggle expected one {spec.shape}, found {shapes.Length}");
                return;
            }
            var itemObject = new GameObject(spec.label);
            itemObject.transform.SetParent(menu, false);
            var item = itemObject.AddComponent<ModularAvatarMenuItem>();
            item.label = spec.label;
            item.Control = new VRCExpressionsMenu.Control {
                type = VRCExpressionsMenu.Control.ControlType.Toggle, value = 1f,
                parameter = new VRCExpressionsMenu.Control.Parameter { name = spec.parameter }
            };
            item.automaticValue = false;
            item.isDefault = false;
            var relative = AnimationUtility.CalculateTransformPath(renderers[0].transform, outfit.transform);
            itemObject.AddComponent<ModularAvatarShapeChanger>().Shapes = new List<ChangedShape> {
                new ChangedShape {
                    Object = new AvatarObjectReference { referencePath = outfit.name + "/" + relative },
                    ShapeName = shapes[0], ChangeType = ShapeChangeType.Set, Value = 100f
                }
            };
        }

        internal static void ValidateBakedToggle(GameObject avatar, string productId, List<string> errors)
        {
            var spec = Load(productId)?.toggle;
            if (spec == null) return;
            var descriptor = avatar.GetComponent<VRCAvatarDescriptor>();
            var seen = new HashSet<VRCExpressionsMenu>();
            bool FindControl(VRCExpressionsMenu menu, string name)
            {
                if (menu == null || !seen.Add(menu)) return false;
                return menu.controls.Any(control =>
                    (control.type == VRCExpressionsMenu.Control.ControlType.Toggle &&
                     control.parameter?.name == name && control.value == 1f) ||
                    (control.type == VRCExpressionsMenu.Control.ControlType.SubMenu && FindControl(control.subMenu, name)));
            }
            if (descriptor == null || !FindControl(descriptor.expressionsMenu, spec.parameter))
                errors.Add($"Baked avatar menu is missing toggle {spec.parameter}");
            if (descriptor == null) return;
            var fx = descriptor.baseAnimationLayers.FirstOrDefault(layer =>
                layer.type == VRCAvatarDescriptor.AnimLayerType.FX).animatorController;
            if (fx == null)
            {
                errors.Add("Baked avatar FX controller is missing");
                return;
            }
            var controller = fx as AnimatorController;
            var parameter = controller?.parameters.FirstOrDefault(p => p.name == spec.parameter);
            var animator = avatar.GetComponent<Animator>();
            if (parameter == null || animator == null)
            {
                errors.Add($"Baked FX parameter or avatar Animator missing: {spec.parameter}");
                return;
            }
            var targets = spec.renderers.Select(name => avatar.GetComponentsInChildren<SkinnedMeshRenderer>(true)
                .Where(renderer => renderer.name == name).ToArray()).ToArray();
            if (targets.Any(matches => matches.Length != 1))
            {
                errors.Add("Baked toggle renderer names are missing or ambiguous");
                return;
            }
            animator.runtimeAnimatorController = fx;
            animator.cullingMode = AnimatorCullingMode.AlwaysAnimate;
            animator.Rebind();
            void SetToggle(AnimatorControllerParameter selected, bool enabled)
            {
                if (selected.type == AnimatorControllerParameterType.Bool)
                    animator.SetBool(selected.name, enabled);
                else if (selected.type == AnimatorControllerParameterType.Float)
                    animator.SetFloat(selected.name, enabled ? 1f : 0f);
                else if (selected.type == AnimatorControllerParameterType.Int)
                    animator.SetInteger(selected.name, enabled ? 1 : 0);
                else
                    throw new InvalidOperationException($"Unsupported toggle parameter type: {selected.type}");
                animator.Update(0.1f);
                animator.Update(0.1f);
            }
            SetToggle(parameter, false);
            var off = targets.Select(matches => matches[0].gameObject.activeSelf).ToArray();
            SetToggle(parameter, true);
            var on = targets.Select(matches => matches[0].gameObject.activeSelf).ToArray();
            for (var i = 0; i < targets.Length; i++)
                if (off[i] || !on[i])
                    errors.Add($"Baked FX did not switch {spec.renderers[i]}: off={off[i]}, on={on[i]}");
            var shapeConfig = Load(productId);
            var shapeSpecs = (shapeConfig?.shapeToggles ?? Array.Empty<ShapeToggleSpec>()).ToList();
            if (shapeConfig?.shapeToggle != null) shapeSpecs.Insert(0, shapeConfig.shapeToggle);
            foreach (var shapeSpec in shapeSpecs)
            {
            seen.Clear();
            if (!FindControl(descriptor.expressionsMenu, shapeSpec.parameter))
                errors.Add($"Baked avatar menu is missing toggle {shapeSpec.parameter}");
            var shapeParameter = controller.parameters.FirstOrDefault(p => p.name == shapeSpec.parameter);
            var shapeRenderer = avatar.GetComponentsInChildren<SkinnedMeshRenderer>(true)
                .SingleOrDefault(r => r.name == shapeSpec.renderer);
            if (shapeParameter == null || shapeRenderer?.sharedMesh == null)
            {
                errors.Add($"Baked shape parameter or renderer missing: {shapeSpec.parameter}");
                continue;
            }
            var shapeIndex = Enumerable.Range(0, shapeRenderer.sharedMesh.blendShapeCount).Single(i => {
                var name = shapeRenderer.sharedMesh.GetBlendShapeName(i);
                return name == shapeSpec.shape || name.EndsWith("_" + shapeSpec.shape, StringComparison.Ordinal);
            });
            SetToggle(shapeParameter, false);
            var shapeOff = shapeRenderer.GetBlendShapeWeight(shapeIndex);
            SetToggle(shapeParameter, true);
            var shapeOn = shapeRenderer.GetBlendShapeWeight(shapeIndex);
            if (Mathf.Abs(shapeOff) > 0.1f || Mathf.Abs(shapeOn - 100f) > 0.1f)
                errors.Add($"Baked FX did not switch {shapeSpec.shape}: off={shapeOff}, on={shapeOn}");
            }
        }
    }
}
#endif
