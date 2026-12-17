# Intel GPU in KDE System Monitor (VM107)

This addon displays **all available protocol-v1 PF/VF fields**, not unavailable
hardware counters. It leaves the kernel driver, Xorg, xrdp and the standard KDE
GPU plugin unchanged. Requires the working native telemetry deployment described
in [DEPLOYMENT.md](../../docs/telemetry/DEPLOYMENT.md).

## Installed design

1. `intel-sriov-monitor.service` reads the fixed guest Intel VF debugfs endpoints
   once per second using the existing validated decoder.
2. The root-owned snapshot `/run/intel-sriov-monitor/snapshot.json` is atomically
   replaced, mode `0640`, directory `0750`, group `user`. It contains GPU
   metadata and optionally the platform readings described below, with no
   process data, credentials, command lines or write interface.
3. An unprivileged KSystemStats plugin exports `intel_sriov/...` sensors over the
   existing KDE session D-Bus service. The GUI receives **no added capability**.
4. A custom SensorFace table renders strings as strings, unavailable values as
   “Нет данных” / “Не поддерживается”, and numeric quantities with real units.
   The standard text-only face formats UnitNone strings as zero; the addon
   explicitly uses UnitInvalid for text and tests that metadata.
5. The existing Intel overview card is connected to live summary sensors.
   A separate `Intel GPU — PF/VF` page provides frequency, PF-observed engine
   and RC6 history plus full GT, protocol, engine and VF1–VF4 detail tables.
   Other overview cards, including NVIDIA, remain untouched.

CAP_SYS_ADMIN is required by the kernel's read-only debugfs gate. It is bounded
to the collector service, with NoNewPrivileges, a read-only system filesystem,
inaccessible home directories, no external network address families and no
shell/external command execution in the collector. This is not a new
security certification of CAP_SYS_ADMIN or of the GuC transport.

Snapshots carry the guest boot ID and CLOCK_BOOTTIME collection time.
The plugin rejects another boot, malformed data, future timestamps or age >5 s,
invalidates old measurements and reports why. Individual stale PF records are
also invalidated. Numeric missing values cross D-Bus as NaN, **never fake zero**.
Raw u64 timestamp/flags identity is retained as text; busy/RC6 durations are
converted from nanoseconds to seconds.

## Build and installation

These are **VM107-specific administrator steps**, not a generic unattended
installer. Paths, group `user` and PCI `0000:01:00.0` are intentionally fixed.
Back up existing pages/configuration and close only System Monitor first.

```sh
apt-get --no-upgrade --no-install-recommends install \
  libksysguard-dev qt6-base-dev libkf6coreaddons-dev extra-cmake-modules libsensors-dev

cmake -S tools/systemmonitor -B /path/to/isolated-build \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/opt/intel-sriov-monitor/1.1
cmake --build /path/to/isolated-build -j2
cmake --install /path/to/isolated-build

install -d -m 755 /usr/local/libexec/intel-sriov-monitor
install -m 644 tools/systemmonitor/collector.py /usr/local/libexec/intel-sriov-monitor/
install -m 644 tools/i915-sriov-telemetry.py /usr/local/libexec/intel-sriov-monitor/telemetry.py
install -m 644 tools/systemmonitor/intel-sriov-monitor.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now intel-sriov-monitor.service
```

Wait for a healthy dual-GT snapshot, then `python3 tools/systemmonitor/install-ui.py`
as administrator. That script refuses an existing integration, installs the
user SensorFace/page and a **user-service-only** QT_PLUGIN_PATH drop-in. Reload
the user's service manager and restart `plasma-ksystemstats.service` on that
user's session bus. Reopen System Monitor and select the new page. Do not restart
SDDM, Plasma, Xorg or the VM for this addon.

Qt's existing default plugin path remains available, so standard CPU, RAM,
network, NVIDIA and other sensors continue to work.

### Upgrade from 1.0

Back up the two pages, optional GPU rings face, user stats service drop-in,
collector, decoder and CLI. Keep `/opt/intel-sriov-monitor/1.0` for rollback.
Build and install 1.1 alongside it. Update both decoder copies (including
`/usr/local/bin/intel-sriov-telemetry`) and the collector, then restart
`intel-sriov-monitor.service`. With System Monitor closed, run
`python3 tools/systemmonitor/upgrade-power.py` as the **desktop user**
instead of `install-ui.py`. It expects the existing Intel page layout.
Point the user `QT_PLUGIN_PATH` drop-in at the 1.1 directory, reload
the user manager, restart `plasma-ksystemstats.service` and reopen the app.
For rollback restore those backups and restart both sensor services.

`intel_sriov/gpu/power_w` is a numeric UnitWatt sensor for the physical
GPU shared by the host and all VFs. It replaces the former unsupported
text entry `intel_sriov/info/power_w`. Validate with `validate-dbus.py
--expect-power` on a supporting PF or `--expect-no-power` on a legacy PF.
The original KDE generic GPU sensor is not the source. See the
[PP1 wire extension](../../docs/telemetry/PROTOCOL.md) for availability.

