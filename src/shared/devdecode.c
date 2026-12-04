/* SPDX-License-Identifier: BSD-2-Clause */
#include "devdecode.h"
#include "le.h"
#include <stdlib.h>
#include <string.h>

static uint64_t bytes(uint64_t hash, const uint8_t *data, unsigned count)
{
    for (unsigned i = 0; i < count; i++)
        hash = (hash ^ data[i]) * UINT64_C(1099511628211);
    return hash;
}

static uint64_t section(uint64_t hash, unsigned id, unsigned count)
{
    uint8_t data[5] = {(uint8_t)id, (uint8_t)count, (uint8_t)(count >> 8),
                      (uint8_t)(count >> 16), (uint8_t)(count >> 24)};
    return bytes(hash, data, sizeof(data));
}

static int pin_compare(const void *a, const void *b) { return memcmp(a, b, 16); }
static int node_compare(const void *a, const void *b) { return memcmp(a, b, 39); }

uint64_t devdecode_binding_profile(const uint8_t *header, const uint8_t *pins,
                                  unsigned npins, const uint8_t *nodes,
                                  unsigned nnodes, const uint8_t *links,
                                  unsigned nlinks, devdecode_profile_t profile)
{
    uint64_t hash = UINT64_C(14695981039346656037);
    /* Package, compiler family, QF and simulation attributes are live. */
    hash = bytes(hash, header + 8, 2);
    hash = bytes(hash, header + 17, 2);
    hash = bytes(hash, header + 21, 4);
    hash = bytes(hash, header + 25, 3);
    hash = bytes(hash, header + 46, 5);
    hash = bytes(hash, header + 61, 6);
    hash = section(hash, 6, npins);
    uint8_t *unordered = malloc((size_t)npins * 16 + (size_t)nnodes * 39 + 1);
    if (!unordered) return 0;
    unsigned count = 0;
    for (unsigned i = 0; i < npins; i++, pins += 16) {
        uint8_t p[16];
        memcpy(p, pins, sizeof(p));
        p[9] = 0; /* reserved byte without a decoder consumer */
        /* TFB is a read-only alias. Older B entries retain a type-fuse
         * operand which neither the fuse decoder nor this model uses. */
        if (profile == DEVDECODE_BINDING_ATF && p[4] == 36) p[11] = 0;
        if (!p[11]) p[10] = p[12] = p[13] = p[14] = p[15] = 0;
        /* The B DIP T-view duplicates its true column. The preceding
         * D-view is the decoder's feedback binding and has the pair. */
        if (profile == DEVDECODE_BINDING_ATF && header[8] == 24 && rd32(header + 21) == 14435 &&
            p[2] == 20 && !p[3] && !p[4] &&
            p[5] == 23 && p[6] == 27 && p[7] == 54 && p[8] == 54) p[8] = 55;
        /* Power/NC rows have no signal or connection consumer. Retain
         * the package role and pin, independently of their compiler IDs. */
        if (profile == DEVDECODE_BINDING_ATF && !p[4] && (p[5] == 2 || p[5] == 3 || p[5] == 19)) {
            p[0] = p[1] = 0;
            memcpy(unordered + count++ * 16, p, 16);
            continue;
        }
        hash = bytes(hash, p, sizeof(p));
    }
    qsort(unordered, count, 16, pin_compare);
    hash = bytes(hash, unordered, count * 16);
    hash = section(hash, 7, nnodes);
    count = 0;
    for (unsigned i = 0; i < nnodes; i++, nodes += 39) {
        uint8_t n[39];
        memcpy(n, nodes, sizeof(n));
        n[26] = 0; /* separately audited legacy width */
        if (!n[27] && n[4] != 14) memset(n + 10, 0, 4);
        if (!n[29]) n[9] = n[18] = n[19] = n[20] = n[21] = 0;
        if (!n[30] && n[4] != 42) memset(n + 22, 0, 4);
        if (n[4] == 14) n[2] = n[3] = n[5] = 0;
        /* Shared preset functions are resolved by array/pin/type. They
         * have no alternatives; preserve all other first-match order. */
        if (profile == DEVDECODE_BINDING_ATF && n[4] == 3) {
            memcpy(unordered + count++ * 39, n, 39);
            continue;
        }
        hash = bytes(hash, n, sizeof(n));
    }
    qsort(unordered, count, 39, node_compare);
    hash = bytes(hash, unordered, count * 39);
    free(unordered);
    hash = section(hash, 10, nlinks);
    for (unsigned i = 0; i < nlinks; i++, links += 13) {
        uint8_t c[13];
        memcpy(c, links, sizeof(c));
        c[6] = 0;
        hash = bytes(hash, c, sizeof(c));
    }
    return hash;
}

uint64_t devdecode_binding(const uint8_t *header, const uint8_t *pins,
                          unsigned npins, const uint8_t *nodes,
                          unsigned nnodes, const uint8_t *links,
                          unsigned nlinks)
{
    return devdecode_binding_profile(header, pins, npins, nodes, nnodes,
                                    links, nlinks, DEVDECODE_BINDING_ATF);
}
