// SPDX-License-Identifier: MIT
// Called once with the Data volume available, before launchd starts.
// Only a board with no Dynamic Island should request this display default.
#pragma once

// Retain the exact first shipped bytes for compatibility with the saved rollback.
static const char rf_tablet_plist[] =
    "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
    "<!-- sheng RF01I tablet display default, v1 -->\n"
    "<plist version=\"1.0\"><dict><key>CAEnableMedina</key><false/></dict></plist>\n";

#include "ShengTabletDefault.h"

static void rf_tablet_display(proc_t p, uint64_t scratch, uint32_t report[3])
{
    if (sheng_tablet_profile() != SHENG_PREFS_APPLY) return;
#define RF_DISPLAY_PREF(home, owner) rf_tablet_default(p, scratch, \
    "/private/var/" home "/Library/Preferences/com.apple.coreanimation.plist", \
    "/private/var/" home "/Library/Preferences/.sheng-display-coreanimation.tmp", owner, \
    rf_tablet_plist, sizeof(rf_tablet_plist) - 1, 0, NULL)
    int mobile = RF_DISPLAY_PREF("mobile", 501);
    int root = RF_DISPLAY_PREF("root", 0);
#undef RF_DISPLAY_PREF
    report[1] = (uint32_t)mobile;
    report[2] = (uint32_t)root;
    __atomic_store_n(&report[0], 1u, __ATOMIC_RELEASE);
    policy_step("RF01N display mobile", mobile);
    policy_step("RF01N display root", root);
}
