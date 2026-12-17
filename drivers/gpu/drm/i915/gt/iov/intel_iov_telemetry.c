// SPDX-License-Identifier: MIT
/*
 * Opt-in, cached PF observations over the existing GuC PF/VF relay.
 * No guest-directed MMIO, no GuC queries from a relay callback, no fake per-VF
 * engine utilization. This is an experimental private protocol, not PMU UAPI.
 */
#include <linux/bitfield.h>
#include <linux/jiffies.h>
#include <linux/ktime.h>
#include <linux/seq_file.h>
#include <linux/slab.h>
#include <linux/timekeeping.h>
#include <linux/workqueue.h>
#ifdef CONFIG_X86
#include <asm/msr.h>
#include <asm/topology.h>
#endif

#include "abi/iov_telemetry_abi.h"
#include "gt/intel_engine.h"
#include "gt/intel_gt.h"
#include "gt/intel_gt_pm.h"
#include "gt/intel_gt_regs.h"
#include "gt/intel_rc6.h"
#include "gt/intel_rps.h"
#include "i915_gpu_error.h"
#include "intel_iov_relay.h"
#include "intel_iov_telemetry.h"
#include "intel_iov_utils.h"

struct telemetry_page {
	u64 sample_ns;
	u32 valid;
	u32 values[IOV_TELEMETRY_VALUES];
};

struct intel_iov_telemetry {
	struct intel_iov *iov;
	struct delayed_work work;
	spinlock_t lock;
	bool ready;
	bool running;
	u32 policy;
	u32 vfs;
	u32 nr_pages;
	struct telemetry_page *pages;
	struct telemetry_page *scratch;
	unsigned long rate_window[IOV_TELEMETRY_MAX_VFS + 1];
	u32 rate_count[IOV_TELEMETRY_MAX_VFS + 1];
};

#define VF_PAGES_START (2 + I915_NUM_ENGINES)
#define TELEMETRY_MAX_AGE FIELD_MAX(GUC_HXG_RESPONSE_MSG_0_DATA0)

static void put32(struct telemetry_page *p, u32 index, u32 value)
{
	p->values[index] = value;
	p->valid |= BIT(index);
}

static void put64(struct telemetry_page *p, u32 index, u64 value)
{
	put32(p, index, lower_32_bits(value));
	put32(p, index + 1, upper_32_bits(value));
}

static int page_index(struct intel_iov_telemetry *t, u32 group, u32 target)
{
	switch (group) {
	case IOV_TELEMETRY_CAPS:
	case IOV_TELEMETRY_GT:
		return target ? -EINVAL : group;
	case IOV_TELEMETRY_ENGINE:
		return target < I915_NUM_ENGINES ? 2 + target : -EINVAL;
	case IOV_TELEMETRY_VF_CONFIG:
	case IOV_TELEMETRY_VF_EVENTS:
		if (!target || target > t->vfs)
			return -EINVAL;
		return VF_PAGES_START + 2 * target +
		       (group == IOV_TELEMETRY_VF_EVENTS);
	default:
		return -EOPNOTSUPP;
	}
}

static u32 throttle_flags(u32 raw)
{
	return (!!(raw & GT0_PERF_LIMIT_REASONS_MASK) << 0) |
	       (!!(raw & POWER_LIMIT_1_MASK) << 1) |
	       (!!(raw & POWER_LIMIT_2_MASK) << 2) |
	       (!!(raw & POWER_LIMIT_4_MASK) << 3) |
	       (!!(raw & THERMAL_LIMIT_MASK) << 4) |
	       (!!(raw & PROCHOT_MASK) << 5) |
	       (!!(raw & RATL_MASK) << 6) |
	       (!!(raw & VR_THERMALERT_MASK) << 7) |
	       (!!(raw & VR_TDC_MASK) << 8);
}

