# Architecture

This document describes how the Manjaro fork classifies NVIDIA GPUs, selects a driver recommendation and integrates with MHWD. It covers the current implementation in the maintainer's `manjaro` branch.

## 1. Components and data flow

The recommendation path has four main parts:

1. **Hardware discovery** — the tool reads the system's PCI information and identifies NVIDIA display devices.
2. **Device classification** — `database.py`, `device.py` and `supported_chips.py` combine `supported-gpus.json` with NVIDIA's supportedchips documents.
3. **Recommendation logic** — `recommendation.py` and `cli.py` resolve the module flavour, legacy branch and mixed-GPU policy.
4. **Output and integration** — `output.py` prints or executes Manjaro installation instructions; MHWD can consume the dedicated CLI output modes.

The Assistant does not replace MHWD or the package manager. MHWD still resolves the installed configuration, removes conflicts, installs the packages and runs the configuration's hooks.

## 2. NVIDIA data sources

The fork uses two kinds of NVIDIA vendor data.

### 2.1 `supported-gpus.json`

The package build extracts `supported-gpus.json` and the NVIDIA EULA from NVIDIA's published `nvidia-driver-assistant` DEB. The JSON provides GPU names, feature flags and a `legacybranch` value when one is present.

The JSON remains the primary source for an explicitly populated `legacybranch`. The supportedchips parser can fill a missing legacy-branch value, but it does not silently replace an existing JSON value when the two sources disagree.

### 2.2 The six supportedchips documents

The package build downloads and validates six NVIDIA documents:

| Document installed in package data | Used for |
|---|---|
| `supportedchips620.html` (current primary branch) | Primary Production Branch device-to-branch mapping, including legacy section anchors and the primary `Current` device list |
| `supportedchips595.html` | Separately tracked 595 device list; validated and exposed to the parser, but not a selectable MHWD package family in this fork |
| `supportedchips580.html` | Devices in the 580 branch's `Current` table |
| `supportedchips470.html` | The 470xx branch's own supported-device table |
| `supportedchips390.html` | The 390xx branch's own supported-device table |
| `supportedchips340.html` | The 340xx branch's own supported-device table |

The primary branch is configured by `_primary_branch` in the PKGBUILD (currently `620`). The 595 document is tracked independently; the MHWD branch selector deliberately skips 595 because this fork has no corresponding 595 utils package family or MHWD profile.

The parser has two formats to handle:

- The latest and 580 documents use section anchors and `devidXXXX` table-row IDs. The first four hexadecimal digits are the PCI Device ID; any subsystem suffix in the row ID is not written to the MHWD list.
- The older 470/390/340 documents use ordinary HTML tables with a `Device PCI ID` column. The parser reads the first PCI ID in that column and ignores additional subsystem vendor/device IDs. It stops at the document's own legacy-list boundary so later, older driver lists are not accidentally included.

All six documents are validated during packaging. A missing, empty or unparseable required document causes build-time validation to fail instead of silently producing an incomplete package.

## 3. Per-device classification and module flavour

The current implementation is in `Device` (`device.py`). The relevant sequence is:

1. Read the JSON `legacybranch`, if present.
2. Look up the four-digit PCI Device ID in the latest supportedchips map.
3. If JSON does not provide a legacy branch and the latest supportedchips map identifies a legacy section, use that branch as the missing legacy classification.
4. If JSON already provides a legacy branch but the supportedchips map disagrees, log a warning and retain the JSON branch.
5. Determine whether the device appears in the 580 `Current` list and whether it appears in the latest 6xx `Current` list.
6. Resolve the module flavour.

The module-flavour rules in `_parse_features()` are deliberately simple and ordered:

- An explicit legacy branch of 580 or lower requires the proprietary (`closed`) kernel module. A `kernelopen` flag in JSON cannot override this.
- A device in the latest 6xx `Current` list, with no JSON legacy branch, is treated as a current GPU and requires the open kernel module.
- Remaining devices use the supported module-feature flags from `supported-gpus.json`.

