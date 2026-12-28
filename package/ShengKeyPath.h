// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
// This board builds for several Apple platforms. Only restore the primary
// Consumer report owner on the iPadOS 27 profile.
#if defined(XNU_TARGET_OS_IOS) && XNU_TARGET_OS_IOS && !(defined(XNU_TARGET_OS_OSX) && XNU_TARGET_OS_OSX) && \
    defined(__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__) && \
    __ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__ >= 270000 && __ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__ < 280000
#define SHENG_TABLET_KEY_PATH 1
#else
#define SHENG_TABLET_KEY_PATH 0
#endif

#if SHENG_TABLET_KEY_PATH
enum : unsigned {
    ShengKeyCombined = 1, ShengKeyDown, ShengKeyUp, ShengKeySentDown, ShengKeySentUp,
    ShengKeyHidOK, ShengKeyHidFailed, ShengKeyBlank, ShengKeyVisible, ShengKeyActivity
};

// The observer never blocks a key, display or input worker. A busy reader
// skips the sample and a busy writer increments the missed observation count.
struct ShengKeyHistory {
    enum : unsigned { Capacity = 16 };
    struct Entry { unsigned ms, code; } rows[Capacity];
    unsigned busy, total, missed, next, used;

    void record(unsigned code, unsigned ms) {
        if (__atomic_exchange_n(&busy, 1u, __ATOMIC_ACQUIRE)) {
            __atomic_add_fetch(&missed, 1u, __ATOMIC_RELAXED);
            return;
        }
        rows[next] = {ms, code};
        next = (next + 1) % Capacity;
        if (used < Capacity) ++used;
        ++total;
        __atomic_store_n(&busy, 0u, __ATOMIC_RELEASE);
    }

    unsigned copy(unsigned *out, unsigned cap) {
        if (!out || cap < 2 + 2*Capacity || __atomic_exchange_n(&busy, 1u, __ATOMIC_ACQUIRE)) return 0;
        const unsigned n = used;
        out[0] = total;
        out[1] = __atomic_load_n(&missed, __ATOMIC_RELAXED);
        for (unsigned i = 0; i < n; ++i) {
            const Entry &e = rows[(next + Capacity - n + i) % Capacity];
            out[2+2*i] = e.ms;
            out[3+2*i] = e.code;
        }
        __atomic_store_n(&busy, 0u, __ATOMIC_RELEASE);
        return n;
    }
};
extern "C" bool sheng_display_key_wake_eligible(void);
extern "C" void sheng_request_key_activity(void);
extern "C" void sheng_key_path_record(unsigned code);
extern "C" unsigned sheng_key_path_read(unsigned *out, unsigned cap);
#endif