static void sample_gt(struct intel_iov_telemetry *t)
{
	struct intel_gt *gt = iov_to_gt(t->iov);
	struct intel_rps *rps = &gt->rps;
	struct telemetry_page *p = &t->scratch[IOV_TELEMETRY_GT];
	intel_wakeref_t wakeref;
	i915_reg_t reg;

	put32(p, 3, intel_rps_get_min_frequency(rps));
	put32(p, 4, intel_rps_get_max_frequency(rps));
	put32(p, 5, intel_rps_get_boost_frequency(rps));
	put32(p, 6, intel_rps_get_rp0_frequency(rps));
	put32(p, 7, intel_rps_get_rp1_frequency(rps));
	put32(p, 8, intel_rps_get_rpn_frequency(rps));
	put32(p, 12, i915_reset_count(&gt->i915->gpu_error));
	/* Do not wake a parked GT just to fill telemetry. */
	wakeref = intel_gt_pm_get_if_awake(gt);
	put32(p, 0, !!wakeref);
	if (!wakeref)
		return;
	put32(p, 1, intel_rps_read_actual_frequency(rps));
	put32(p, 2, intel_rps_get_requested_frequency(rps));
	if (gt->rc6.supported)
		put64(p, 9, intel_rc6_residency_ns(&gt->rc6, INTEL_RC6_RES_RC6));
	reg = intel_gt_perf_limit_reasons_reg(gt);
	if (i915_mmio_reg_valid(reg))
		put32(p, 11, throttle_flags(intel_uncore_read(gt->uncore, reg)));
	intel_gt_pm_put(gt, wakeref);
}

/* RAPL PP1 is shared by the PF and all its VFs. Use the root render
 * record as a carrier so existing v1 VFs can forward it without probing
 * another group. Never read MSRs on a relay request or wake a parked GT.
 */
static void sample_gpu_energy(struct intel_iov_telemetry *t)
{
#ifdef CONFIG_X86
	struct intel_gt *gt = iov_to_gt(t->iov);
	const struct telemetry_page *prev = &t->pages[2 + RCS0];
	struct telemetry_page *p = &t->scratch[2 + RCS0];
	u32 units, ticks, high, shift, delta;
	u64 elapsed;

	BUILD_BUG_ON(RCS0 != 0);
	if (gt->info.id || !IS_METEORLAKE(gt->i915) || IS_DGFX(gt->i915) ||
	    boot_cpu_has(X86_FEATURE_HYPERVISOR) || topology_max_packages() != 1 ||
	    !(p->valid & BIT(5)))
		return;
	if (rdmsr_safe(MSR_RAPL_POWER_UNIT, &units, &high) ||
	    rdmsr_safe(MSR_PP1_ENERGY_STATUS, &ticks, &high))
		return;
	shift = FIELD_GET(GENMASK(12, 8), units);
	if (shift != 14) /* tested Meteor Lake energy unit: 1/16384 J */
		return;
	put32(p, IOV_TELEMETRY_PP1_TAG, IOV_TELEMETRY_PP1_V1);
	put32(p, IOV_TELEMETRY_PP1_TICKS, ticks);
	put32(p, IOV_TELEMETRY_PP1_SHIFT, shift);

	/* This work item is the only publisher. stop() drains it before
	 * clearing the previous sample. Discard reset and suspend gaps.
	 */
	if (prev->values[IOV_TELEMETRY_PP1_TAG] != IOV_TELEMETRY_PP1_V1 ||
	    prev->values[IOV_TELEMETRY_PP1_SHIFT] != shift ||
	    prev->values[5] != p->values[5])
		return;
	elapsed = p->sample_ns - prev->sample_ns;
	delta = ticks - prev->values[IOV_TELEMETRY_PP1_TICKS]; /* u32 wrap */
	if (elapsed < NSEC_PER_SEC / 2 || elapsed > 3ULL * NSEC_PER_SEC ||
	    !delta || (u64)delta * NSEC_PER_SEC > (elapsed * 256) << shift)
		return;
	put32(p, IOV_TELEMETRY_PP1_DELTA, delta);
	put32(p, IOV_TELEMETRY_PP1_NS, elapsed);
#endif
}

