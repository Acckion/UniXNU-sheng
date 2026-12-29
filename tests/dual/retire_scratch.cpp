// SPDX-License-Identifier: MIT
// Host check for the five synchronous FFI columns in both retirement paths.
#include "ShengRetireScratch.h"
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <cstdio>
#include <new>

static unsigned allocations;
void *operator new(std::size_t n) {
    ++allocations;
    if (void *p = std::malloc(n ? n : 1)) return p;
    throw std::bad_alloc();
}
void operator delete(void *p) noexcept { std::free(p); }
void operator delete(void *p, std::size_t) noexcept { std::free(p); }

template <template <class> class Column>
static unsigned batch(std::size_t n) {
    const auto before = allocations;
    Column<uint64_t> ids(n);
    Column<uint32_t> gens(n), reusable(n, 0u);
    Column<uint16_t> kinds(n), flags(n);
    for (std::size_t i = 0; i < n; ++i) {
        ids[i] = 1234u + i;
        gens[i] = 5000u + i;
        kinds[i] = (uint16_t)(i & 1);
        flags[i] = (uint16_t)(i & 3);
    }
    // The callee can leave entries untouched. A non-success status or a
    // stale generation still takes the plug-in's original failure path.
    for (std::size_t i = 0; i < n; ++i) {
        assert(reusable.data()[i] == 0u);
        if (i & 1) reusable.data()[i] = 1;
        assert(ids.data()[i] == 1234u + i && gens.data()[i] == 5000u + i);
        assert(kinds.data()[i] == (i & 1) && flags.data()[i] == (i & 3));
        assert(reusable[i] == (i & 1));
    }
    return allocations - before;
}
template <class T> using OldColumn = std::vector<T>;
int main() {
    for (unsigned n : {1u, 2u, 16u, 63u, 64u, 65u, 127u, 1024u}) {
        assert(batch<OldColumn>(n) == 5);
        assert(batch<ShengRetireColumn>(n) == (n > 64 ? 5 : 0));
    }
    assert(batch<ShengRetireColumn>(0) == 0);
    puts("PASS five retirement columns: 5 to 0 heap allocations up to 64, 5 above 64");
}
