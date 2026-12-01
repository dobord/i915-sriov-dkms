# Validated Intel SR-IOV baseline for VM107

> This file describes the original `vm107/validated-guest-20261130` baseline.
> The separate `feature/pf-vf-telemetry-v1` branch **does add experimental kernel
> source changes**; see [telemetry documentation](../telemetry/README.md).

The baseline branch records the Intel kernel-driver baseline used with a custom
Xorg split-render module and a separate xrdp VNC resize fix.
It does **not** introduce a new local i915 kernel-source patch.

## Exact versions

| Location | Upstream tag | Commit | Running kernel when validated |
|---|---|---|---|
| Linux guest | `2026.11.26` | `8818629b42156779a94a1ac5ce865e424b53bd25` | `7.0.0-44-generic` |
| Proxmox host | `2026.11.05` | `3fea06d13befa78e876048fa2da481d07e1f60c9` | `7.0.14-28-pve` |

All 1466 files installed under the guest's DKMS source directory were compared
by SHA256 with this branch's upstream base: no missing files or content differences.
This is a source comparison, not a claim of bit-for-bit reproducible kernel
module binaries. Host and guest releases are intentionally recorded separately.
The host's 1466 installed source files were independently compared with
`2026.11.05` as well: zero missing files or content differences.

## Validated guest policy

```conf
# /etc/modprobe.d/intel-arc-sriov-vf.conf
options i915 enable_guc=3

# /etc/modprobe.d/71-intel-vf-use-i915.conf
blacklist xe
```

Secure Boot was disabled. i915 was bound to the Meteor Lake VF; xe was not
loaded. These settings are for the tested guest, not a universal installation
recipe and not permission to reconfigure an active host.

The VF is render-only in this setup: `drmIsKMS()` returns false and
`drmModeGetResources()` fails with `EOPNOTSUPP`. This is not fixed by pretending
that the VF has display connectors. A separate QEMU/Bochs KMS device supplies
the virtual display.

GuC reports `PRELOADED` / SR-IOV VF submission; HuC on the media GT reports
`PRELOADED`. The VF's reported GuC version `0.0`, or HuC `N/A` on a different GT,
was not treated as proof of firmware failure.

## Companion branches

- Xorg: <https://github.com/dobord/xserver/tree/vm107/intel-vf-x11-20261130>
- xrdp: <https://github.com/dobord/xrdp/tree/vm107/vnc-resize-completion-20261130>

The Xorg module renders through the Intel render node, then downloads/copies
completed pixels into a separate QEMU dumb buffer. Rendering is hardware-backed;
presentation is **not zero-copy**. Stock Mesa, Xorg core and KWin are retained.

The tested userspace included Mesa 26.0.8, libdrm 2.4.131 and Intel media driver
26.1.2. Tests covered native GLX/EGL, Vulkan presentation, KWin engine activity,
VA-API H.264 encode/decode with video-engine counters, resolution changes and
guest reboot persistence. This is a functional baseline, not a universal
compatibility or long-term stability certification.

## Important limitations

- Do not automatically replace this driver with xe to solve an Xorg/RDP issue.
- Do not assume arbitrary host/guest DKMS versions are interchangeable.
- Create/configure VFs on the PF host, not through guest `sriov_numvfs`.
- Keep a known-good kernel, serial console and Guest Agent recovery path.
- An optional guest-only primary-node permission workaround is described in the
  Xorg branch. Applications continue to use the Intel **render** node.
- Future driver/userspace updates require revalidation; no automatic installer
  or live driver reload is added by this branch.

For driver installation, licensing and upstream changes, see the project's
original README and COPYING. This branch preserves the upstream kernel sources.