static void sample_engines(struct intel_iov_telemetry *t)
{
	struct intel_gt *gt = iov_to_gt(t->iov);
	struct intel_engine_cs *engine;
	enum intel_engine_id id;

	for_each_engine(engine, gt, id) {
		struct telemetry_page *p = &t->scratch[2 + id];
		ktime_t now;

		put32(p, 0, engine->uabi_class);
		put32(p, 1, engine->uabi_instance);
		/*
		 * This is the PF driver's observed engine accounting. Its coverage
		 * of VF work MUST be validated on hardware before calling it
		 * physical-total utilization, and it is NEVER per-VF attribution.
		 */
		put32(p, 4, 1); /* scope: PF-observed, all-VF coverage unverified */
		put32(p, 5, i915_reset_count(&gt->i915->gpu_error));
		if (intel_engine_supports_stats(engine))
			put64(p, 2, ktime_to_ns(intel_engine_get_busy_time(engine, &now)));
	}
}

static void sample_vfs(struct intel_iov_telemetry *t)
{
	struct intel_iov *iov = t->iov;
	struct intel_iov *ggtt_iov = iov_to_gt(iov)->type == GT_MEDIA ?
				    iov_get_root(iov) : iov;
	struct mutex *mutex = pf_provisioning_mutex(iov);
	u32 id, threshold, count = min_t(u32, pf_get_numvfs(iov), t->vfs);

	/* Never block behind provisioning that may itself be waiting for GuC. */
	if (!mutex_trylock(mutex))
		return;
	if (!iov->pf.provisioning.configs || !iov->pf.state.data)
		goto unlock;
	for (id = 1; id <= count; id++) {
		const struct intel_iov_config *cfg = &iov->pf.provisioning.configs[id];
		struct intel_iov_data *state = &iov->pf.state.data[id];
		struct telemetry_page *p =
			&t->scratch[page_index(t, IOV_TELEMETRY_VF_CONFIG, id)];
		struct telemetry_page *events =
			&t->scratch[page_index(t, IOV_TELEMETRY_VF_EVENTS, id)];

		if (ggtt_iov->pf.provisioning.configs) {
			const struct drm_mm_node *node =
				&ggtt_iov->pf.provisioning.configs[id].ggtt_region;

			put64(p, 0, drm_mm_node_allocated(node) ? node->size : 0);
		}
		put32(p, 2, cfg->num_ctxs);
		put32(p, 3, cfg->num_dbs);
		put32(p, 4, cfg->exec_quantum);
		put32(p, 5, cfg->preempt_timeout);
		put32(p, 6, iov->pf.provisioning.policies.sched_if_idle);
		put32(p, 7, iov->pf.provisioning.policies.reset_engine);
		put32(p, 8, iov->pf.provisioning.policies.sample_period);
		put32(p, 9, iov->pf.provisioning.auto_mode);
		put32(p, 10, READ_ONCE(state->paused));
		put64(p, 11, READ_ONCE(state->state));
		BUILD_BUG_ON(IOV_THRESHOLD_MAX > 6);
		for (threshold = 0; threshold < IOV_THRESHOLD_MAX; threshold++) {
			put32(events, threshold, READ_ONCE(state->adverse_events[threshold]));
			put32(events, threshold + 6, cfg->thresholds[threshold]);
		}
	}
unlock:
	mutex_unlock(mutex);
}

static void telemetry_work(struct work_struct *work)
{
	struct intel_iov_telemetry *t =
		container_of(to_delayed_work(work), struct intel_iov_telemetry, work);
	struct intel_gt *gt = iov_to_gt(t->iov);
	struct telemetry_page *caps = &t->scratch[IOV_TELEMETRY_CAPS];
	unsigned long flags;
	u32 i;

	memset(t->scratch, 0, sizeof(*t->scratch) * t->nr_pages);
	for (i = 0; i < t->nr_pages; i++)
		t->scratch[i].sample_ns = ktime_get_boottime_ns();
	put32(caps, 0, t->policy);
	/* values[1] is the caller VFID, filled by the request handler. */
	put32(caps, 4, gt->info.id);
	put32(caps, 5, gt->type);
	put32(caps, 7, GRAPHICS_VER(gt->i915));
	put32(caps, 8, GRAPHICS_VER_FULL(gt->i915));
	put32(caps, 9, IOV_TELEMETRY_PERIOD_MS);
	put32(caps, 10, IOV_TELEMETRY_REQUESTS_PER_SEC);
	put32(caps, 11, t->vfs);
	if (t->policy >= IOV_TELEMETRY_GLOBAL) {
		put32(caps, 2, min_t(u32, pf_get_numvfs(t->iov), t->vfs));
		put32(caps, 3, pf_get_totalvfs(t->iov));
		put32(caps, 6, gt->info.engine_mask);
		put32(caps, 12, i915_reset_count(&gt->i915->gpu_error));
		if (!test_bit(I915_RESET_BACKOFF, &gt->reset.flags)) {
			sample_gt(t);
			sample_engines(t);
			sample_gpu_energy(t);
		}
	}
	sample_vfs(t);
	spin_lock_irqsave(&t->lock, flags);
	memcpy(t->pages, t->scratch, sizeof(*t->pages) * t->nr_pages);
	if (t->running)
		schedule_delayed_work(&t->work, msecs_to_jiffies(IOV_TELEMETRY_PERIOD_MS));
	spin_unlock_irqrestore(&t->lock, flags);
}