### Optional platform power next to CPU usage (VM107)

The **Платформа · PF** ring shows a one-second RAPL PSys average for the
physical platform (host and all guests), its current sustained PL1 setting
and `100 × PSys / PL1`. It does not measure CPU package, wall power, guest
consumption or GPU PP1. PL1 is a longer-window constraint, not a hard cap
on each sample. Above 100% the ring fills and turns red; the number keeps
its true value. This does not by itself indicate active throttling.

This is a separate, opt-in disclosure of aggregate system activity to
**all processes able to connect from guest CID 107**, independent of i915
VF policy. Reserve this CID for the trusted VM. No kernel changes, QGA
polling, IP listener or graphics session restart are required. The host
listens on VSOCK `2:907`, accepts no commands and sends only a fixed
12-byte record (`PSY1`, big-endian u32 microwatts and u32 PL1 microwatts)
on a fresh CID 107 connection. The guest collector adds VSOCK only with
the drop-in. It publishes `intel_sriov/platform/{psys_w,pl1_w,pl1_pct}`.
The host requires enabled `intel-rapl:1` named `psys`, constraint 0 named
`long_term`. A counter reset/wrap, changed limit, invalid interval,
unavailable source or failed connection yields missing data. No cached
value is carried into a new snapshot.

From `tools/systemmonitor`, with VSOCK already configured and the 1.1
plugin installed, back up the guest collector and user's `overview.page`.
Use an unused drop-in name and face directory. On the host as root:

```sh
install -D -m644 psys-host.py /usr/local/libexec/intel-psys-host.py
install -m644 intel-psys-host.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now intel-psys-host.service
```

In the guest as root:

```sh
install -m644 collector.py /usr/local/libexec/intel-sriov-monitor/
install -D -m644 psys.conf /etc/systemd/system/intel-sriov-monitor.service.d/psys.conf
systemctl daemon-reload
systemctl restart intel-sriov-monitor.service
```

Close System Monitor and run `python3 install-platform.py` from a readable
copy with `platform-face/` as the **desktop user**. This only extends the
expected first CPU column. Restart `systemctl --user restart
plasma-ksystemstats.service` and reopen Overview. Check `python3
validate-dbus.py --expect-power --expect-platform`. For rollback disable
and stop the host service, remove the installed host files and guest
drop-in, restore the collector and page, remove the new user sensor face
`~/.local/share/ksysguard/sensorfaces/org.dobord.psys`, reload both
system managers and restart the guest collector and user stats service.

VM107 observation (2026-12-17): KDE reported 485 Intel sensors. Stopping
the host sampler yielded NaN for all three platform values and **Нет
данных** on the ring while GPU PP1 remained available. After starting
it again, the ring recovered at 27.3 W / 28.0 W (97.6%). A separate
above-limit sample displayed 103.7% in red. These are local observations
of the meter, not power tuning or frame-rate qualification.

## Validation and recovery

```sh
python3 -m unittest discover -s tools/systemmonitor -p 'test_*.py' -v
# Run on the user's existing session bus:
python3 tools/systemmonitor/validate-dbus.py
```

Validation covers units/types, both GTs, authenticated VF4 identity, policy 3,
VF1–VF4 quotas, explicit unsupported metrics and NaN rather than synthesized
per-VF utilization. A bounded live collector-freeze test additionally verifies
that old values invalidate after five seconds and recover after collection
resumes. Visual verification is necessary: valid D-Bus strings alone do not
prove that a chart face formats them correctly.

Existing UI backups and build/validation artifacts are on VM107 under:

```text
/root/intel-telemetry-deploy/20261201-103044/system-monitor/
```

Validated on the installed Qt 6.10.2 / KSystemStats 6.6.7 /
Plasma System Monitor 6.6.6 stack: addon compilation, seven collector tests,
the existing twelve decoder tests, and live D-Bus unit/type/identity checks
passed. The final sensor namespace has 480 entries (including KSystemStats
object-name entries and adapter identity, not 480 independent hardware counters).
The collector was frozen for seven seconds: the >5 s invalidation test passed,
then live readings recovered. Russian string rendering and the separate Intel
overview card were visually checked. No driver, Xorg, SDDM or VM restart was
needed for the addon.

To disable the addon, coordinate closing System Monitor, stop/disable
`intel-sriov-monitor.service`, archive (do not discard) the user service drop-in,
`intel-sriov.page` and custom SensorFace, restore the backed-up **Intel card
sections only**, then reload/restart the user's stats service. Preserve later
user edits to all other cards. The separate kernel telemetry driver and CLI
remain operational; kernel-driver rollback is not required for this UI addon.

## Limitations

PF-observed busy percentages are not verified whole-GPU or per-VF utilization.
GGTT/context/doorbell values are quotas, not usage. Temperature, per-VF power, memory
bandwidth and other-VF actual memory usage remain explicitly unsupported.
No Windows mstsc behavior or new external RDP/noVNC session is certified here.
