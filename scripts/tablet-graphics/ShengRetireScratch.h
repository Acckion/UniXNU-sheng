// SPDX-License-Identifier: MIT
#pragma once
#include <cstddef>
#include <vector>

// Per call, per thread. In particular no scratch array outlives the synchronous
// FFI call or is shared across Metal devices. Keep the old large-batch storage.
template <class T>
class ShengRetireColumn {
    static constexpr std::size_t kSlots = 64;
    T local_[kSlots];
    std::vector<T> large_;
public:
    explicit ShengRetireColumn(std::size_t n) : large_(n > kSlots ? n : 0) {}
    ShengRetireColumn(std::size_t n, T value) : ShengRetireColumn(n) {
        T *out = data();
        for (std::size_t i = 0; i < n; ++i) out[i] = value;
    }
    ShengRetireColumn(const ShengRetireColumn &) = delete;
    ShengRetireColumn &operator=(const ShengRetireColumn &) = delete;
    T *data() { return large_.empty() ? local_ : large_.data(); }
    T &operator[](std::size_t i) { return data()[i]; }
};
