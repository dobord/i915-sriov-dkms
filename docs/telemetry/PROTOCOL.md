# Experimental telemetry wire protocol v1

This is a **private fork extension**, not an allocated Intel ABI or stable
Linux userspace ABI. Action `0x7f10` is locally chosen and must be reviewed
for conflicts before rebasing to another upstream. The standard IOV handshake
is unchanged; discovery is an explicit telemetry CAPS request, never boot-critical.

Transport: existing GuC VF/PF relay. Each GT has its own instance/cache.
Headers follow the existing HXG origin/type conventions.

## Request (exactly 4 dwords)

| DW | Meaning |
|---|---|
| 0 | HOST-origin REQUEST; DATA0 must be zero; ACTION `0x7f10` |
| 1 | Protocol version, exactly `1` |
| 2 | Group ID |
| 3 | Target: zero, engine ID, or VFID depending on group |

VF identity is the authenticated relay origin, **not** a caller-supplied VFID.
Lengths, version, reserved DATA0, group/target and PF disclosure policy are checked.

## Success response (exactly 20 dwords)

| DW | Meaning |
|---|---|
| 0 | HXG HOST SUCCESS; DATA0 = cache age milliseconds, saturated to the field maximum |
| 1 | Version `1` |
| 2–3 | Echoed group/target |
| 4–5 | Host CLOCK_BOOTTIME sample ns (including suspend), low/high |
| 6 | Validity bits 0–12, plus bit31 STALE; other bits reserved zero |
| 7–19 | 13 values, each u32 |

This table describes the **wire** response. The existing
`intel_iov_relay_send_to_pf()` API validates the HXG origin/type, then returns
only DATA0 in buffer word 0. `fetch_page()` reconstructs the internal HXG header;
it must not interpret the returned DATA0 as a raw wire header. The initial
telemetry1 VF missed this distinction and rejected valid replies with EPROTO;
telemetry2 corrects it without changing wire protocol v1 or the PF service.

Adjacent low/high words represent a u64. Both validity bits must be set.
Invalid/reserved payload values are zero-filled. Consumers must use validity,
not interpret zero as proof a metric exists. Sample timestamps precede
best-effort collection; they do not imply simultaneous hardware sampling.

Malformed requests, disabled/denied export, cache-not-ready, missing target and
rate limiting use the existing relay error mechanism. Exact errno mapping through
older GuC/relay implementations needs live validation; consumers must not assume
every failure can be classified from one particular errno.

## Groups / value slots

### 0: CAPS, target 0

| Slot | Meaning |
|---|---|
| 0 | PF export policy 1/2/3 |
| 1 | Actual caller VFID; 0 for PF-local debugfs reader |
| 2 | Enabled VFs exported, clamped to v1 limit (policy >=2) |
| 3 | Driver total VF limit (policy >=2) |
| 4–5 | GT ID, raw driver GT type enum |
| 6 | Engine-ID mask (policy >=2) |
| 7–8 | Graphics major version, raw GRAPHICS_VER_FULL encoding |
| 9 | Sample period ms |
| 10 | Request budget per second per VF per GT |
| 11 | Implemented VF export limit for this device, at most 64 |
| 12 | Device reset count (policy >=2) |

GT type/IP encodings remain tied to this driver baseline. They are not a
promise of permanent cross-version enum compatibility.

### 1: GT, target 0, policy >=2

| Slot | Meaning / unit |
|---|---|
| 0 | GT driver awake reference available, 0/1; not a physical power measurement |
| 1–2 | Actual/requested frequency MHz, when sampled |
| 3–5 | Configured minimum/maximum/boost frequency MHz |
| 6–8 | RP0/RP1/RPn MHz |
| 9–10 | RC6 cumulative ns low/high, if sampled |
| 11 | Normalized throttle flags |
| 12 | Device reset count |

Throttle flags: bit0 any limit, bit1 PL1, bit2 PL2, bit3 PL4, bit4 thermal,
bit5 PROCHOT, bit6 RATL, bit7 VR_THERMALERT, bit8 VR_TDC.

### 2: ENGINE, target engine ID, policy >=2

| Slot | Meaning |
|---|---|
| 0–1 | Engine UABI class and instance |
| 2–3 | PF-observed cumulative busy ns low/high, if stats are supported |
| 4 | Scope marker `1`: PF-observed accounting; coverage of VF work unverified |
| 5 | Device reset count |
| 6–12 | Reserved/invalid |

Do not label this as per-VF utilization or established whole-device utilization.
No aggregation of parallel engines into a single fake GPU percentage is specified.

### 3: VF_CONFIG, target nonzero VFID

| Slot | Meaning / unit |
|---|---|
| 0–1 | Allocated GGTT quota bytes low/high; root GT allocation for media GT |
| 2–3 | GuC context and doorbell quotas |
| 4 | Execution quantum ms |
| 5 | Preemption timeout us |
| 6–7 | schedule-if-idle and reset-engine policy, 0/1 |
| 8 | Adverse-event sample period ms |
| 9–10 | auto-provisioning and paused flags, 0/1 |
| 11–12 | Raw driver VF-state bits low/high |

State bits 0–6: FLR in progress, FLR start pending, FLR done received,
FLR finish pending, FLR done synchronization pending, pause in progress,
paused by suspend. Top `unsigned long` bit: FLR failure. The validated target
is x86_64 (bit63); raw state encoding is not portable stable UAPI.

### 4: VF_EVENTS, target nonzero VFID

Slots 0–5: adverse notification counters for CAT_ERR, ENGINE_RESET, PAGE_FAULT,
H2G_STORM, IRQ_STORM, DOORBELL_STORM.

Slots 6–11: corresponding raw configured threshold values, in the existing
GuC provisioning ABI's units. Event-count thresholds and storm-time thresholds
must not all be reinterpreted as time or utilization.

Slot12: reserved/invalid.

Counters are u32, may wrap/reset, and do not carry a guaranteed persistent
per-VF generation ID. No cumulative lifetime or event-rate guarantee is made.

## Read-only debugfs serialization

```text
schema=1 source=pf_cache transport=guc_relay experimental=1
record group=0 target=0 host_sample_ns=... age_ms=... valid=0x... values=v0,...,v12
error group=3 target=2 code=-...
```

PF local reads use `transport=local`. Records may be partial; each group has
its own validity and age. Userland rejects malformed rows, duplicates, invalid
targets and reserved bits. It presents unsupported metrics as JSON null.
