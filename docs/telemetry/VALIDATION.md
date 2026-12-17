# Validation record — 2026-12-01

This is the **pre-deployment** record for the original prototype commits.
It intentionally preserves the compile-only state at that time.
Subsequent approved installation and live results are in [DEPLOYMENT.md](DEPLOYMENT.md).

Kernel source commit: `0993fe5` (experimental telemetry).
Viewer/test commit: `88c66b1`.
Baseline: `dfff819` / upstream tag `2026.11.26`.

## Completed

| Check | Result |
|---|---|
| Full `intel_sriov_compat.ko` + `i915.ko` build, `7.0.14-28-pve` headers | PASS, including MODPOST/link |
| Full same module targets, `7.0.0-44-generic` guest headers | PASS, including MODPOST/link |
| `modinfo` telemetry parameter / kernel vermagic | Present / matching target |
| C disclosure-policy cases | 8910 PASS on both systems |
| C response metadata/layout checks | PASS: lengths, version, echoes, reserved bits |
| Python parser/rate/local-client unit tests | 12 PASS on both systems |
| Viewer against currently running stock guest driver | Correctly reports missing native interface, exit 2 |
| Optional current-guest local fdinfo read | 21 deduplicated clients observed in that sample |
| Working X11/remote modules after compile-only work | Unchanged hashes; Intel X11 status PASS |
| Installation / module reload / reboot | **Not performed** |
| Real PF→GuC→VF telemetry exchange | **Not tested** |
| End-to-end per-VF load accuracy and all-VF coverage | **Not established** |

The C tests exercise shared policy/metadata helpers, not the complete running
kernel service. JSON fixtures are tests, not real host telemetry readings.
Existing local guest fdinfo data is not proof of new PF telemetry transport.

The build environment reported unavailable vmlinux/BTF generation and a pahole
version warning. Module compilation/MODPOST/link completed without treating
undefined-symbol failures as success. Xe was not built by these selected targets.

## Built artifact hashes (not deployed)

| Target | Artifact | SHA256 |
|---|---|---|
| `7.0.14-28-pve` | i915.ko | `fac62532f97a9571928ad78ff5c2fcbbb4670e2c1005e6c7f48bbe6376382fa7` |
| `7.0.14-28-pve` | intel_sriov_compat.ko | `9750ac992a699101a7e0e12b45a35075199c1778d66a8ade1b018299065d819a` |
| `7.0.0-44-generic` | i915.ko | `f0e0c3a53c314dab46f22b568b2bccf7fe6768bf2f6ea638614bf6442e6d9d44` |
| `7.0.0-44-generic` | intel_sriov_compat.ko | `a873482a6f21aeccb918c51f366c05e31eb7e52edcf45c6fee1cbdc2b6500fc0` |

Hashes identify these particular debug builds; different source/build paths
may change ELF hashes. No binary reproducibility guarantee is made.
Large unstripped kernel binaries are not committed to this repository.

## Working deployment remains separate

The actual PF remains on i915-sriov-dkms 2026.11.05; the guest remains on
2026.11.26. Neither loaded module has the new telemetry parameter.
The existing Xorg module remains
`c4110891af9bb5610fa397973ef1c2f5e4cae15cf72273d678bcca0532fe2c49`;
the xrdp VNC module remains
`85019f87260bafca73d565cf3e1ffa8485435424c548a69e52ccccbe2d25a712`.

Before installing, obtain explicit approval for host changes and downtime,
review the [live test plan](TESTING.md), preserve rollback and assign a distinct
experimental DKMS package version. This branch is **not production-ready**.
