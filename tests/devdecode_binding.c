/* SPDX-License-Identifier: BSD-2-Clause */
#include "devdecode.h"
#include "le.h"
#include <stdio.h>
#include <string.h>

#define CHECK(x) do { if (!(x)) { \
    fprintf(stderr, "line %d: %s\n", __LINE__, #x); return 1; \
} } while (0)

static uint64_t binding(const uint8_t *h, const uint8_t *p,
                        const uint8_t *n, devdecode_profile_t profile)
{
    return devdecode_binding_profile(h, p, 2, n, 2, NULL, 0, profile);
}

int main(void)
{
    uint8_t h[152] = {0}, p[32] = {0}, q[32], n[78] = {0}, m[78];
    h[8] = 24;
    wr32(h + 21, 14435);
    p[4] = 36; p[11] = 1; p[12] = 100;
    memcpy(q, p, sizeof(q)); q[11] = 0;
    CHECK(binding(h, p, n, DEVDECODE_BINDING_ATF) == binding(h, q, n, DEVDECODE_BINDING_ATF));
    CHECK(binding(h, p, n, DEVDECODE_BINDING_COMMON) != binding(h, q, n, DEVDECODE_BINDING_COMMON));

    memset(p, 0, sizeof(p));
    p[2] = 20; p[5] = 23; p[6] = 27; p[7] = p[8] = 54;
    memcpy(q, p, sizeof(q)); q[8] = 55;
    CHECK(binding(h, p, n, DEVDECODE_BINDING_ATF) == binding(h, q, n, DEVDECODE_BINDING_ATF));
    CHECK(binding(h, p, n, DEVDECODE_BINDING_COMMON) != binding(h, q, n, DEVDECODE_BINDING_COMMON));

    memset(p, 0, sizeof(p));
    p[0] = 1; p[2] = 12; p[5] = 2;
    p[16] = 2; p[18] = 24; p[21] = 3;
    memcpy(q, p + 16, 16); memcpy(q + 16, p, 16);
    q[0] = 3;
    CHECK(binding(h, p, n, DEVDECODE_BINDING_ATF) == binding(h, q, n, DEVDECODE_BINDING_ATF));
    CHECK(binding(h, p, n, DEVDECODE_BINDING_COMMON) != binding(h, q, n, DEVDECODE_BINDING_COMMON));

    n[0] = 1; n[2] = 23; n[4] = 3;
    n[39] = 2; n[41] = 22; n[43] = 3;
    memcpy(m, n + 39, 39); memcpy(m + 39, n, 39);
    CHECK(binding(h, p, n, DEVDECODE_BINDING_ATF) == binding(h, p, m, DEVDECODE_BINDING_ATF));
    CHECK(binding(h, p, n, DEVDECODE_BINDING_COMMON) != binding(h, p, m, DEVDECODE_BINDING_COMMON));

    for (int profile = DEVDECODE_BINDING_COMMON; profile <= DEVDECODE_BINDING_ATF; profile++) {
        memcpy(m, n, sizeof(m)); m[26] = 84;
        CHECK(binding(h, p, n, profile) == binding(h, p, m, profile));
        memcpy(q, p, sizeof(q)); q[5] = 0; q[7] = 6; q[8] = 7;
        CHECK(binding(h, p, n, profile) != binding(h, q, n, profile));
        memcpy(m, n, sizeof(m)); m[4] = 42;
        uint64_t before = binding(h, p, m, profile);
        m[22] = 10;
        CHECK(before != binding(h, p, m, profile));
    }
    CHECK(devdecode_binding(h, p, 2, n, 2, NULL, 0) ==
          binding(h, p, n, DEVDECODE_BINDING_ATF));
    puts("decoder binding profiles: passed");
    return 0;
}