The 580 `Current` membership is not itself a general open/closed decision. It is used by the mixed-GPU resolver to determine whether the whole detected set can use a common 580 driver.

## 4. Legacy branch selection

`recommendation.py` evaluates all detected NVIDIA devices and identifies the highest supported legacy branch and any unsupported legacy devices. The configured `min_supported_legacy_branch` is currently `580` in `data/overrides.yaml`.

The Manjaro-specific distribution policy is then applied by `cli.py` using `data/distro.yaml`. The current policy entry sets `min_official_branch: 340`; this value controls how the Assistant handles branches that were initially classified below its general supported-legacy threshold. It is a policy value in this fork and must be kept aligned with the actual package/repository policy. It is not a statement that the maintainer's custom Debian-based driver package work is official Manjaro packaging.

For a branch that is available through the configured policy, the Assistant merges the device back into the branch recommendation. For a branch below that policy threshold, the configured fallback behaviour is used.

## 5. Mixed-GPU policy

Mixed hardware needs more than a simple highest-branch comparison.

### 5.1 580 legacy plus latest 6xx

When at least one device is classified as legacy 580 and at least one device appears in the latest 6xx `Current` list, the tool checks whether **every detected NVIDIA device** is also present in the 580 `Current` list:

- If all devices are listed, the system can use branch 580 with the proprietary module.
- If any device is absent, there is no common 580 driver for the complete set. The recommendation prioritises the latest 6xx driver for the newer GPU and passes the incompatible 580 legacy device(s) to the existing unsupported-device handling.

This test uses the 580 document specifically. It does not assume that support in one legacy document implies support in another.

### 5.2 Other unsupported legacy hardware alongside a modern GPU

If the recommendation includes an open-capable modern GPU while another detected device requires a legacy branch below the configured supported threshold, the CLI's mixed-device handling prioritises the modern GPU. It reports that the incompatible legacy device will not work with the selected driver rather than claiming that one driver can serve both.

### 5.3 Simulations

`--simulate-mixed` covers the GTX 750 Ti (legacy 580) plus an RTX 5070. `--simulate-badmix` covers an older legacy 470 device plus an RTX 5070. These cases exercise the decision logic; they do not replace testing with physical hardware.

## 6. MHWD CLI interfaces

The Assistant exposes three MHWD-oriented output modes. They have distinct purposes.

| Command | Output | Scope | Used by |
|---|---|---|---|
| `nvidia-driver-assistant --mhwd` | `open` or `closed` | Overall module-flavour recommendation | MHWD config hooks / `nvidia-recommended-driver` |
| `nvidia-driver-assistant --mhwd-config` | Config name such as `video-nvidia-580xx` | Overall recommended branch | MHWD `authority` mode |
| `nvidia-driver-assistant --mhwd-branch --mhwd-device-id ID` | `current` or a numeric NVIDIA branch | One PCI Device ID | MHWD `corrective` mode |

These modes intentionally print only the requested value to standard output so that MHWD shell/C++ code can consume it safely.

### 6.1 `--mhwd-config`

`_resolve_mhwd_config()` maps the overall selected branch to the corresponding config name:

| Selected branch | Config name |
|---|---|
| No legacy branch / latest | `video-nvidia` |
| `580` | `video-nvidia-580xx` |
| `470` | `video-nvidia-470xx` |
| `390` | `video-nvidia-390xx` |
| `340` | `video-nvidia-340xx` |

The final config must also exist in the MHWD database and match the hardware according to its `DEVICEIDS` rules.

### 6.2 `--mhwd-branch --mhwd-device-id`

This is a per-device query. It normalises the supplied PCI Device ID, finds the NVIDIA driver branches that list that ID as supported, and then selects the highest-priority branch that is selectable by this MHWD integration. It deliberately does not run the global multi-GPU recommendation algorithm.