void intel_iov_telemetry_init(struct intel_iov *iov)
{
	struct intel_iov_telemetry *t;
	u32 policy = READ_ONCE(iov_to_i915(iov)->params.sriov_telemetry);

	if (!policy)
		return;
	if (policy > IOV_TELEMETRY_ALL) {
		IOV_ERROR(iov, "invalid sriov_telemetry policy; export remains disabled\n");
		return;
	}
	t = kzalloc(sizeof(*t), GFP_KERNEL);
	if (!t)
		return;
	t->iov = iov;
	t->policy = policy;
	t->vfs = min_t(u32, pf_get_totalvfs(iov), IOV_TELEMETRY_MAX_VFS);
	t->nr_pages = VF_PAGES_START + 2 * (t->vfs + 1);
	t->pages = kcalloc(t->nr_pages, sizeof(*t->pages), GFP_KERNEL);
	t->scratch = kcalloc(t->nr_pages, sizeof(*t->scratch), GFP_KERNEL);
	if (!t->pages || !t->scratch) {
		kfree(t->scratch);
		kfree(t->pages);
		kfree(t);
		return;
	}
	spin_lock_init(&t->lock);
	INIT_DELAYED_WORK(&t->work, telemetry_work);
	iov->pf.service.telemetry = t;
}

void intel_iov_telemetry_resume(struct intel_iov *iov)
{
	struct intel_iov_telemetry *t = iov->pf.service.telemetry;
	unsigned long flags;

	if (!t)
		return;
	spin_lock_irqsave(&t->lock, flags);
	if (t->ready && !t->running) {
		t->running = true;
		schedule_delayed_work(&t->work, msecs_to_jiffies(IOV_TELEMETRY_PERIOD_MS));
	}
	spin_unlock_irqrestore(&t->lock, flags);
}

void intel_iov_telemetry_start(struct intel_iov *iov)
{
	struct intel_iov_telemetry *t = iov->pf.service.telemetry;

	if (t) {
		WRITE_ONCE(t->ready, true);
		intel_iov_telemetry_resume(iov);
	}
}

void intel_iov_telemetry_stop(struct intel_iov *iov)
{
	struct intel_iov_telemetry *t = iov->pf.service.telemetry;
	unsigned long flags;

	if (!t)
		return;
	spin_lock_irqsave(&t->lock, flags);
	t->running = false;
	spin_unlock_irqrestore(&t->lock, flags);
	cancel_delayed_work_sync(&t->work);
	/* Do not expose pre-reset/suspend values as current samples. */
	spin_lock_irqsave(&t->lock, flags);
	memset(t->pages, 0, sizeof(*t->pages) * t->nr_pages);
	spin_unlock_irqrestore(&t->lock, flags);
}

void intel_iov_telemetry_fini(struct intel_iov *iov)
{
	struct intel_iov_telemetry *t = iov->pf.service.telemetry;

	if (!t)
		return;
	intel_iov_telemetry_stop(iov);
	kfree(t->scratch);
	kfree(t->pages);
	kfree(t);
	iov->pf.service.telemetry = NULL;
}

