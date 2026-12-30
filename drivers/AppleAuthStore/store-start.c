// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <dispatch/dispatch.h>
#include <os/log.h>
#include <stdlib.h>
#include "compat/AppleAuthStoreCompat.h"

static void finish(ShengStoreResult result) {
    os_log(OS_LOG_DEFAULT,
           "sheng-store L1 done=%{public}u round=%{public}u types=%{public}u",
           (unsigned)result.outcome, result.round, result.matched);
    _Exit(0);
}

int main(void) {
    os_log(OS_LOG_DEFAULT, "sheng-store L1 linked");
    int status = ShengStoreStart(finish);
    if (status != 0) {
        finish((ShengStoreResult){(enum ShengStoreOutcome)status, 0, 0});
        return 0;
    }
    dispatch_main();
}
