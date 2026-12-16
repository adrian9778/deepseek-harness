[TOC]

# 05 · Startup and Configuration: The Assembly Mechanism of Profile, Bundle, and cordis.yml

English | [中文](05-启动与配置-Profile与Bundle.zh.md)

> Tier 4 (configuration layer): Article 01 covered how a profile gets started; this article drills into the configuration's **inner substance** — a plugin tree is not one cordis.yml, but the result of stacking multiple patch layers in a fixed order. Only by understanding this layering do "why editing cordis.yml had no effect" and "why changes made in a bundle get covered by the user's patch" become intelligible.

## 1. First, the Summary

The configuration system = **profile directory (cordis.yml + patches) + Bundle (the installed plugin collection) + command-line patch layer**. At startup, `loadProfileDirectory` scans the Bundle, validates platform and compatibility, and reads out the patch list stacked in order; `composeProfile` merges the stacked result with the bundle tree into the final plugin configuration, which is then handed to the Loader for mounting. **The stacking order is fixed and predictable: bundle first, then user, and finally command-line/overlay** — the later writer wins.

## 2. An Overview of the Configuration Layers

```mermaid
flowchart TD
    subgraph layers["patch 叠加顺序 (readProfilePatches)"]
        L1["① Bundle patches<br/>readBundlePatches"]
        L2["② profile patch 文件<br/>patchPath"]
        L3["③ home patch 文件<br/>PROFILE_PATCH_FILENAME"]
        L4["④ overlayPaths<br/>loadOverlayPatches"]
        L5["⑤ telemetry patch<br/>按环境解析"]
    end
    L1 --> L2 --> L3 --> L4 --> L5
    L5 --> COMPOSE["composeProfile<br/>合并成 Profile"]
    COMPOSE --> MOUNT["Loader 挂载插件树"]
```

`readProfilePatches` (`packages/boot/app-boot/src/profile-context.ts:readProfilePatches+0`) implements these five layers: **concatenation in order after a structuredClone deep copy** (patches stay isolated from each other — copy first, then merge, so one layer can never mutate another). A missing, unreadable, or non-patch-list file in any layer **throws immediately** — misconfiguration fails loud, never silently skipping.

## 3. Bundle: The Distribution Unit of Plugins

A Bundle is "the installation unit of a set of plugins", handled by `loadProfileDirectory` (`packages/boot/app-boot/src/profile.ts:loadProfileDirectory+0`) through a series of steps:

1. **Resolve the Bundle directory**: `resolveBundleDir` locates the installation position from an anchor;
2. **Platform assertion**: `assertBundlePlatform` (`packages/boot/app-boot/src/bundle-platform.ts:assertBundlePlatform+0`) — refuses the Bundle when the platform it declares does not match the current one;
3. **Compatibility evaluation**: `evaluatePluginCompatibility` / `pluginCompatibilityWarning` — warns or refuses when an installed Bundle is incompatible with the DSH version;
4. **Retired-Bundle removal**: `dropRetiredBundles` — retired Bundles no longer enter the tree;
5. **Version exemption**: `readProfileVersionExemptions` — plugins explicitly exempted skip the version gate.

The Bundle's own patches are read through `readBundlePatches` (`profile-context.ts:readBundlePatches+0`) and form the first layer of the stacking — **the Bundle's default configuration is applied before the user's configuration**, after which the user's patch layers can override it.

## 4. cordis.yml and Patch Semantics

cordis.yml defines the profile's **static skeleton** (which plugins and their initial order); patch layers apply **incremental corrections** (change configuration, add or remove plugins, disable entries). The parsing rules for the two are:

- `!!js` expressions are evaluated only under plugin `config` and entry `disabled`; all other metadata stays literal — for conditional combinations use an **overlay** (attach an overlay file via the `--patch` parameter);
- Bare plugins in Raw/Web mode must appear in their resolver manifest's `dependencies` (enforced by `verify-cordis-config`);
- Disabling a plugin does not delete its entry; `disabled: true` keeps it recoverable — on an HMR reload, "not mounted" stays distinguishable from "disabled".

## 5. ESM Resolution: How the Plugin Tree Is Found

Plugin imports flow through `ResolutionRouter` (around `packages/boot/app-boot/src/profile-resolution/resolver.ts:EsmResolve+0`). It intercepts bare imports: on a hit, the routing rule handles it; on a miss, Node's native resolution takes over — while preserving the semantics of "errors point at the real importer" (`throwWithImporter`). **When a plugin's import fails, the error points at the consuming file, not at internals of the loader** — this is the design point that makes troubleshooting friendly.

## 6. How Changes Take Effect

| Change | Effect path | Note |
|---|---|---|
| A patch layer in cordis.yml | Restart the profile (the Loader tree remounts) | Changing the static skeleton requires a restart |
| Disabling a plugin | Set `disabled: true` in a patch | The entry is kept and recoverable |
| A plugin's config | Patch or cordis.yml | If the config change is registered at runtime, whether it takes effect depends on the plugin itself |
| Bundle upgrade | Restart after bundle install | The compatibility evaluation decides whether to allow or warn |
| Platform mismatch | `assertBundlePlatform` refuses outright | Not a warn — the platform invariant is hard |

## 7. Anticipated Common Errors

| Symptom | Actual cause | How to confirm |
|---|---|---|
| Editing cordis.yml had no effect | The static skeleton is read only at startup | Restart the profile |
| The user's patch overrode the Bundle's default | The stacking order is fixed: Bundle first | Check the order in `readProfilePatches` |
| A plugin's import error points at the wrong file | Unintercepted imports keep the original importer semantics | Look at restoreImporter in ResolutionRouter |
| A Bundle will not install | Refused by the platform assertion or compatibility check | The `assertBundlePlatform` / `evaluatePluginCompatibility` logs |
| The `--patch` overlay had no effect | An overlay must be a patch list, otherwise it throws | `loadOverlayPatches` validation |

## 8. Implicit Knowledge: What You Must Know When Reading This Code

1. **The stacking order is a protocol, not an implementation detail**: bundle → profile → home → overlay → telemetry — any debugging approach that assumes "this layer wins first" should be checked against this order first.
2. **Patches are deep-copied before merging**: reading configuration never contaminates layers, and when writing patch files there is no need to worry about loading-order side effects.
3. **Disabling is not deleting**: disabled entries stay in the tree and keep their identity across reloads — this is the foundation of HMR safety.
4. **Misconfiguration fails loud**: missing files, bad formats, and platform mismatches all refuse to start; "wrong configuration but it still runs" does not exist in this system.
5. **The scope of `!!js` is extremely narrow**: expressions are evaluated only in config and disabled — widening that scope creates an injection surface; do not treat it as a general template engine.

## 9. File Index (places referenced in this article)

- `packages/boot/app-boot/src/profile-context.ts:readProfilePatches+0` — the five-layer patch stacking
- `packages/boot/app-boot/src/profile-context.ts:readBundlePatches+0` — Bundle patch reading
- `packages/boot/app-boot/src/profile.ts:loadProfileDirectory+0` — the master entry point for Bundle scanning / platform assertion / compatibility
- `packages/boot/app-boot/src/bundle-platform.ts:assertBundlePlatform+0` — platform assertion
- `apps/cli/src/profile-boot.ts:runProfile+0` — the profile start-up master entry point (anchored in Article 01)
- `apps/cli/src/profile-boot.ts:composeProfile+0` — merging of the stacking result (anchored in Article 01)
- `packages/boot/app-boot/src/profile-resolution/resolver.ts:EsmResolve+0` — plugin import resolution
- Cross-reference: the "configuration section" of Article 01 and the "verification method" of Article 06