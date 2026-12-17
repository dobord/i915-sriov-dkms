# Shared graphics power — 2026-12-17

The [optional v1 tuple](PROTOCOL.md#optional-physical-graphics-power-telemetry3-pf)
is carried by GuC Relay. No VM network, guest agent, virtual PMU, extra
relay round trip or writable guest control is needed for sampling.
The [KDE instructions](../../tools/systemmonitor/README.md#upgrade-from-10)
cover existing profiles. Use a matched PF build and retain the prior kernel,
modules and configuration before changing DKMS. No VF upgrade is required
for an existing telemetry2 receiver.

## Local observations

- On a single-package Meteor Lake system, `power/energy-gpu/`, PP1 and
  the RAPL subdomain named `uncore` tracked the same counter. These are
  different access paths, not independent calibrations. Package and
  platform energy are not graphics energy. The PF reads only PP1 and
  its unit, not a sysfs name or a difference of other domains.
- Built and installed signed telemetry3 DKMS modules for `7.0.14-31-pve`.
  The current boot kept its telemetry1 PF and used Linux livepatch for
  `telemetry_work` alone, built from the same sampler change. The original
  function matched the installed module and the patch transition completed.
  The full telemetry3 module was verified on disk, not boot-tested.
  Never transplant a livepatch to a different driver build.
- The first PF sample advertised a baseline without an interval. Over
  12 following intervals the mean was 1.2072 W versus 1.2090 W via the
  host GPU perf event. Compare integrated energy over the measured time,
  not the mean of arbitrarily spaced viewer polls.
- With the existing telemetry2 guest and policy 3, 16 distinct GT0 cache
  timestamps, masks and complete 13-word carrier payloads matched the PF
  exactly. Values spanned 0.484–2.159 W. GT1 had no duplicate power.
- Built KDE addon 1.1 and verified UnitWatt, changing values on the session
  bus, and a visible watt reading in the Intel overview. Suspending the
  collector for seven seconds invalidated power to NaN; collection and
  live values recovered. Both GTs and all four VF quota entries remained
  available. No cold boot or encrypted CI result is implied.

## Check and rollback

Run the CLI once on the PF with its local `--pci` and once on the guest
with its VF `--pci`. Check `gt_sources[].power_w`, `power_interval_ns`,
`power_scope` and the transport. For exact comparison match `host_sample_ns`
on the carrier, not wall time or the changing age field. On the guest run
`python3 tools/systemmonitor/validate-dbus.py --expect-power` on the desktop
session bus. The stale test uses `--expect-unavailable` and the legacy PF
test uses `--expect-no-power`.

To undo the current-boot sampler change, disable only its livepatch, wait
for the transition to finish and verify the legacy carrier after the next
sample. Never force a transition or unload an in-use PF. For future boots
restore the saved DKMS set for the targeted kernel and check module
selection and initramfs contents before a coordinated maintenance reboot.
On the old PF the upgraded UI reports no power instead of zero.
