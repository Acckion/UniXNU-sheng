// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

// This is the sheng native-service ABI, not the full phone ABI.
enum ShengStoreOutcome {
    SHENG_HAS_STOREFRONT = 0, SHENG_WAIT_NETWORK, SHENG_WAIT_ACCOUNT_TYPES,
    SHENG_NO_STOREFRONT, SHENG_FRAMEWORK_ERROR, SHENG_BUDGET, SHENG_DISABLED,
    SHENG_WRONG_CONTEXT
};

typedef struct {
    enum ShengStoreOutcome outcome;
    uint32_t round, matched;
} ShengStoreResult;

// Only outcome and a five-bit type-presence mask cross the library boundary.
__attribute__((visibility("default")))
int ShengStoreStart(void (*finish)(ShengStoreResult));

#ifdef __cplusplus
}
#endif
