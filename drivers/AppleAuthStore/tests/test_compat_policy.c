// SPDX-License-Identifier: MIT
// Store assertions from UniXNU/AppleAuthStore@6721554,
// tests/test_compat_policy.c, lines 351-362, 369, 394-395, 439-444.
#include "../compat/compat_policy.h"
#include <assert.h>

int main(void)
{
	static const char *const k_store[] = {
		"AppStore",
		"accountsd",
		"appstored",
		"amsaccountsd",
		"amsengagementd",
		"storekitd",
		"jetpackassetd",
		"itunesstored",
	};
	for (size_t i = 0u; i < sizeof(k_store) / sizeof(k_store[0]); i++) {
		assert(rw_proc_is_store_proc(k_store[i]));
	}
	assert(!rw_proc_is_store_proc("Passwords"));
	assert(!rw_proc_is_store_proc(NULL));
	assert(!rw_proc_is_store_proc(""));
	assert(!rw_sync_http_allow_nsurlsession(true));
	assert(rw_sync_http_allow_nsurlsession(false));
	assert(rw_sync_http_loopback_timeout_ms(18LL, true) == 250LL);
	assert(rw_sync_http_loopback_timeout_ms(18LL, false) == 15000LL);
	assert(rw_sync_http_loopback_timeout_ms(4LL, false) == 4000LL);
	assert(rw_sync_http_loopback_timeout_ms(0LL, false) == 0LL);
	assert(!rw_proc_is_store_proc("AppStore.app"));
	assert(!rw_proc_is_store_proc("appstore"));
	assert(!rw_proc_is_store_proc("adid"));
	return 0;
}
