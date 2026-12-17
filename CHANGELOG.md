# Changelog

## [Unreleased]

### Added

- Optional VM107 System Monitor platform ring shows host RAPL PSys watts,
  sustained PL1 and the uncapped percentage beside CPU usage. Opt in with
  the dedicated host VSOCK service and guest collector drop-in. This shares
  aggregate host activity with CID 107 independently of GPU relay policy.

- The telemetry3 PF optionally exports shared Intel GPU power from RAPL
  PP1 on single-package Meteor Lake systems. Global policies 2/3 disclose
  this additional activity signal; the v1 relay and telemetry2 VF remain
  compatible. Unsupported, stale and incomplete intervals yield no value.

### Changed

- KDE addon 1.1 replaces the unsupported `intel_sriov/info/power_w` text
  placeholder with `intel_sriov/gpu/power_w` in watts. Existing profiles
  can migrate the Intel overview and detail cards with `upgrade-power.py`.