The primary Production Branch is returned to MHWD as `current`; legacy branches are returned as numeric strings. The separately tracked 595 document does not produce a selectable result because there is no corresponding MHWD utils package family in this fork.

An unknown, invalid or unselectable PCI ID returns no branch and causes the command to fail. MHWD must not interpret a failed lookup as an arbitrary branch.

### 6.3 ISO-aware package availability

In a Manjaro Live ISO, the branch selector also checks the local MHWD package store:

```text
/run/miso/sfs/mhwdfs/opt/mhwd/pkg/
````

The selector first determines which NVIDIA branches support the PCI Device ID using the packaged supportedchips data. It then inspects the local package directory and considers a branch available only when the corresponding main NVIDIA utils package archive is present:

| MHWD branch                           | Main package family used as the presence marker |
| ------------------------------------- | ----------------------------------------------- |
| Primary Production Branch (`current`) | `nvidia-utils`                                  |
| `580`                                 | `nvidia-580xx-utils`                            |
| `470`                                 | `nvidia-470xx-utils`                            |
| `390`                                 | `nvidia-390xx-utils`                            |
| `340`                                 | `nvidia-340xx-utils`                            |

The package check accepts the supported Arch package archive formats and requires a versioned package filename. It checks the main utils archive only; it does not inspect every package belonging to the driver family. MHWD remains responsible for resolving and installing the rest of the profile dependencies, including the kernel module.

The selector returns the highest-priority branch that satisfies both conditions:

1. The NVIDIA document lists the device as supported by that branch.
2. The corresponding main utils package archive is present in the Live ISO package store.

The primary Production Branch is exposed to MHWD as `current`. The 595 document does not add a selectable MHWD branch because there is no matching MHWD utils package family.

If the MISO package directory is absent or cannot be read, the Assistant cannot determine ISO package availability. It therefore preserves repository-mode behaviour by allowing the known MHWD branch families to remain eligible; normal repository resolution is left to MHWD and pacman.

## **7. The two alternative MHWD integration modes**

The MHWD package carries two alternative patches. Only one is selected for a given package build. They change how MHWD chooses the config; they do not change the Assistant's Python recommendation logic.

### **7.1 Authority mode**

The authority patch calls `nvidia-driver-assistant --mhwd-config` before NVIDIA config selection. It extracts the branch from the returned config name and looks for an available MHWD profile for that branch.

- If the Assistant returns a valid result, MHWD selects an available profile with the matching NVIDIA branch.
- If the Assistant cannot return a valid config/branch, MHWD does not choose an NVIDIA driver by its usual priority order.
- If no matching profile exists for the NVIDIA device, that device is skipped with a warning instead of silently selecting a different NVIDIA branch.

This mode makes the Assistant's whole-system branch decision authoritative for NVIDIA selection. Non-NVIDIA handling remains within MHWD's existing logic.

### **7.2 Corrective mode**

The corrective patch preserves MHWD's native priority-based selection as the starting point. It then checks each NVIDIA device using:

```shell
nvidia-driver-assistant --mhwd-branch --mhwd-device-id <PCI_DEVICE_ID>
```

The patch compares the returned branch with the branch encoded in the selected MHWD config:

- If the branches match, the original MHWD selection is retained.
- If the Assistant cannot determine a branch for that device, the original MHWD selection is retained.
- If the branches differ, MHWD searches for a config with the selected branch while retaining whether the original selection was a hybrid or non-hybrid profile.
- If no matching config exists, MHWD skips that device and reports the reason instead of installing the wrong branch.

In a Live ISO, the Assistant's branch result already accounts for the local main-utils package archives described in Section 6.3. As a result, a branch whose utils archive is not included in the ISO is not selected merely because the GPU is compatible with it.

If the MISO package directory is absent, the Assistant uses its repository-mode fallback and the selector can return a branch based on hardware compatibility and the known MHWD package families.

### **7.3 Selecting a mode**

The MHWD PKGBUILD selects one patch through `NVIDIA_ASSISTANT_MODE`:

- `authority` selects `0001-mhwd-nvidia-assistant-integration.patch`.
- `corrective` selects `0002-mhwd-nvidia-assistant-corrective.patch`.

Do not apply both patches to the same MHWD source tree. The exact packaging details and patch application method are covered in [Building.md](https://Building.md?utm_source=chatgpt.com).

## **8. MHWD config database and&#x20;**`.ids`**&#x20;files**

MHWD config files use `DEVICEIDS` entries that can reference files under:

```plaintext
/var/lib/mhwd/ids/pci/
```

The NVIDIA split packages continue to provide the `mhwd-nvidia*` package names because MHWD and the config database still depend on those package names and their `.ids` payloads. What has been retired in the relevant 390xx, 470xx, 580xx and latest package builds is the old `mhwd-nvidia` shell-script **generator**, not the MHWD split packages.

The current generator is:

```shell
nvidia-driver-assistant --generate-ids <branch>
```

It writes a comment header and a sorted, unique list of four-digit PCI Device IDs to standard output. It does not write to the live MHWD database itself. Package build functions redirect the output into the appropriate package staging directory.

The generated list can be adjusted with `--add-ids` and `--remove-ids`. Both options may be used in the same invocation:

```shell
nvidia-driver-assistant --generate-ids 580 \
  --add-ids 1abc 2def \
  --remove-ids 1380 0fef \
  > nvidia-580xx.ids
