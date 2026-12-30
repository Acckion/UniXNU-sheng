/* SPDX-License-Identifier: MIT */
/* UniXNU/AppleAuthStore @ 6721554, compat/compat_policy.h.
 * Unmodified ranges 15-29, 555-577 and 687-706. See NOTICE.md. */
#pragma once

#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#ifdef __cplusplus
extern "C" {
#endif

#if defined(__clang__) || defined(__GNUC__)
#define RW_COMPAT_UNUSED __attribute__((unused))
#else
#define RW_COMPAT_UNUSED
#endif

static inline RW_COMPAT_UNUSED bool
rw_proc_is_store_proc(const char *proc)
{
	static const char *const k_procs[] = {
		"AppStore",
		"accountsd",
		"appstored",
		"amsaccountsd",
		"amsengagementd",
		"storekitd",
		"jetpackassetd",
		"itunesstored",
	};
	if (proc == NULL || proc[0] == '\0') {
		return false;
	}
	for (size_t i = 0u; i < sizeof(k_procs) / sizeof(k_procs[0]); i++) {
		if (strcmp(proc, k_procs[i]) == 0) {
			return true;
		}
	}
	return false;
}

static inline RW_COMPAT_UNUSED bool
rw_sync_http_allow_nsurlsession(bool is_main_thread)
{
	return !is_main_thread;
}

static inline RW_COMPAT_UNUSED int64_t
rw_sync_http_loopback_timeout_ms(int64_t requested_sec, bool is_main_thread)
{
	if (requested_sec <= 0LL) {
		return 0LL;
	}
	if (is_main_thread) {
		return 250LL;
	}
	if (requested_sec > 15LL) {
		requested_sec = 15LL;
	}
	return requested_sec * 1000LL;
}

#ifdef __cplusplus
}
#endif
