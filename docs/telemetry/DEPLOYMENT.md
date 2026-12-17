# User-approved live trial — 2026-12-01

For the later shared graphics power extension and its separate live and
on-disk verification, see [PP1.md](PP1.md).

This is an experimental deployment, not production certification.
The user explicitly authorized driver installation and reboots, including
upgrading the hypervisor baseline to upstream `2026.11.26`.

## Installed PF

- Kernel: `7.0.14-28-pve`.
- DKMS: `2026.11.26.telemetry1`, source commit
  `da26905705b573b9d32e0aa602b003be908353c6`.
- Loaded version after host reboot: `2026.11.26-sriov-telemetry1`.
- Explicit PF policy: `sriov_telemetry=3`, four enabled VFs.
- VFs stay bound to vfio-pci; VM107 owns VF4 (`0000:00:02.4`).
- PF-local telemetry is populated for GT0 and GT1.

The PF hot-unload attempt returned "Module i915 is in use". No forced removal
was attempted. All VMs were stopped before the approved host reboot.
A one-shot postboot service verified PF version/policy/VF binding and started
only VM107 after checking shared-disk/RTX conflicts.

## First live VF result and receive-side correction

VM107 booted with telemetry1 and retained Intel hardware OpenGL/Plasma X11,
TigerVNC and xrdp. Xorg/xrdp module hashes matched the validated baseline.
However, native telemetry reads returned EPROTO on both GTs.

Cause: the existing Relay API strips HXG origin/type and returns DATA0 in
word 0. The original telemetry VF erroneously rechecked that word as a header.
Commit `47d4357` fixes this receive-side adaptation in telemetry2. Wire protocol
v1 and the telemetry1 PF service remain compatible. The PF does not need another
reboot for a VF-only correction.

## Final VF and native exchange results

- VM107 kernel: `7.0.0-44-generic`.
- Installed DKMS: `2026.11.26.telemetry2`.
- Source commit: `47d435712f4e1ab13214ab237e4e08c899f79545`.
- Loaded version after the additional guest reboot:
  `2026.11.26-sriov-telemetry2`.
- Native GT0 and GT1 records successfully arrive through GuC Relay.
- CAPS identifies caller VF4, PF policy 3 and four enabled VFs.
- All VF1–VF4 quota/state/event records are available.
- An exact comparison against PF-local cache matched all 13 GT0 and 14 GT1
  records (sample timestamp, validity and payload). CAPS caller VFID is correctly
  replaced with 4 on the VF rather than the PF-local value 0.
- 45 consecutive samples per GT under graphics/media tests: no protocol errors,
  no stale CAPS; maximum sample ages 890 ms (GT0), 829 ms (GT1).
- Unprivileged user reads of both debugfs endpoints were denied as intended.

The bounded smoke tests passed:

| Test | Result |
|---|---|
| Plasma desktop remains native Intel OpenGL + X11 + GLX | PASS |
| Default/explicit Intel GLX, EGL, Vulkan, VAAPI discovery | PASS |
| Actual GLX readback/presentation, Vulkan frame submission | PASS |
| Repeated Vulkan/GL rendering | PASS |
| Hardware VAAPI H.264 encode (180 frames) | PASS |
| Hardware VAAPI decode | PASS |
| Local ffmpeg DRM video engine time: encode / decode | 419601988 / 266338904 ns |
| sddm, TigerVNC console, xrdp, QEMU guest agent active | PASS |
| VNC 5900 and RDP 3389 listeners restored | PASS |
| New GPU HANG / BUG / WARNING / Oops / relay-failure log matches | None during this smoke check |

This is not a new Windows mstsc maximize/minimize certification or an external
RDP/noVNC end-to-end session test. The validated Xorg and xrdp module hashes
remained unchanged:

```text
Xorg c4110891af9bb5610fa397973ef1c2f5e4cae15cf72273d678bcca0532fe2c49
xrdp 85019f87260bafca73d565cf3e1ffa8485435424c548a69e52ccccbe2d25a712
```

PF-observed busy counters increased during the VF workload (render:
6478471302 ns; one video engine: 750538542 ns over the sample interval).
This establishes observed counter movement in this workload, **not** exhaustive
all-VF coverage, attribution, or calibrated utilization accuracy. All per-VF
busy percentages and whole-GPU utilization remain unsupported/null.
Temperature, power and other-VF actual memory usage also remain unsupported.

PF-reported requested frequency stayed at 800 MHz on GT0 and 100 MHz on GT1
while actual-frequency observations varied. These are the PF driver's different
observations; do not reinterpret a PF requested value as the guest's requested
clock or raw zero as an established 0% utilization.

The host boot also logged nvme1n1 partition read errors, which were present in
the previous boot before telemetry deployment as well. Storage was not modified
or diagnosed by this GPU task. Out-of-tree/signature taint notices are present;
this is not a clean, upstream-signed kernel configuration.

## Installed file identities

| System | Module file | SHA256 |
|---|---|---|
| PF | `updates/dkms/i915.ko` | `8351266e0ef53650b5e1d96f4da855eb8697dc267151683dde0dc4363a7e1b1a` |
| PF | `updates/dkms/intel_sriov_compat.ko` | `20370cf851afcd030cd5e708dcdc11e0cfb87d7cff1d60725b30c925aa7998f2` |
| VF | `updates/dkms/i915.ko.zst` | `2d57f25ed29781475d4db155a70c8e84ca02b5e0fee9b92f05ac216c9b56bb24` |
| VF | `updates/dkms/intel_sriov_compat.ko.zst` | `94130917dd016776b754e72048bdef59a217c09691b11cbae814824500ace0e2` |

These are installed signed/compressed artifacts, not the earlier unstripped
compile-only files in VALIDATION.md. Source provenance is recorded separately
in each `/usr/src/i915-sriov-dkms-<version>/TELEMETRY-SOURCE.json`.

## Reading the installed interface

The viewer was installed as `/usr/local/bin/intel-sriov-telemetry` on both
systems. From VM107:

```sh
sudo intel-sriov-telemetry --count 2 --local-clients
# Continuous JSONL; Ctrl-C to stop:
sudo intel-sriov-telemetry --count 0 --local-clients
```

From the hypervisor, use its local PF address:

```sh
intel-sriov-telemetry --pci 0000:00:02.0 --count 2
```

Ordinary intel_gpu_top is not extended by this private interface.

## Recovery and limitations

On host and guest, original modules, initramfs and configuration were saved under:

```text
/root/intel-telemetry-deploy/20261201-103044/
```

`rollback --confirm` prepares the former driver on disk, without live module
unload or automatic reboot. Original host DKMS is `2026.11.05`; original guest
DKMS is `2026.11.26`. Use only after coordinating downtime. Never unload the PF
under running VFs. Do not start VM106 alongside VM107 (shared disks), or
VM100/104 alongside VM107 (shared RTX).

DKMS AUTOINSTALL is disabled for this trial. Existing xe/kvmgt modules were
not rebuilt or certified. New kernels, suspend/reset/unplug stress, adversarial
request/flood validation and security/performance certification remain outside
the acceptance evidence recorded here.
