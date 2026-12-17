/* SPDX-License-Identifier: MIT */
/*
 * Experimental, opt-in dobord PF/VF telemetry extension.
 * This private action is not an Intel/GuC-assigned stable ABI.
 */
#ifndef _IOV_TELEMETRY_ABI_H_
#define _IOV_TELEMETRY_ABI_H_

#define IOV_ACTION_VF2PF_QUERY_TELEMETRY	0x7f10
#define IOV_TELEMETRY_VERSION		1u
#define IOV_TELEMETRY_REQUEST_LEN		4u
#define IOV_TELEMETRY_RESPONSE_LEN	20u
#define IOV_TELEMETRY_VALUES		13u
#define IOV_TELEMETRY_VALID_MASK		0x1fffu
#define IOV_TELEMETRY_STALE		(1u << 31)
#define IOV_TELEMETRY_PERIOD_MS		1000u
#define IOV_TELEMETRY_STALE_MS		3000u
#define IOV_TELEMETRY_MAX_VFS		64u
#define IOV_TELEMETRY_REQUESTS_PER_SEC	256u

/* Optional device-wide energy tuple on GT0 ENGINE 0, not engine power. */
#define IOV_TELEMETRY_PP1_V1		0x50503101u
#define IOV_TELEMETRY_PP1_TAG		6u
#define IOV_TELEMETRY_PP1_TICKS		7u
#define IOV_TELEMETRY_PP1_SHIFT		8u
#define IOV_TELEMETRY_PP1_DELTA		9u
#define IOV_TELEMETRY_PP1_NS		10u

/* Policy: disabled; caller VF only; caller + PF observations; all VFs + PF. */
#define IOV_TELEMETRY_DISABLED	0u
#define IOV_TELEMETRY_SELF	1u
#define IOV_TELEMETRY_GLOBAL	2u
#define IOV_TELEMETRY_ALL		3u

enum iov_telemetry_group {
	IOV_TELEMETRY_CAPS,
	IOV_TELEMETRY_GT,
	IOV_TELEMETRY_ENGINE,
	IOV_TELEMETRY_VF_CONFIG,
	IOV_TELEMETRY_VF_EVENTS,
	IOV_TELEMETRY_GROUPS,
};

/* Pure disclosure-policy helper shared with the host-side protocol test. */
static inline int iov_telemetry_visible(unsigned int policy, unsigned int origin,
					unsigned int group, unsigned int target)
{
	if (!policy || policy > IOV_TELEMETRY_ALL)
		return 0;
	switch (group) {
	case IOV_TELEMETRY_CAPS:
		return target == 0;
	case IOV_TELEMETRY_GT:
		return target == 0 && policy >= IOV_TELEMETRY_GLOBAL;
	case IOV_TELEMETRY_ENGINE:
		return policy >= IOV_TELEMETRY_GLOBAL;
	case IOV_TELEMETRY_VF_CONFIG:
	case IOV_TELEMETRY_VF_EVENTS:
		return target && (policy == IOV_TELEMETRY_ALL || target == origin);
	default:
		return 0;
	}
}

static inline int
iov_telemetry_reply_metadata_valid(unsigned int length, unsigned int version,
				   unsigned int group, unsigned int target,
				   unsigned int valid, unsigned int expected_group,
				   unsigned int expected_target)
{
	return length == IOV_TELEMETRY_RESPONSE_LEN &&
	       version == IOV_TELEMETRY_VERSION &&
	       group == expected_group && target == expected_target &&
	       !(valid & ~(IOV_TELEMETRY_VALID_MASK | IOV_TELEMETRY_STALE));
}

/*
 * Request: HXG header (DATA0 MBZ), version, group, target.
 * Target is zero for CAPS/GT, engine ID for ENGINE, VFID for VF groups.
 *
 * Response: HXG success header (DATA0 = saturated cache age in ms),
 * version, echoed group, echoed target, host CLOCK_BOOTTIME sample ns low/high,
 * validity bitmap (bits 0..12) + STALE, then 13 u32 values.
 * u64 fields use adjacent low/high values; both validity bits are required.
 * Reserved values and bits are zero. Missing data is invalid, never fake zero.
 */
#endif