static int read_cache(struct intel_iov *iov, u32 origin, u32 group, u32 target,
		      u32 *response)
{
	struct intel_iov_telemetry *t = iov->pf.service.telemetry;
	struct telemetry_page page;
	unsigned long flags;
	u64 age;
	int index;
	u32 policy;

	if (!t)
		return -EACCES;
	policy = t->policy;
	if (origin > t->vfs || (origin && origin > pf_get_numvfs(iov)))
		return -EINVAL;
	index = page_index(t, group, target);
	if (index < 0)
		return index;
	if (!iov_telemetry_visible(policy, origin, group, target))
		return -EACCES;
	if (group == IOV_TELEMETRY_VF_CONFIG || group == IOV_TELEMETRY_VF_EVENTS) {
		if (target > pf_get_numvfs(iov))
			return -ENOENT;
	}
	spin_lock_irqsave(&t->lock, flags);
	if (origin) {
		if (time_after_eq(jiffies, t->rate_window[origin] + HZ)) {
			t->rate_window[origin] = jiffies;
			t->rate_count[origin] = 0;
		}
		if (t->rate_count[origin] >= IOV_TELEMETRY_REQUESTS_PER_SEC) {
			spin_unlock_irqrestore(&t->lock, flags);
			return -EAGAIN;
		}
		t->rate_count[origin]++;
	}
	page = t->pages[index];
	spin_unlock_irqrestore(&t->lock, flags);
	if (!page.sample_ns)
		return -EAGAIN;
	age = div_u64(ktime_get_boottime_ns() - page.sample_ns, NSEC_PER_MSEC);
	if (group == IOV_TELEMETRY_CAPS)
		put32(&page, 1, origin);
	memset(response, 0, IOV_TELEMETRY_RESPONSE_LEN * sizeof(*response));
	response[0] = FIELD_PREP(GUC_HXG_MSG_0_ORIGIN, GUC_HXG_ORIGIN_HOST) |
		      FIELD_PREP(GUC_HXG_MSG_0_TYPE, GUC_HXG_TYPE_RESPONSE_SUCCESS) |
		      FIELD_PREP(GUC_HXG_RESPONSE_MSG_0_DATA0,
				 min_t(u64, age, TELEMETRY_MAX_AGE));
	response[1] = IOV_TELEMETRY_VERSION;
	response[2] = group;
	response[3] = target;
	response[4] = lower_32_bits(page.sample_ns);
	response[5] = upper_32_bits(page.sample_ns);
	response[6] = page.valid |
		      (age > IOV_TELEMETRY_STALE_MS ? IOV_TELEMETRY_STALE : 0);
	memcpy(response + 7, page.values, sizeof(page.values));
	return 0;
}

int intel_iov_telemetry_reply(struct intel_iov *iov, u32 origin, u32 relay_id,
			    const u32 *msg, u32 len)
{
	u32 response[IOV_TELEMETRY_RESPONSE_LEN];
	int err;

	if (len != IOV_TELEMETRY_REQUEST_LEN)
		return -EMSGSIZE;
	if (FIELD_GET(GUC_HXG_REQUEST_MSG_0_DATA0, msg[0]))
		return -EINVAL;
	if (msg[1] != IOV_TELEMETRY_VERSION)
		return -EOPNOTSUPP;
	if (!origin)
		return -EACCES;
	err = read_cache(iov, origin, msg[2], msg[3], response);
	if (err)
		return err;
	return intel_iov_relay_reply_to_vf(&iov->relay, origin, relay_id,
					 response, ARRAY_SIZE(response));
}

