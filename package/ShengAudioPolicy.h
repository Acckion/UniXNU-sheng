// SPDX-License-Identifier: MIT
#pragma once
#include "ShengTabletDefault.h"

// RF01L captured product 196 twice. Its input-processing exclusion leaves
// J98 with no webcam multi-mic list. Only select the local VirtualAudio
// routing defaults. Keep the J820AP audio graph, DSP, gain and privacy policy.
static const char rf_audio_plist[] =
    "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
    "<!-- sheng RF01N VirtualAudio route 8010, v1 -->\n"
    "<plist version=\"1.0\"><dict><key>ProductIDOverride</key><integer>8010</integer></dict></plist>\n";

static void rf_audio_policy(proc_t p, uint64_t scratch, uint32_t report[3])
{
    const int profile = sheng_tablet_profile();
    if (profile == SHENG_PREFS_NONE) return;
    const int undo = profile == SHENG_PREFS_UNDO_AUDIO;
    DTEntry node = NULL;
    const void *data = NULL;
    unsigned len = 0;
    const uint32_t expected = 2029;
    if (SecureDTLookupEntry(NULL, "/product/audio", &node) != kSuccess ||
        SecureDTGetProperty(node, "acoustic-id", &data, &len) != kSuccess ||
        !data || len != sizeof expected || memcmp(data, &expected, len)) return;

    uint32_t state = RF_PREF_FAILED;
    int err = rf_tablet_default(p, scratch,
        "/private/var/mobile/Library/Preferences/com.apple.audio.virtualaudio.plist",
        "/private/var/mobile/Library/Preferences/.sheng-audio-rf01n.tmp",
        501, rf_audio_plist, sizeof(rf_audio_plist) - 1, undo, &state);
    report[1] = (uint32_t)err;
    report[2] = state;
    __atomic_store_n(&report[0], undo ? 2u : 1u, __ATOMIC_RELEASE);
    policy_step(undo ? "RF01N audio remove" : "RF01N audio default", err);
}
