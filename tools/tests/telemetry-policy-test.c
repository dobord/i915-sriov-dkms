/* SPDX-License-Identifier: MIT */
#include <assert.h>
#include <stdio.h>
#include "../../drivers/gpu/drm/i915/gt/iov/abi/iov_telemetry_abi.h"

int main(void)
{
	unsigned int checks = 0;

	for (unsigned int policy = 0; policy <= 4; policy++)
		for (unsigned int origin = 0; origin <= 8; origin++)
			for (unsigned int group = 0; group <= IOV_TELEMETRY_GROUPS; group++)
				for (unsigned int target = 0; target <= 32; target++) {
					int expected = 0;
					if (policy >= 1 && policy <= 3) {
						if (group == IOV_TELEMETRY_CAPS)
							expected = target == 0;
						else if (group == IOV_TELEMETRY_GT)
							expected = target == 0 && policy >= 2;
						else if (group == IOV_TELEMETRY_ENGINE)
							expected = policy >= 2;
						else if (group == IOV_TELEMETRY_VF_CONFIG ||
							 group == IOV_TELEMETRY_VF_EVENTS)
							expected = target && (policy == 3 || target == origin);
					}
					assert(iov_telemetry_visible(policy, origin, group, target) ==
					       expected);
					checks++;
				}
	assert(IOV_TELEMETRY_RESPONSE_LEN == 7 + IOV_TELEMETRY_VALUES);
	assert(IOV_TELEMETRY_VALID_MASK == (1u << IOV_TELEMETRY_VALUES) - 1);
	assert(iov_telemetry_reply_metadata_valid(20, 1, 2, 7, 0x3f, 2, 7));
	assert(iov_telemetry_reply_metadata_valid(20, 1, 2, 7,
						IOV_TELEMETRY_STALE, 2, 7));
	for (unsigned int size = 0; size < 40; size++)
		assert(iov_telemetry_reply_metadata_valid(size, 1, 2, 7, 0, 2, 7) ==
		       (size == 20));
	assert(!iov_telemetry_reply_metadata_valid(20, 2, 2, 7, 0, 2, 7));
	assert(!iov_telemetry_reply_metadata_valid(20, 1, 3, 7, 0, 2, 7));
	assert(!iov_telemetry_reply_metadata_valid(20, 1, 2, 8, 0, 2, 7));
	assert(!iov_telemetry_reply_metadata_valid(20, 1, 2, 7, 1u << 20, 2, 7));
	printf("PASS: %u disclosure-policy cases, response layout and metadata validation\n", checks);
	return 0;
}