static int fetch_page(struct intel_iov *iov, u32 group, u32 target, u32 *response)
{
	u32 request[IOV_TELEMETRY_REQUEST_LEN] = {
		FIELD_PREP(GUC_HXG_MSG_0_ORIGIN, GUC_HXG_ORIGIN_HOST) |
		FIELD_PREP(GUC_HXG_MSG_0_TYPE, GUC_HXG_TYPE_REQUEST) |
		FIELD_PREP(GUC_HXG_REQUEST_MSG_0_ACTION, IOV_ACTION_VF2PF_QUERY_TELEMETRY),
		IOV_TELEMETRY_VERSION, group, target,
	};
	int ret;

	if (intel_iov_is_pf(iov))
		return read_cache(iov, 0, group, target, response);
	memset(response, 0, IOV_TELEMETRY_RESPONSE_LEN * sizeof(*response));
	ret = intel_iov_relay_send_to_pf(&iov->relay, request, ARRAY_SIZE(request),
					response, IOV_TELEMETRY_RESPONSE_LEN);
	if (ret < 0)
		return ret;
	/*
	 * Relay validates origin/type and returns DATA0 in response[0], not
	 * the wire HXG header (see relay_handle_reply()). Reconstitute our
	 * internal page format only after checking the returned metadata.
	 */
	if (!iov_telemetry_reply_metadata_valid(ret, response[1], response[2],
					      response[3], response[6], group, target) ||
	    !FIELD_FIT(GUC_HXG_RESPONSE_MSG_0_DATA0, response[0]))
		return -EPROTO;
	response[0] = FIELD_PREP(GUC_HXG_MSG_0_ORIGIN, GUC_HXG_ORIGIN_HOST) |
		      FIELD_PREP(GUC_HXG_MSG_0_TYPE, GUC_HXG_TYPE_RESPONSE_SUCCESS) |
		      FIELD_PREP(GUC_HXG_RESPONSE_MSG_0_DATA0, response[0]);
	return 0;
}

static int print_page(struct seq_file *m, struct intel_iov *iov,
		      u32 group, u32 target, u32 *response)
{
	u32 i;
	int err = fetch_page(iov, group, target, response);

	if (err) {
		seq_printf(m, "error group=%u target=%u code=%d\n", group, target, err);
		return err;
	}
	seq_printf(m, "record group=%u target=%u host_sample_ns=%llu age_ms=%u valid=0x%x values=",
		   group, target, (u64)response[5] << 32 | response[4],
		   FIELD_GET(GUC_HXG_RESPONSE_MSG_0_DATA0, response[0]), response[6]);
	for (i = 0; i < IOV_TELEMETRY_VALUES; i++)
		seq_printf(m, "%s%u", i ? "," : "", response[7 + i]);
	seq_putc(m, '\n');
	return 0;
}

int intel_iov_telemetry_show(struct seq_file *m, struct intel_iov *iov)
{
	u32 response[IOV_TELEMETRY_RESPONSE_LEN], scratch[IOV_TELEMETRY_RESPONSE_LEN];
	u32 policy, caller, count, engines, id;
	intel_wakeref_t wakeref = NULL;

	seq_printf(m, "schema=1 source=pf_cache transport=%s experimental=1\n",
		   intel_iov_is_vf(iov) ? "guc_relay" : "local");
	if (intel_iov_is_vf(iov))
		wakeref = intel_runtime_pm_get(iov_to_gt(iov)->uncore->rpm);
	if (print_page(m, iov, IOV_TELEMETRY_CAPS, 0, response))
		goto out;
	/* CAPS slots 0/1 are mandatory; invalid remote metadata is not trusted. */
	if ((response[6] & 3) != 3)
		goto out;
	policy = response[7];
	caller = response[8];
	if (policy > IOV_TELEMETRY_ALL || !policy ||
	    caller > IOV_TELEMETRY_MAX_VFS)
		goto out;
	if (policy >= IOV_TELEMETRY_GLOBAL) {
		if ((response[6] & (BIT(2) | BIT(6))) != (BIT(2) | BIT(6)))
			goto out;
		count = min_t(u32, response[9], IOV_TELEMETRY_MAX_VFS);
		engines = response[13];
		print_page(m, iov, IOV_TELEMETRY_GT, 0, scratch);
		for (id = 0; id < min_t(u32, I915_NUM_ENGINES, 32); id++)
			if (engines & BIT(id))
				print_page(m, iov, IOV_TELEMETRY_ENGINE, id, scratch);
	} else {
		count = caller;
	}
	for (id = policy == IOV_TELEMETRY_ALL ? 1 : caller;
	     id && id <= count; id++) {
		print_page(m, iov, IOV_TELEMETRY_VF_CONFIG, id, scratch);
		print_page(m, iov, IOV_TELEMETRY_VF_EVENTS, id, scratch);
		if (policy != IOV_TELEMETRY_ALL)
			break;
	}
out:
	if (wakeref)
		intel_runtime_pm_put(iov_to_gt(iov)->uncore->rpm, wakeref);
	return 0;
}