```

Each option accepts space-separated or comma-separated four-digit hexadecimal PCI Device IDs, with an optional `0x` prefix. The Assistant applies additions first and removals second, then sorts and de-duplicates the result. If an ID appears in both lists, removal takes precedence. Both modifiers require `--generate-ids`.

These are explicit list overrides, not NVIDIA support claims. An added ID may not appear in NVIDIA's vendor document. The `.ids` generator still writes only to stdout; the shell redirect or package function chooses the output file.

To audit installed files without changing them:

```shell
sudo nvidia-driver-assistant --check-ids
```

The audit checks missing, undocumented, duplicate and malformed IDs against the corresponding NVIDIA supportedchips document. See [Building.md](https://Building.md?utm_source=chatgpt.com) for examples.

## **9. Kernel-module package selection**

The MHWD config database can use `nvidia-recommended-driver` (the `show-driver` compatibility wrapper) to invoke `nvidia-driver-assistant --mhwd`. This wrapper is retained for compatibility and is marked deprecated in the source script; new `MHWDCONFIG` code can call `nvidia-driver-assistant --mhwd` directly. The resulting `open` or `closed` value selects the matching kernel-module package in the config's `DEPKMOD` logic.

This is separate from selecting the MHWD config name. In short:

- `--mhwd-config` selects the branch-specific MHWD profile.
- `--mhwd` selects the open or proprietary module flavour within the profile.

The Assistant reports the decision; the MHWD script and pacman perform the installation.

## **10. Boundaries and limitations**

- The two MHWD modes are alternatives and have different decision scopes: whole-system authority versus per-device correction.
- Both modes require the Assistant executable, the relevant MHWD configs and their `.ids` data to be installed.
- The corrective mode's ISO-aware availability check uses the main NVIDIA utils archive as a marker; it does not prove that every dependency or the matching MHWD config is present.
- A branch can be correctly identified by the Assistant but still be unavailable if the MHWD database does not contain a matching profile.
- The corrective mode retains MHWD's native selection when a per-device lookup fails; this is deliberate fallback behaviour, not proof that the priority choice is correct.
- The authority mode does not silently fall back to NVIDIA priority selection when its branch cannot be resolved or matched.
- Manual `--add-ids` and `--remove-ids` overrides change MHWD's generated matching lists; they do not prove that the NVIDIA driver supports the added hardware.
- Mixed-GPU behaviour must be validated against the actual hardware and the exact set of installed MHWD hybrid profiles.
