/* SPDX-License-Identifier: MIT */
#ifndef __INTEL_IOV_TELEMETRY_H__
#define __INTEL_IOV_TELEMETRY_H__

#include <linux/types.h>

struct intel_iov;
struct seq_file;

void intel_iov_telemetry_init(struct intel_iov *iov);
void intel_iov_telemetry_start(struct intel_iov *iov);
void intel_iov_telemetry_resume(struct intel_iov *iov);
void intel_iov_telemetry_stop(struct intel_iov *iov);
void intel_iov_telemetry_fini(struct intel_iov *iov);
int intel_iov_telemetry_reply(struct intel_iov *iov, u32 origin, u32 relay_id,
			    const u32 *msg, u32 len);
int intel_iov_telemetry_show(struct seq_file *m, struct intel_iov *iov);

#endif
