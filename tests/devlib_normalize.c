/* Synthetic device records: no installed device library is needed. */
#include "devlib.h"
#include <stdio.h>
#include <string.h>

#define IMAGE_SIZE 512
#define CHECK(condition) do { \
    if (!(condition)) { \
        fprintf(stderr, "line %d: %s\n", __LINE__, #condition); \
        return 1; \
    } \
} while (0)

static int read_image(const uint8_t *input, size_t size, const char *device,
                      int raw, uint8_t *output)
{
    uint8_t entry[DL_ENTRY_SIZE] = { 0 };
    memcpy(entry, device, strlen(device));
    FILE *fp = tmpfile();
    CHECK(fp != NULL);
    CHECK(fwrite(input, 1, size, fp) == size);
    rewind(fp);
    size_t got = raw ? dl_read_image(fp, output, size)
                     : dl_read_device_image(fp, entry, output, size);
    fclose(fp);
    CHECK(got == size);
    return 0;
}

static void section(uint8_t *image, unsigned id, unsigned count,
                    unsigned width, unsigned offset)
{
    uint8_t *h = image + id * DL_SECTION_HEADER_SIZE;
    wr16(h + 4, count);
    wr16(h + 6, width);
    wr32(h + 8, offset);
}

static int check_pal20ra10_startup(void)
{
    uint8_t input[IMAGE_SIZE] = {0}, expected[IMAGE_SIZE], fixed[IMAGE_SIZE];
    section(input, 3, 1, 152, 260);
    wr16(input + 268, 24);
    wr32(input + 281, 3210);
    memcpy(expected, input, sizeof(input));
    expected[260 + 0x31] = 1;
    CHECK(read_image(input, sizeof(input), "p20ra10", 0, fixed) == 0);
    CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
    CHECK(read_image(expected, sizeof(input), "P20RA10", 0, fixed) == 0);
    CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "p20ra10", 1, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "p20r8", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    memset(fixed, 0xa5, sizeof(fixed));
    CHECK(read_image(input, 411, "p20ra10", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, 411) == 0);
    for (unsigned i = 411; i < sizeof(fixed); i++) CHECK(fixed[i] == 0xa5);
    input[260 + 0x31] = 2;
    CHECK(read_image(input, sizeof(input), "p20ra10", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    return 0;
}

static int check_pal20rp_startup(void)
{
    uint8_t input[IMAGE_SIZE] = {0}, fixed[IMAGE_SIZE], expected[IMAGE_SIZE];
    section(input, 3, 1, 152, 260);
    wr16(input + 268, 24);
    wr32(input + 281, 3290);
    memcpy(expected, input, sizeof(input));
    expected[307] = 2;
    expected[309] = 1;
    CHECK(read_image(input, sizeof(input), "p20rp8a", 0, fixed) == 0);
    CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
    CHECK(read_image(expected, sizeof(input), "P20RP8A", 0, fixed) == 0);
    CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "p20rp8a", 1, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "p20rp8", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    memset(fixed, 0xa5, sizeof(fixed));
    CHECK(read_image(input, 411, "p20rp8a", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, 411) == 0);
    for (unsigned i = 411; i < sizeof(fixed); i++) CHECK(fixed[i] == 0xa5);
    /* Explicit simulation settings must survive; so must other layouts. */
    input[307] = 1;
    input[309] = 2;
    CHECK(read_image(input, sizeof(input), "p20rp8a", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    input[307] = input[309] = 0;
    wr32(input + 281, 2568);
    CHECK(read_image(input, sizeof(input), "p20rp8a", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    return 0;
}

static int check_pal20xrp_startup(void)
{
    static const char *names[] = {
        "p20xrp4", "p20xrp4lcc", "p20xrp6", "p20xrp6lcc",
        "p20xrp8", "p20xrp8lcc", "p20xrp10", "p20xrp10lcc"
    };
    uint8_t input[IMAGE_SIZE], expected[IMAGE_SIZE], fixed[IMAGE_SIZE];
    for (unsigned i = 0; i < sizeof(names) / sizeof(names[0]); i++) {
        memset(input, 0, sizeof(input));
        section(input, 3, 1, 152, 260);
        wr16(input + 268, i % 2 ? 28 : 24);
        wr32(input + 281, 3450 - 80 * (i / 2));
        memcpy(expected, input, sizeof(input));
        expected[307] = 2;
        expected[309] = 1;
        CHECK(read_image(input, sizeof(input), names[i], 0, fixed) == 0);
        CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
        CHECK(read_image(expected, sizeof(input), names[i], 0, fixed) == 0);
        CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
        CHECK(read_image(input, sizeof(input), names[i], 1, fixed) == 0);
        CHECK(memcmp(input, fixed, sizeof(input)) == 0);
        /* Each explicit attribute survives independently. */
        input[307] = 1;
        expected[307] = 1;
        CHECK(read_image(input, sizeof(input), names[i], 0, fixed) == 0);
        CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
        input[307] = 0;
        input[309] = 2;
        expected[307] = 2;
        expected[309] = 2;
        CHECK(read_image(input, sizeof(input), names[i], 0, fixed) == 0);
        CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
        input[307] = 1;
        CHECK(read_image(input, sizeof(input), names[i], 0, fixed) == 0);
        CHECK(memcmp(input, fixed, sizeof(input)) == 0);
        input[307] = input[309] = 0;
        /* A different family, package or fuse map is not repaired. */
        input[277] = 1;
        CHECK(read_image(input, sizeof(input), names[i], 0, fixed) == 0);
        CHECK(memcmp(input, fixed, sizeof(input)) == 0);
        input[277] = 0;
        wr16(input + 268, 20);
        CHECK(read_image(input, sizeof(input), names[i], 0, fixed) == 0);
        CHECK(memcmp(input, fixed, sizeof(input)) == 0);
        wr16(input + 268, i % 2 ? 28 : 24);
        wr32(input + 281, 3211);
        CHECK(read_image(input, sizeof(input), names[i], 0, fixed) == 0);
        CHECK(memcmp(input, fixed, sizeof(input)) == 0);
        wr32(input + 281, 3450 - 80 * (i / 2));
        CHECK(read_image(input, sizeof(input), "p20xrp4other", 0, fixed) == 0);
        CHECK(memcmp(input, fixed, sizeof(input)) == 0);
        memset(fixed, 0xa5, sizeof(fixed));
        CHECK(read_image(input, 411, names[i], 0, fixed) == 0);
        CHECK(memcmp(input, fixed, 411) == 0);
        for (unsigned j = 411; j < sizeof(fixed); j++) CHECK(fixed[j] == 0xa5);
    }
    return 0;
}

static int check_mlcc_ground(void)
{
    uint8_t input[IMAGE_SIZE] = {0}, expected[IMAGE_SIZE], fixed[IMAGE_SIZE];
    section(input, 3, 1, 152, 260);
    section(input, 6, 2, 16, 412);
    input[262] = 14; input[263] = 28;
    wr16(input + 268, 28); wr32(input + 281, 720);
    wr16(input + 414, 15); input[417] = 2;
    wr16(input + 430, 28); input[433] = 3;
    memcpy(expected, input, sizeof(input)); expected[262] = 15;
    CHECK(read_image(input, sizeof(input), "p18l4mlcc", 0, fixed) == 0);
    CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
    CHECK(read_image(expected, sizeof(input), "P18L4MLCC", 0, fixed) == 0);
    CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "p18l4mlcc", 1, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "p18l4lcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    memset(fixed, 0xa5, sizeof(fixed));
    CHECK(read_image(input, 443, "p18l4mlcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, 443) == 0);
    for (unsigned i = 443; i < sizeof(fixed); i++) CHECK(fixed[i] == 0xa5);
    input[417] = 0;
    CHECK(read_image(input, sizeof(input), "p18l4mlcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    input[417] = 2; wr32(input + 281, 719);
    CHECK(read_image(input, sizeof(input), "p18l4mlcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    return 0;
}

static int check_pal20l10_mlcc_ground(void)
{
    uint8_t input[IMAGE_SIZE] = {0}, expected[IMAGE_SIZE], fixed[IMAGE_SIZE];
    section(input, 3, 1, 152, 260);
    section(input, 6, 4, 16, 412);
    input[262] = 14; input[263] = 28;
    wr16(input + 268, 28); wr32(input + 281, 1600);
    wr16(input + 414, 14); input[417] = 2;
    wr16(input + 430, 28); input[433] = 3;
    wr16(input + 446, 14); input[451] = 36; input[452] = 37;
    wr16(input + 462, 16); input[467] = 38; input[468] = 39;
    memcpy(expected, input, sizeof(input));
    expected[262] = 15; wr16(expected + 414, 15);
    CHECK(read_image(input, sizeof(input), "p20l10mlcc", 0, fixed) == 0);
    CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
    CHECK(read_image(expected, sizeof(input), "P20L10MLCC", 0, fixed) == 0);
    CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "p20l10mlcc", 1, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "p20l10lcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    memset(fixed, 0xa5, sizeof(fixed));
    CHECK(read_image(input, 475, "p20l10mlcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, 475) == 0);
    for (unsigned i = 475; i < sizeof(fixed); i++) CHECK(fixed[i] == 0xa5);
    const unsigned offsets[] = {262, 263, 268, 277, 281, 414, 417, 430, 451, 468};
    for (unsigned i = 0; i < sizeof(offsets) / sizeof(offsets[0]); i++) {
        input[offsets[i]] ^= 1;
        CHECK(read_image(input, sizeof(input), "p20l10mlcc", 0, fixed) == 0);
        CHECK(memcmp(input, fixed, sizeof(input)) == 0);
        input[offsets[i]] ^= 1;
    }
    section(input, 6, 5, 16, 412);
    wr16(input + 478, 27); input[481] = 3;
    CHECK(read_image(input, sizeof(input), "p20l10mlcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    return 0;
}

static int check_pal20l2_mlcc_output(void)
{
    uint8_t input[IMAGE_SIZE] = {0}, expected[IMAGE_SIZE], fixed[IMAGE_SIZE];
    section(input, 3, 1, 152, 260);
    section(input, 7, 2, 39, 412);
    wr16(input + 268, 28);
    wr32(input + 281, 640);
    uint8_t *a = input + 412, *o = input + 451;
    wr16(a, 2); wr16(o, 2);
    wr16(a + 2, 21); wr16(o + 2, 21);
    a[4] = 14; a[27] = 40;
    wr32(a + 10, 320); wr16(a + 31, 8);
    memcpy(expected, input, sizeof(input));
    wr16(expected + 414, 22); wr16(expected + 453, 22);
    CHECK(read_image(input, sizeof(input), "p20l2mlcc", 0, fixed) == 0);
    CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
    CHECK(read_image(expected, sizeof(input), "P20L2MLCC", 0, fixed) == 0);
    CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "p20l2mlcc", 1, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "p20l2lcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    memset(fixed, 0xa5, sizeof(fixed));
    CHECK(read_image(input, 489, "p20l2mlcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, 489) == 0);
    for (unsigned i = 489; i < sizeof(fixed); i++) CHECK(fixed[i] == 0xa5);
    a[27] = 39;
    CHECK(read_image(input, sizeof(input), "p20l2mlcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    a[27] = 40;
    wr32(input + 281, 641);
    CHECK(read_image(input, sizeof(input), "p20l2mlcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    return 0;
}

static int check_pal24_power_pins(void)
{
    uint8_t input[IMAGE_SIZE] = {0}, expected[IMAGE_SIZE], fixed[IMAGE_SIZE];
    section(input, 3, 1, 152, 260);
    section(input, 6, 2, 16, 412);
    input[262] = 7; input[263] = 21;
    wr16(input + 268, 28);
    wr32(input + 281, 3840);
    wr16(input + 414, 7); input[417] = 2;
    wr16(input + 430, 21); input[433] = 3;
    memcpy(expected, input, sizeof(input));
    expected[262] = 21; expected[263] = 7;
    wr16(expected + 414, 21); wr16(expected + 430, 7);
    const char *names[] = {"p24l10", "p24r10"};
    for (unsigned n = 0; n < 2; n++) {
        CHECK(read_image(input, sizeof(input), names[n], 0, fixed) == 0);
        CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
        CHECK(read_image(expected, sizeof(input), names[n], 0, fixed) == 0);
        CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
        CHECK(read_image(input, sizeof(input), names[n], 1, fixed) == 0);
        CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    }
    CHECK(read_image(input, sizeof(input), "P24R10", 0, fixed) == 0);
    CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "p24r4", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    memset(fixed, 0xa5, sizeof(fixed));
    CHECK(read_image(input, 443, "p24r10", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, 443) == 0);
    for (unsigned i = 443; i < sizeof(fixed); i++) CHECK(fixed[i] == 0xa5);
    input[433] = 0;
    CHECK(read_image(input, sizeof(input), "p24r10", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    input[433] = 3;
    wr32(input + 281, 3841);
    CHECK(read_image(input, sizeof(input), "p24r10", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    return 0;
}

static int check_pal20g10_clock_connections(void)
{
    uint8_t input[IMAGE_SIZE] = {0}, expected[IMAGE_SIZE], fixed[IMAGE_SIZE];
    section(input, 3, 1, 152, 260);
    section(input, 7, 1, 39, 412);
    section(input, 10, 1, 13, 451);
    wr16(input + 268, 28);
    wr32(input + 281, 3990);
    uint8_t *node = input + 412, *link = input + 451;
    node[4] = 1; node[5] = 7; node[27] = 3;
    wr16(link + 5, 1); wr16(link + 7, 1);
    const char *names[] = {"p20g10lcc", "p20g10slcc", "p20g10mlcc"};
    const unsigned pins[3][10] = {{27,26,25,24,23,21,20,19,18,17},
                                 {27,26,25,24,23,22,21,20,18,17},
                                 {27,26,24,23,22,21,20,19,17,16}};
    for (unsigned package = 0; package < 3; package++) {
        for (unsigned cell = 0; cell < 10; cell++) {
            wr16(node, 3*cell + 1); wr16(node + 2, pins[package][cell]);
            wr32(node + 10, 3960 + 3*cell);
            wr16(link, 3*cell + 2); wr16(link + 2, pins[package][cell]);
            memcpy(expected, input, sizeof(input));
            wr16(expected + 451, 3*cell + 1);
            CHECK(read_image(input, sizeof(input), names[package], 0, fixed) == 0);
            CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
            CHECK(read_image(expected, sizeof(input), names[package], 0, fixed) == 0);
            CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
            CHECK(read_image(input, sizeof(input), names[package], 1, fixed) == 0);
            CHECK(memcmp(input, fixed, sizeof(input)) == 0);
            CHECK(read_image(input, sizeof(input), "p20g10", 0, fixed) == 0);
            CHECK(memcmp(input, fixed, sizeof(input)) == 0);
        }
    }
    /* Do not repair unrelated geometry, endpoints or configuration fields. */
    const unsigned offsets[] = {268, 277, 281, 412, 414, 416, 417, 422, 439,
                                451, 453, 456, 458, 460, 461, 462};
    for (unsigned i = 0; i < sizeof(offsets) / sizeof(offsets[0]); i++) {
        input[offsets[i]] ^= 0x20;
        CHECK(read_image(input, sizeof(input), "p20g10mlcc", 0, fixed) == 0);
        CHECK(memcmp(input, fixed, sizeof(input)) == 0);
        input[offsets[i]] ^= 0x20;
    }
    memset(fixed, 0xa5, sizeof(fixed));
    CHECK(read_image(input, 463, "p20g10mlcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, 463) == 0);
    for (unsigned i = 463; i < sizeof(fixed); i++) CHECK(fixed[i] == 0xa5);
    return 0;
}

static int check_pal19_input_connection(void)
{
    uint8_t input[IMAGE_SIZE] = {0}, expected[IMAGE_SIZE], fixed[IMAGE_SIZE];
    section(input, 3, 1, 152, 260);
    section(input, 10, 1, 13, 412);
    wr16(input + 268, 28);
    wr32(input + 281, 2443);
    wr16(input + 412, 2);
    wr16(input + 414, 2);
    wr16(input + 421, 0x100);
    for (unsigned type = 0x17; type <= 0x18; type++) {
        input[417] = (uint8_t)type;
        memcpy(expected, input, sizeof(input));
        wr16(expected + 414, 3);
        CHECK(read_image(input, sizeof(input), "p19l8rlcc", 0, fixed) == 0);
        CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
        CHECK(read_image(expected, sizeof(input), "P19L8RLCC", 0, fixed) == 0);
        CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
        CHECK(read_image(input, sizeof(input), "p19l8rlcc", 1, fixed) == 0);
        CHECK(memcmp(input, fixed, sizeof(input)) == 0);
        CHECK(read_image(input, sizeof(input), "p19l8r", 0, fixed) == 0);
        CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    }
    /* Truncated connection records and an unrelated geometry stay intact. */
    memset(fixed, 0xa5, sizeof(fixed));
    CHECK(read_image(input, 424, "p19l8rlcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, 424) == 0);
    for (unsigned i = 424; i < sizeof(fixed); i++) CHECK(fixed[i] == 0xa5);
    wr32(input + 281, 2442);
    CHECK(read_image(input, sizeof(input), "p19l8rlcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    return 0;
}

static int check_pal20rp_lcc_feedback(void)
{
    uint8_t input[IMAGE_SIZE] = {0}, expected[IMAGE_SIZE], fixed[IMAGE_SIZE];
    section(input, 3, 1, 152, 260);
    section(input, 6, 2, 16, 412);
    wr16(input + 268, 28);
    wr32(input + 281, 2568);
    for (unsigned registers = 4; registers <= 8; registers += 4) {
        const char *name = registers == 4 ? "p20rp4lcc" : "p20rp8lcc";
        for (unsigned i = 0; i < 2; i++) {
            uint8_t *r = input + 412 + 16*i;
            wr16(r + 2, i ? 15 : 16);
            r[5] = registers == 4 ? 7 : 11;
            r[7] = i ? 34 : 30;
            r[8] = r[7]+1;
        }
        memcpy(expected, input, sizeof(input));
        wr16(expected + 414, 19);
        if (registers == 8) wr16(expected + 430, 18);
        CHECK(read_image(input, sizeof(input), name, 0, fixed) == 0);
        CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
        CHECK(read_image(expected, sizeof(input), name, 0, fixed) == 0);
        CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
        CHECK(read_image(input, sizeof(input), name, 1, fixed) == 0);
        CHECK(memcmp(input, fixed, sizeof(input)) == 0);
        CHECK(read_image(input, sizeof(input), "p20rp6lcc", 0, fixed) == 0);
        CHECK(memcmp(input, fixed, sizeof(input)) == 0);
        /* An incomplete section must not yield partially repaired rows. */
        CHECK(read_image(input, 443, name, 0, fixed) == 0);
        CHECK(memcmp(input, fixed, 443) == 0);
    }
    CHECK(read_image(input, sizeof(input), "P20RP8LCC", 0, fixed) == 0);
    CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
    wr32(input + 281, 2567);
    CHECK(read_image(input, sizeof(input), "p20rp8lcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    return 0;
}

static int check_pal20rp8_input_pin(void)
{
    uint8_t input[IMAGE_SIZE] = {0}, expected[IMAGE_SIZE], fixed[IMAGE_SIZE];
    section(input, 3, 1, 152, 260);
    section(input, 6, 1, 16, 412);
    wr16(input + 268, 28);
    wr32(input + 281, 3290);
    input[260 + 47] = 2;
    input[260 + 49] = 1;
    wr16(input + 414, 8);
    input[419] = 20;
    input[420] = 21;
    memcpy(expected, input, sizeof(input));
    wr16(expected + 414, 9);
    CHECK(read_image(input, sizeof(input), "p20rp8alcc", 0, fixed) == 0);
    CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
    CHECK(read_image(expected, sizeof(input), "P20RP8ALCC", 0, fixed) == 0);
    CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "p20rp8alcc", 1, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "p20rp8lcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, 427, "p20rp8alcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, 427) == 0);
    input[417] = 19; /* NC record, not the malformed dedicated input. */
    CHECK(read_image(input, sizeof(input), "p20rp8alcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    input[417] = 0;
    wr32(input + 281, 3291);
    CHECK(read_image(input, sizeof(input), "p20rp8alcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    return 0;
}

static int check_pal18_feedback(void)
{
    static const uint32_t stale[] = {5817, 5819, 5821, 5823, 5825, 5827, 5827, 5827};
    static const uint32_t selected[] = {2665, 2667, 2669, 2671, 2673, 2675, 2677, 2679};
    uint8_t input[IMAGE_SIZE] = {0}, expected[IMAGE_SIZE], fixed[IMAGE_SIZE];
    section(input, 3, 1, 152, 260);
    section(input, 6, 1, 16, 412);
    section(input, 7, 2, 39, 428);
    wr32(input + 260 + 0x15, 2752);
    uint8_t *p = input + 412;
    p[5] = 7; p[10] = p[11] = 1;
    for (unsigned cell = 0; cell < 8; cell++) {
        wr16(p + 2, 19 - cell);
        wr32(p + 12, stale[cell]);
        for (unsigned polarity = 0; polarity < 2; polarity++) {
            uint8_t *n = input + 428 + polarity * 39;
            wr16(n + 2, 19 - cell);
            n[5] = 6 + polarity;
            wr16(n + 7, 2 + polarity);
            wr32(n + 10, selected[cell] - 1);
            n[27] = 2;
        }
        memcpy(expected, input, sizeof(input));
        wr32(expected + 424, selected[cell]);
        CHECK(read_image(input, sizeof(input), "p18v8", 0, fixed) == 0);
        CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
        CHECK(read_image(expected, sizeof(input), "P18V8", 0, fixed) == 0);
        CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
        CHECK(read_image(input, sizeof(input), "p18v8", 1, fixed) == 0);
        CHECK(memcmp(input, fixed, sizeof(input)) == 0);
        CHECK(read_image(input, sizeof(input), "p18cv8", 0, fixed) == 0);
        CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    }
    CHECK(read_image(input, 490, "p18v8", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, 490) == 0);
    /* An unrelated or incomplete macrocell description supplies no S1. */
    input[428 + 27] = input[467 + 27] = 1;
    CHECK(read_image(input, sizeof(input), "p18v8", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    return 0;
}

static int check_peel18_feedback(void)
{
    uint8_t input[IMAGE_SIZE] = { 0 }, fixed[IMAGE_SIZE], again[IMAGE_SIZE];
    section(input, 7, 4, 39, 260);
    for (unsigned i = 0; i < 4; i++) {
        uint8_t *n = input + 260 + 39 * i;
        wr16(n + 2, i < 2 ? 19 : 18);
        n[4] = i < 2 ? 1 : 0;
        n[5] = 6 + i % 2;
        n[6] = i % 2 == 0;
        wr32(n + 10, i < 2 ? 2664 : 2668);
        n[27] = 4;
    }
    CHECK(read_image(input, sizeof(input), "p18cv8", 0, fixed) == 0);
    CHECK(fixed[266] == 0 && fixed[305] == 1);
    CHECK(memcmp(input + 338, fixed + 338, 78) == 0);
    CHECK(read_image(fixed, sizeof(fixed), "P18CV8", 0, again) == 0);
    CHECK(memcmp(fixed, again, sizeof(fixed)) == 0);
    CHECK(read_image(input, sizeof(input), "p18cv8", 1, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "p20cg10", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, 300, "p18cv8", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, 300) == 0);
    return 0;
}

static int check_pal22vp10_feedback(void)
{
    static const uint8_t lcc_outputs[] = {27, 26, 25, 24, 23, 21, 20, 19, 18, 17};
    uint8_t input[IMAGE_SIZE] = {0}, expected[IMAGE_SIZE], fixed[IMAGE_SIZE];
    section(input, 3, 1, 152, 260);
    section(input, 6, 1, 16, 412);
    section(input, 7, 1, 39, 428);
    wr32(input + 281, 5838);
    uint8_t *p = input + 412, *n = input + 428;
    p[4] = 0x22; p[5] = 11; p[10] = p[11] = 1;
    n[4] = 1; n[5] = 7; n[27] = 2;
    for (unsigned package = 0; package < 2; package++) {
        input[268] = package ? 28 : 24;
        const char *name = package ? "p22vp10lcc" : "p22vp10";
        for (unsigned cell = 0; cell < 10; cell++) {
            unsigned pin = package ? lcc_outputs[cell] : 23 - cell;
            wr16(p + 2, pin); wr16(n + 2, pin);
            p[7] = 2 + 4 * cell; p[8] = 3 + 4 * cell;
            wr32(p + 12, 5828 + cell); wr32(n + 10, 5808 + 2 * cell);
            memcpy(expected, input, sizeof(input)); expected[422] = 0;
            CHECK(read_image(input, sizeof(input), name, 0, fixed) == 0);
            CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
            CHECK(read_image(expected, sizeof(input), name, 0, fixed) == 0);
            CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
            CHECK(read_image(input, sizeof(input), name, 1, fixed) == 0);
            CHECK(memcmp(input, fixed, sizeof(input)) == 0);
            CHECK(read_image(input, sizeof(input), "p22cv10lcc", 0, fixed) == 0);
            CHECK(memcmp(input, fixed, sizeof(input)) == 0);
            CHECK(read_image(input, sizeof(input), package ? "p22vp10" : "p22vp10lcc", 0, fixed) == 0);
            CHECK(memcmp(input, fixed, sizeof(input)) == 0);
            input[269] = 1;
            CHECK(read_image(input, sizeof(input), name, 0, fixed) == 0);
            CHECK(memcmp(input, fixed, sizeof(input)) == 0);
            input[269] = 0;
            wr16(p + 2, pin - 1); wr16(n + 2, pin - 1);
            CHECK(read_image(input, sizeof(input), name, 0, fixed) == 0);
            CHECK(memcmp(input, fixed, sizeof(input)) == 0);
            wr16(p + 2, pin); wr16(n + 2, pin);
        }
    }
    /* No matching register geometry supplies an authoritative selector. */
    n[27] = 1;
    CHECK(read_image(input, sizeof(input), "p22vp10lcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    n[27] = 2; p[4] = 0x25;
    CHECK(read_image(input, sizeof(input), "p22vp10lcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    p[4] = 0x22; input[268] = 20;
    CHECK(read_image(input, sizeof(input), "p22vp10lcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    input[268] = 28; wr32(input + 281, 5839);
    CHECK(read_image(input, sizeof(input), "p22vp10lcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    return 0;
}

static int check_gal24_enable_capacity(void)
{
    uint8_t input[IMAGE_SIZE] = { 0 }, fixed[IMAGE_SIZE], again[IMAGE_SIZE];
    section(input, 7, 4, 39, 260);
    for (unsigned i = 0; i < 4; i++) {
        uint8_t *n = input + 260 + 39 * i;
        wr16(n, i < 2 ? 19 : 21);
        wr16(n + 2, 19);
        n[4] = i % 2 == 0 ? 14 : i == 1 ? 2 : 1;
        if (i % 2 == 0) {
            wr32(n + 10, 2304);
            wr16(n + 31, 8);
        }
    }
    CHECK(read_image(input, sizeof(input), "g24v10ms", 0, fixed) == 0);
    CHECK(rd16(fixed + 260 + 31) == 1);
    CHECK(rd16(fixed + 260 + 78 + 31) == 8);
    CHECK(read_image(fixed, sizeof(fixed), "g24v10ms", 0, again) == 0);
    CHECK(memcmp(fixed, again, sizeof(fixed)) == 0);
    CHECK(read_image(input, sizeof(input), "g24v10ms", 1, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "g24v10ma", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, 300, "g24v10ms", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, 300) == 0);
    return 0;
}

static int check_gal20x_register_polarity(void)
{
    uint8_t input[IMAGE_SIZE] = { 0 }, fixed[IMAGE_SIZE], again[IMAGE_SIZE];
    section(input, 3, 1, 152, 260);
    wr32(input + 260 + 0x15, 1671);
    const char *devices[] = { "g20xv10i", "g20xv10f", "g20xv10ilcc", "G20XV10FLCC" };
    for (unsigned i = 0; i < sizeof(devices) / sizeof(devices[0]); i++) {
        CHECK(read_image(input, sizeof(input), devices[i], 0, fixed) == 0);
        CHECK(fixed[260 + 0x2f] == 2);
        CHECK(read_image(fixed, sizeof(fixed), devices[i], 0, again) == 0);
        CHECK(memcmp(fixed, again, sizeof(fixed)) == 0);
    }
    CHECK(read_image(input, sizeof(input), "g20xv10i", 1, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "g20v8", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, 400, "g20xv10i", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, 400) == 0);
    input[260 + 0x2f] = 1;
    CHECK(read_image(input, sizeof(input), "g20xv10i", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    return 0;
}

static int check_vp8_enable_pin(void)
{
    uint8_t input[IMAGE_SIZE] = { 0 }, fixed[IMAGE_SIZE], again[IMAGE_SIZE];
    section(input, 6, 1, 16, 260);
    wr16(input + 260, 18);
    wr16(input + 262, 10);
    input[265] = 9;
    section(input, 10, 2, 13, 276);
    wr16(input + 276, 18);
    wr16(input + 278, 11);
    wr16(input + 281, 0x11);
    wr16(input + 289, 18);
    wr16(input + 291, 11);
    wr16(input + 294, 15);
    CHECK(read_image(input, sizeof(input), "g16vp8ms", 0, fixed) == 0);
    CHECK(rd16(fixed + 278) == 10);
    CHECK(rd16(fixed + 291) == 11);
    CHECK(read_image(fixed, sizeof(fixed), "g16vp8ms", 0, again) == 0);
    CHECK(memcmp(fixed, again, sizeof(fixed)) == 0);
    CHECK(read_image(input, sizeof(input), "g16v8ms", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    return 0;
}

static int check_v8h_simple_input(void)
{
    uint8_t input[IMAGE_SIZE] = { 0 }, fixed[IMAGE_SIZE], expected[IMAGE_SIZE];
    section(input, 6, 3, 16, 260);
    wr16(input + 260, 16);
    wr16(input + 262, 20);
    input[267] = 30;
    input[268] = 31;
    input[270] = input[271] = 1;
    wr32(input + 272, 2209);
    memcpy(input + 276, input + 260, 16);
    wr16(input + 278, 12);
    input[280] = 0x18; /* LQ shares the line, columns and selector. */
    input[286] = 0;
    wr16(input + 292, 18);
    wr16(input + 294, 20);
    input[297] = 2; /* The physical ground record stays unchanged. */
    memcpy(expected, input, sizeof(input));
    wr16(expected + 262, 12);

    const char *devices[] = { "g16v8hslcc", "G16V8HSLCC" };
    for (unsigned i = 0; i < sizeof(devices) / sizeof(devices[0]); i++) {
        CHECK(read_image(input, sizeof(input), devices[i], 0, fixed) == 0);
        CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
    }
    CHECK(read_image(expected, sizeof(input), "g16v8hslcc", 0, fixed) == 0);
    CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "g16v8hslcc", 1, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "g16v8hs", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);

    /* A different LQ selector cannot establish the replacement pin. */
    wr32(input + 288, 2208);
    CHECK(read_image(input, sizeof(input), "g16v8hslcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    wr32(input + 288, 2209);
    section(input, 6, 1, 16, 260); /* No LQ record in the section. */
    CHECK(read_image(input, sizeof(input), "g16v8hslcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    section(input, 6, 3, 16, 260);
    CHECK(read_image(input, 280, "g16v8hslcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, 280) == 0);
    return 0;
}

static int check_buried_d_polarity(void)
{
    uint8_t input[IMAGE_SIZE] = { 0 }, fixed[IMAGE_SIZE], again[IMAGE_SIZE];
    section(input, 3, 1, 152, 260);
    input[268] = 24;
    section(input, 7, 2, 39, 412);
    wr16(input + 414, 25);
    input[416] = 1;
    input[417] = 4;
    wr16(input + 453, 23);
    input[455] = 1;
    input[456] = 4;
    CHECK(read_image(input, sizeof(input), "v750", 0, fixed) == 0);
    CHECK(fixed[417] == 2);
    CHECK(fixed[456] == 4);
    CHECK(read_image(fixed, sizeof(fixed), "v750", 0, again) == 0);
    CHECK(memcmp(fixed, again, sizeof(fixed)) == 0);
    CHECK(read_image(input, sizeof(input), "v2500", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    input[416] = 27; /* T data does not invert when Q is complemented. */
    CHECK(read_image(input, sizeof(input), "v750", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    return 0;
}

static int check_pal26_feedback(void)
{
    uint8_t input[IMAGE_SIZE] = { 0 }, fixed[IMAGE_SIZE], again[IMAGE_SIZE];
    section(input, 6, 2, 16, 260);
    wr16(input + 262, 17);
    input[264] = 0x25;
    wr32(input + 272, 7835);
    wr16(input + 278, 17);
    input[280] = 0x22;
    wr32(input + 288, 7845);
    CHECK(read_image(input, sizeof(input), "p26v12", 0, fixed) == 0);
    CHECK(rd32(fixed + 272) == 7845);
    CHECK(read_image(fixed, sizeof(fixed), "p26v12", 0, again) == 0);
    CHECK(memcmp(fixed, again, sizeof(fixed)) == 0);
    CHECK(read_image(input, sizeof(input), "p22v10", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    /* No matching DFB pin means there is no authoritative replacement. */
    wr16(input + 278, 18);
    CHECK(read_image(input, sizeof(input), "p26v12", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    return 0;
}

static int check_5000_latch_selector(void)
{
    uint8_t input[IMAGE_SIZE] = { 0 }, fixed[IMAGE_SIZE], again[IMAGE_SIZE];
    section(input, 6, 3, 16, 260);
    wr16(input + 260, 151);
    wr16(input + 262, 25);
    input[264] = 0x34;
    input[271] = 1;
    wr32(input + 272, 162843);
    memcpy(input + 276, input + 260, 16);
    input[280] = 0x18;
    wr32(input + 288, 162803);
    memcpy(input + 292, input + 260, 16);
    wr16(input + 294, 26);
    CHECK(read_image(input, sizeof(input), "v5000", 0, fixed) == 0);
    CHECK(rd32(fixed + 272) == 162803);
    CHECK(memcmp(fixed + 276, input + 276, 32) == 0);
    CHECK(read_image(fixed, sizeof(fixed), "v5000", 0, again) == 0);
    CHECK(memcmp(fixed, again, sizeof(fixed)) == 0);
    CHECK(read_image(input, sizeof(input), "v2500b", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    return 0;
}

static int check_v8h_plcc_reset(void)
{
    uint8_t input[IMAGE_SIZE] = { 0 }, fixed[IMAGE_SIZE], expected[IMAGE_SIZE];
    section(input, 3, 1, 152, 260);
    input[268] = 28;
    wr32(input + 281, 2226);
    wr16(input + 285, 8);
    input[287] = 8;
    memcpy(expected, input, sizeof(input));
    expected[309] = 1;
    CHECK(read_image(input, sizeof(input), "g16v8hmslcc", 0, fixed) == 0);
    CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
    CHECK(read_image(expected, sizeof(input), "g16v8hmslcc", 0, fixed) == 0);
    CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "g16v8hmslcc", 1, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "g16v8hmalcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    input[309] = 2; /* Preserve a separately configured high state. */
    CHECK(read_image(input, sizeof(input), "g16v8hmslcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    input[309] = 0;
    CHECK(read_image(input, 400, "g16v8hmslcc", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, 400) == 0);
    return 0;
}

static int check_peel_enable(void)
{
    uint8_t input[IMAGE_SIZE] = { 0 }, fixed[IMAGE_SIZE], again[IMAGE_SIZE];
    section(input, 7, 3, 39, 260);
    input[260 + 4] = 2;
    input[299 + 4] = 2;
    input[299 + 34] = 1;
    input[338 + 4] = 1;
    const char *devices[] = { "f18v8z", "f18v8zd", "f18v8zs" };
    for (unsigned i = 0; i < sizeof(devices) / sizeof(devices[0]); i++) {
        CHECK(read_image(input, sizeof(input), devices[i], 0, fixed) == 0);
        CHECK(fixed[260 + 34] == 2);
        CHECK(fixed[299 + 34] == 1);
        CHECK(fixed[338 + 34] == 0);
        CHECK(read_image(fixed, sizeof(fixed), devices[i], 0, again) == 0);
        CHECK(memcmp(fixed, again, sizeof(fixed)) == 0);
    }
    CHECK(read_image(input, sizeof(input), "g16v8", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    return 0;
}

static int check_2500_buried_functions(void)
{
    uint8_t input[640] = { 0 }, fixed[640], again[640];
    section(input, 3, 1, 152, 260);
    section(input, 7, 4, 39, 412);
    input[455] = 1;        /* Valid buried D register. */
    wr16(input + 531, 4);  /* Physical output. */
    const char *devices[] = { "v2500b", "v2500blcc", "v2500c", "v2500clcc",
                              "v2500cppk", "V2500CPPKLCC" };
    for (unsigned i = 0; i < sizeof(devices) / sizeof(devices[0]); i++) {
        unsigned pins = i % 2 ? 44 : 40;
        input[268] = pins;
        wr16(input + 414, pins + 1); /* Unsupported buried combination. */
        wr16(input + 453, pins + 1);
        wr16(input + 492, pins + 25); /* Output-register alias. */
        CHECK(read_image(input, sizeof(input), devices[i], 0, fixed) == 0);
        CHECK(rd16(fixed + 7 * DL_SECTION_HEADER_SIZE + 4) == 3);
        CHECK(memcmp(fixed + 412, input + 451, 3 * 39) == 0);
        CHECK(read_image(fixed, sizeof(fixed), devices[i], 0, again) == 0);
        CHECK(memcmp(fixed, again, sizeof(fixed)) == 0);
        CHECK(read_image(input, sizeof(input), devices[i], 1, fixed) == 0);
        CHECK(memcmp(input, fixed, sizeof(input)) == 0);
        CHECK(read_image(input, sizeof(input), "v2500", 0, fixed) == 0);
        CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    }
    return 0;
}

static void initializer(uint8_t *record, unsigned first, unsigned last,
                        unsigned value)
{
    wr32(record, first);
    wr32(record + 4, last);
    record[8] = (uint8_t)value;
}

static int check_atf750_alias_columns(void)
{
    uint8_t input[640] = { 0 }, fixed[640], again[640];
    section(input, 3, 1, 152, 260);
    input[268] = 24;
    section(input, 7, 2, 39, 412);
    wr16(input + 412, 1);
    wr16(input + 414, 44);
    input[416] = 1;
    input[417] = 2;
    wr16(input + 451, 1);
    wr16(input + 453, 23);
    input[455] = 1;
    input[456] = 7;
    input[457] = 1;
    section(input, 6, 2, 16, 490);
    wr16(input + 492, 23);
    input[495] = 0x17;
    input[496] = 1;
    input[497] = 78;
    input[498] = 79;
    memcpy(input + 506, input + 490, 16);
    wr16(input + 508, 44);
    input[512] = 0;
    CHECK(read_image(input, sizeof(input), "v750cext", 0, fixed) == 0);
    CHECK(fixed[513] == 78 && fixed[514] == 79);
    CHECK(fixed[457] == 0);
    CHECK(memcmp(fixed + 490, input + 490, 16) == 0);
    CHECK(read_image(fixed, sizeof(fixed), "v750cext", 0, again) == 0);
    CHECK(memcmp(fixed, again, sizeof(fixed)) == 0);
    CHECK(read_image(input, sizeof(input), "v750", 0, fixed) == 0);
    CHECK(fixed[457] == 0);
    fixed[457] = input[457];
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    return 0;
}

static int check_atf750_output_feedback(void)
{
    uint8_t input[768] = { 0 }, fixed[768], expected[768], again[768];
    section(input, 3, 1, 152, 260);
    input[268] = 24;
    section(input, 7, 8, 39, 412);
    for (unsigned i = 0; i < 8; i++) {
        uint8_t *n = input + 412 + 39 * i;
        wr16(n + 2, i < 4 ? 23 : 44);
        n[4] = i & 2 ? 0x1b : 1;
        n[5] = i & 1 ? 7 : 6;
        n[6] = i & 1;
    }
    memcpy(expected, input, sizeof(input));
    for (unsigned i = 0; i < 4; i++) {
        expected[412 + 39 * i + 6] = !(i & 1);
    }
    const char *devices[] = { "v750", "v750lcc", "v750b", "v750blcc",
        "v750c", "V750CEXTLCC" };
    for (unsigned i = 0; i < sizeof(devices) / sizeof(devices[0]); i++) {
        CHECK(read_image(input, sizeof(input), devices[i], 0, fixed) == 0);
        CHECK(memcmp(expected, fixed, sizeof(fixed)) == 0);
        CHECK(read_image(fixed, sizeof(fixed), devices[i], 0, again) == 0);
        CHECK(memcmp(fixed, again, sizeof(fixed)) == 0);
    }
    CHECK(read_image(input, sizeof(input), "v2500", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "v750c", 1, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    return 0;
}

static int check_atf750_feedback(void)
{
    uint8_t input[IMAGE_SIZE] = { 0 }, fixed[IMAGE_SIZE], again[IMAGE_SIZE];
    section(input, 6, 2, 16, 260);
    input[264] = 0x24;
    input[271] = 1;
    input[280] = 0x22;
    input[287] = 1;
    const char *devices[] = { "v750c", "v750cext", "v750cextppk", "v750cppk",
        "v750clcc", "v750cextlcc", "v750cextppklcc", "v750cppklcc" };
    for (unsigned i = 0; i < sizeof(devices) / sizeof(devices[0]); i++) {
        CHECK(read_image(input, sizeof(input), devices[i], 0, fixed) == 0);
        CHECK(fixed[271] == 0);
        CHECK(fixed[287] == 1);
        CHECK(read_image(fixed, sizeof(fixed), devices[i], 0, again) == 0);
        CHECK(memcmp(fixed, again, sizeof(fixed)) == 0);
    }
    CHECK(read_image(input, sizeof(input), "v750b", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    return 0;
}

static int check_v8h_complex_mode(void)
{
    uint8_t input[IMAGE_SIZE] = { 0 }, fixed[IMAGE_SIZE], expected[IMAGE_SIZE];
    section(input, 9, 3, 9, 260);
    initializer(input + 260, 2192, 2192, 1);
    initializer(input + 269, 2193, 2193, 0);
    initializer(input + 278, 2210, 2217, 1);
    memcpy(expected, input, sizeof(input));
    expected[277] = 1;
    const char *devices[] = { "g16v8hma", "g16v8hmalcc", "G16V8HMA" };
    for (unsigned i = 0; i < sizeof(devices) / sizeof(devices[0]); i++) {
        CHECK(read_image(input, sizeof(input), devices[i], 0, fixed) == 0);
        CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
    }
    CHECK(read_image(expected, sizeof(input), "g16v8hma", 0, fixed) == 0);
    CHECK(memcmp(expected, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "g16v8hma", 1, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    CHECK(read_image(input, sizeof(input), "g16v8hs", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    input[268] = 0; /* No matching nonregistered SG0 setting. */
    CHECK(read_image(input, sizeof(input), "g16v8hma", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    input[268] = 1;
    CHECK(read_image(input, 275, "g16v8hma", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, 275) == 0);
    return 0;
}

static int check_ecl_reset_polarity(void)
{
    uint8_t input[IMAGE_SIZE] = { 0 }, fixed[IMAGE_SIZE], again[IMAGE_SIZE];
    section(input, 6, 2, 16, 260);
    wr16(input + 262, 2);
    input[265] = 0x12;
    wr16(input + 278, 11);
    input[281] = 5;
    section(input, 10, 2, 13, 292);
    wr16(input + 294, 2);
    wr16(input + 297, 0x1a);
    wr16(input + 307, 11);
    wr16(input + 310, 15);
    CHECK(read_image(input, sizeof(input), "p1016rd4lcc", 0, fixed) == 0);
    CHECK(fixed[265] == 0x18);
    CHECK(fixed[281] == 5);
    CHECK(rd16(fixed + 297) == 0x2f);
    CHECK(rd16(fixed + 310) == 15);
    CHECK(read_image(fixed, sizeof(fixed), "p1016rd4lcc", 0, again) == 0);
    CHECK(memcmp(fixed, again, sizeof(fixed)) == 0);
    CHECK(read_image(input, sizeof(input), "p1016rd4", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    section(input, 3, 1, 152, 318);
    uint8_t *h = input + 318;
    h[2] = 14;
    h[3] = h[8] = 28;
    wr32(h + 21, 2056);
    wr16(h + 29, 64);
    const char *names[] = { "p1016ld4lcc", "p1016ld8lcc" };
    for (unsigned variant = 0; variant < 2; variant++) {
        wr16(h + 25, variant ? 8 : 4);
        h[27] = variant ? 8 : 4;
        CHECK(read_image(input, sizeof(input), names[variant], 0, fixed) == 0);
        CHECK(fixed[265] == 0x18 && rd16(fixed + 297) == 0x2f);
        CHECK(fixed[281] == 5 && rd16(fixed + 310) == 15);
        CHECK(read_image(fixed, sizeof(fixed), names[variant], 0, again) == 0);
        CHECK(memcmp(fixed, again, sizeof(fixed)) == 0);
        const unsigned offsets[] = { 2, 3, 8, 21, 25, 27, 29 };
        for (unsigned i = 0; i < sizeof(offsets) / sizeof(offsets[0]); i++) {
            h[offsets[i]] ^= 1;
            CHECK(read_image(input, sizeof(input), names[variant], 0, fixed) == 0);
            CHECK(fixed[265] == 0x12 && rd16(fixed + 297) == 0x1a);
            h[offsets[i]] ^= 1;
        }
    }
    return 0;
}

static int check_ecl_storage_state_polarity(void)
{
    uint8_t input[IMAGE_SIZE] = { 0 }, fixed[IMAGE_SIZE], again[IMAGE_SIZE];
    section(input, 3, 1, 152, 260);
    uint8_t *h = input + 260;
    wr32(h + 21, 2056);
    wr16(h + 29, 64);
    const char *names[] = { "p1016ld8", "p1016ld8lcc", "p1016ld4lcc",
                            "p1016rd4", "p1016rd8lcc", "p1016rd4lcc", "plsi1016ld4" };
    for (unsigned variant = 0; variant < 7; variant++) {
        int dip = variant == 0 || variant == 3 || variant == 6;
        int four = variant == 2 || variant == 3 || variant == 5 || variant == 6;
        h[2] = dip ? 12 : 14;
        h[3] = h[8] = dip ? 24 : 28;
        wr16(h + 25, four ? 4 : 8);
        h[27] = four ? 4 : 8;
        CHECK(read_image(input, sizeof(input), names[variant], 0, fixed) == 0);
        CHECK(fixed[307] == 1);
        CHECK(read_image(fixed, sizeof(fixed), names[variant], 0, again) == 0);
        CHECK(memcmp(fixed, again, sizeof(fixed)) == 0);
        fixed[307] = 0;
        CHECK(memcmp(input, fixed, sizeof(input)) == 0);
        const unsigned offsets[] = { 2, 3, 8, 21, 25, 27, 29, 47 };
        for (unsigned i = 0; i < sizeof(offsets) / sizeof(offsets[0]); i++) {
            h[offsets[i]] ^= 2;
            CHECK(read_image(input, sizeof(input), names[variant], 0, fixed) == 0);
            CHECK(memcmp(input, fixed, sizeof(input)) == 0);
            h[offsets[i]] ^= 2;
        }
    }
    CHECK(read_image(input, sizeof(input), "p1016ld4", 0, fixed) == 0);
    CHECK(memcmp(input, fixed, sizeof(input)) == 0);
    return 0;
}

static int check_gal24_register_enable(void)
{
    uint8_t original[IMAGE_SIZE] = { 0 }, fixed[IMAGE_SIZE], again[IMAGE_SIZE];
    section(original, 10, 2, 13, 260);
    for (unsigned i = 0; i < 2; i++) {
        uint8_t *c = original + 260 + i * 13;
        wr16(c, 1);
        wr16(c + 2, 26);
        c[5] = i == 0 ? 1 : 0; /* D output versus combinational output */
        wr16(c + 7, 1);
    }
    CHECK(read_image(original, sizeof(original), "g24v10ms", 0, fixed) == 0);
    CHECK(rd16(fixed + 260) == 3);
    CHECK(memcmp(fixed + 273, original + 273, 13) == 0);
    CHECK(read_image(fixed, sizeof(fixed), "g24v10ms", 0, again) == 0);
    CHECK(memcmp(fixed, again, sizeof(fixed)) == 0);
    CHECK(read_image(original, sizeof(original), "g24v10ma", 0, again) == 0);
    CHECK(memcmp(original, again, sizeof(original)) == 0);
    CHECK(read_image(original, 280, "g24v10ms", 0, again) == 0);
    CHECK(memcmp(original, again, 280) == 0);
    return 0;
}

int main(void)
{
    CHECK(check_gal24_register_enable() == 0);
    CHECK(check_vp8_enable_pin() == 0);
    CHECK(check_v8h_simple_input() == 0);
    CHECK(check_pal26_feedback() == 0);
    CHECK(check_pal22vp10_feedback() == 0);
    CHECK(check_atf750_feedback() == 0);
    CHECK(check_atf750_output_feedback() == 0);
    CHECK(check_atf750_alias_columns() == 0);
    uint8_t original[IMAGE_SIZE] = { 0 }, fixed[IMAGE_SIZE], again[IMAGE_SIZE];
    section(original, 7, 1, 39, 260);
    section(original, 9, 3, 9, 299);
    wr16(original + 262, 19);
    original[264] = 14;
    wr32(original + 270, 2452);
    initializer(original + 299, 100, 110, 1);
    initializer(original + 308, 2640, 2703, 1);
    initializer(original + 317, 3860, 3860, 0);

    CHECK(read_image(original, sizeof(original), "g24v10ms", 0, fixed) == 0);
    CHECK(rd32(fixed + 270) == 2352);
    CHECK(rd16(fixed + 9 * DL_SECTION_HEADER_SIZE + 4) == 2);
    CHECK(memcmp(fixed + 299, original + 299, 9) == 0);
    CHECK(memcmp(fixed + 308, original + 317, 9) == 0);
    CHECK(read_image(fixed, sizeof(fixed), "g24v10ms", 0, again) == 0);
    CHECK(memcmp(fixed, again, sizeof(fixed)) == 0);

    CHECK(check_peel_enable() == 0);
    CHECK(check_v8h_plcc_reset() == 0);
    CHECK(check_5000_latch_selector() == 0);
    CHECK(check_v8h_complex_mode() == 0);

    CHECK(read_image(original, sizeof(original), "g24v10ms", 1, again) == 0);
    CHECK(memcmp(original, again, sizeof(original)) == 0);
    CHECK(read_image(original, sizeof(original), "g24v10ma", 0, again) == 0);
    CHECK(memcmp(original, again, sizeof(original)) == 0);

    CHECK(check_buried_d_polarity() == 0);
    CHECK(check_2500_buried_functions() == 0);

    /* Cut-off records must not be interpreted or written past the bytes read. */
    memset(again, 0xa5, sizeof(again));
    CHECK(read_image(original, 270, "g24v10ms", 0, again) == 0);
    CHECK(memcmp(original, again, 270) == 0);
    for (size_t i = 270; i < sizeof(again); i++) CHECK(again[i] == 0xa5);
    memset(again, 0xa5, sizeof(again));
    CHECK(read_image(original, 100, "g24v10ms", 0, again) == 0);
    CHECK(memcmp(original, again, 100) == 0);
    for (size_t i = 100; i < sizeof(again); i++) CHECK(again[i] == 0xa5);

    /* Registered and combinational arrays share a pin, not a capacity. */
    memset(original, 0, sizeof(original));
    section(original, 7, 4, 39, 260);
    for (unsigned i = 0; i < 4; i++) {
        uint8_t *n = original + 260 + 39 * i;
        wr16(n, i < 2 ? 20 : 21);
        wr16(n + 2, 19);
        n[4] = i % 2 == 0 ? 14 : i == 1 ? 0 : 1;
        if (i % 2 == 0) wr16(n + 31, 8);
    }
    CHECK(read_image(original, sizeof(original), "g24v10ms", 0, fixed) == 0);
    CHECK(rd16(fixed + 260 + 31) == 7);
    CHECK(rd16(fixed + 260 + 2 * 39 + 31) == 8);
    CHECK(read_image(fixed, sizeof(fixed), "g24v10ms", 0, again) == 0);
    CHECK(memcmp(fixed, again, sizeof(fixed)) == 0);

    CHECK(check_ecl_reset_polarity() == 0);
    CHECK(check_ecl_storage_state_polarity() == 0);
    CHECK(check_peel18_feedback() == 0);
    CHECK(check_pal18_feedback() == 0);
    CHECK(check_pal20g10_clock_connections() == 0);
    CHECK(check_pal19_input_connection() == 0);
    CHECK(check_mlcc_ground() == 0);
    CHECK(check_pal20l10_mlcc_ground() == 0);
    CHECK(check_pal20ra10_startup() == 0);
    CHECK(check_pal20rp_startup() == 0);
    CHECK(check_pal20xrp_startup() == 0);
    CHECK(check_pal20rp_lcc_feedback() == 0);
    CHECK(check_pal20rp8_input_pin() == 0);
    CHECK(check_pal20l2_mlcc_output() == 0);
    CHECK(check_pal24_power_pins() == 0);
    CHECK(check_gal24_enable_capacity() == 0);
    CHECK(check_gal20x_register_polarity() == 0);
    puts("device normalization: passed");
    return 0;
}
