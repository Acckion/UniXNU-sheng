// SPDX-License-Identifier: MIT
// Count a few fixed platform services during the existing five-second scan.
// A peer is a candidate, not proof of causality. The port can move or close
// before it is translated. No message, address, port name, PID or TID is logged.
#pragma once
#include <stdint.h>

#if defined(XNU_TARGET_OS_IOS) && XNU_TARGET_OS_IOS && \
    defined(__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__) && \
    __ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__ >= 270000 && \
    __ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__ < 280000
#define SHENG_USB_CENSUS 1
#else
#define SHENG_USB_CENSUS 0
#endif

#if SHENG_USB_CENSUS
enum { SHENG_USB_TASKS = 3, SHENG_USB_JOBS = 24, SHENG_USB_SENDS = 8 };
struct sheng_usb_sample {
    uint32_t lead_switch, hints, targets;
    uint8_t present, seen, busy, lead, lead_peer, waiting, sent, dropped;
    int receiver[SHENG_USB_SENDS];
    uint8_t first_send;
};

struct sheng_usb_round {
    struct sheng_usb_sample services[SHENG_USB_TASKS];
    uint32_t seconds, live;
    int pid[SHENG_USB_JOBS];
};

// The first three entries are sampled. The rest are only presence bits for
// classifying receiver candidates from the same process pass.
static int sheng_usb_index(const char *name) {
    static const char *const labels[] = {
        "lockdownd", "configd", "mobileactivationd", "notifyd",
        "securityd", "cfprefsd", "UserEventAgent", "remoted",
        "locationd", "fairplayd", "wifid", "accessoryd",
        "usbdeviced", "usbd", "CommCenter", "identityservicesd",
        "trustd", "mobilegestaltd", "logd", "launchd",
        "containermanagerd", "powerd", "keybagd", "networkd"
    };
    _Static_assert(sizeof(labels) / sizeof(labels[0]) == SHENG_USB_JOBS, "USB system jobs");
    if (!name || !*name) return -1;
    for (int i = 0; i < SHENG_USB_JOBS; ++i) {
        if (labels[i][0] == *name && !strcmp(name, labels[i])) return i;
    }
    if (!strcmp(name, "fairplayd.A2")) return 9;
    return -1;
}

static int sheng_usb_visit(struct sheng_usb_round *round, const char *name, int pid) {
    if (!round || pid <= 0) return -1;
    int role = sheng_usb_index(name);
    if (role < 0) return -1;
    int previous = round->pid[role];
    // A duplicate name may be a different bootstrap domain. Do not ascribe
    // its requests to a particular instance or combine two process samples.
    round->pid[role] = previous && previous != pid ? -1 : pid;
    round->live |= 1u << role;
    if (role >= SHENG_USB_TASKS) return -1;
    if (previous) {
        if (previous != pid) round->services[role].present = 3;
        return -1;
    }
    round->services[role].present = 1;
    return role;
}

static unsigned sheng_usb_receiver(const struct sheng_usb_round *round, int receiver) {
    if (receiver <= 0) return 31;
    for (int i = 0; i < SHENG_USB_JOBS; ++i) {
        if (round->pid[i] == receiver) return (unsigned)i + 1;
    }
    return 30;
}

static void sheng_usb_finish(struct sheng_usb_round *round) {
    for (unsigned i = 0; i < SHENG_USB_TASKS; ++i) {
        struct sheng_usb_sample *s = &round->services[i];
        if (s->present == 3) {
            memset(s, 0, sizeof *s);
            s->present = 3;
            continue;
        }
        for (unsigned j = 0; j < s->sent; ++j) {
            unsigned peer = sheng_usb_receiver(round, s->receiver[j]);
            s->targets |= 1u << (peer - 1);
            if (j == 0 && s->first_send) s->lead_peer = (uint8_t)peer;
        }
        memset(s->receiver, 0, sizeof s->receiver);
    }
    memset(round->pid, 0, sizeof round->pid);
}

static unsigned sheng_usb_rows(const struct sheng_usb_round *round, char rows[][120], unsigned max) {
    if (!round || !round->seconds || max < SHENG_USB_TASKS) return 0;
    for (unsigned i = 0; i < SHENG_USB_TASKS; ++i) {
        const struct sheng_usb_sample *s = &round->services[i];
        snprintf(rows[i], 120, "[usb svc] t=%u job=%u live=%x st=%u n=%u/%u/%u lead=%u/%u/%x wait=%x tx=%u/%u/%x",
                 round->seconds, i + 1, round->live, s->present, s->seen, s->waiting, s->busy,
                 s->lead, s->lead_peer, s->lead_switch, s->hints, s->sent, s->dropped, s->targets);
    }
    return SHENG_USB_TASKS;
}
#endif
