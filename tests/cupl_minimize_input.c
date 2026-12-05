/* SPDX-License-Identifier: BSD-2-Clause */
/*
 * The minimize phase checks the sizes in CM<pid> before it allocates: a frame
 * wider than its design or a frame or symbol table that claims more than the
 * file holds is an error, not a huge allocation followed by a partial read.
 *
 * usage: cupl_minimize_input_test <device library>
 */
#ifndef _DEFAULT_SOURCE
#define _DEFAULT_SOURCE
#endif
#ifndef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif
#ifndef _DARWIN_C_SOURCE
#define _DARWIN_C_SOURCE
#endif
#include "platform.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "cfile.h"
#include "cupl_phases.h"

static void fail(const char *name, const char *message)
{
    fprintf(stderr, "%s: %s\n", name, message);
    exit(1);
}

static void put16(uint8_t *p, unsigned v)
{
    p[0] = (uint8_t)(v & 0xff);
    p[1] = (uint8_t)(v >> 8);
}

/* CM123456 with one design of the given symbol count of which one symbol
 * record is present, then optionally a frame header and a few row words */
static void write_cm(const char *name, unsigned symbols, int frame_vars, int frame_rows)
{
    uint8_t header[CF_HEADER_SIZE] = { 0 };
    uint8_t symbol[CF_SYMBOL_SIZE] = { 0 };
    uint8_t words[64] = { 0 };
    FILE *fp = fopen("CM123456", "wb");
    if (fp == NULL) {
        fail(name, "cannot create CM123456");
    }
    put16(header + CF_HDR_MAGIC, CF_MAGIC_CM);
    put16(header + CF_HDR_SYMBOLS, symbols);
    header[CF_HDR_FORMAT] = 'x';            /* not ':', so not passed through */
    memcpy(header + CF_HDR_DESIGN, "t", 2);
    memcpy(header + CF_HDR_DEVICE, "g22v10", 7);
    memcpy(symbol, "a", 2);
    int ok = fwrite(header, sizeof(header), 1, fp) == 1 && fwrite(symbol, sizeof(symbol), 1, fp) == 1;
    if (frame_rows > 0) {
        uint8_t frame[CF_FRAME_SIZE] = { 0 };
        put16(frame, 2);                    /* minimization level 2 */
        put16(frame + 4, (unsigned)frame_vars);
        put16(frame + 6, (unsigned)frame_rows);
        ok = ok && fwrite(frame, sizeof(frame), 1, fp) == 1 && fwrite(words, sizeof(words), 1, fp) == 1;
    }
    if (fclose(fp) != 0 || !ok) {
        fail(name, "cannot write CM123456");
    }
}

static void expect_read_error(const char *name, const char *library)
{
    char *args[] = { "cupl", "x", (char *)library, "123456", "", "t", "", NULL };
    if (minimize_run(7, args) != 1) {
        fail(name, "minimize did not reject a damaged CM file");
    }
}

int main(int argc, char **argv)
{
    char dir[] = "/tmp/cupl-minimize-input-XXXXXX";
    if (argc != 2) {
        fprintf(stderr, "usage: %s <device library>\n", argv[0]);
        return 2;
    }
    if (mkdtemp(dir) == NULL || chdir(dir) != 0) {
        fail("setup", "cannot create a work directory");
    }
    /* 65535 rows over 65535 symbols would be a 1.6 GB frame; the design
     * has one symbol */
    write_cm("huge-frame", 1, 0xffff, 0xffff);
    expect_read_error("huge-frame", argv[1]);
    /* 256 rows over 1 symbol need 1536 bytes; only 64 are present */
    write_cm("short-frame", 1, 1, 0x100);
    expect_read_error("short-frame", argv[1]);
    /* 40000 symbol records claimed, one present */
    write_cm("short-symbols", 40000, 0, 0);
    expect_read_error("short-symbols", argv[1]);
    remove("CM123456");
    remove("CC123456");
    if (chdir("/") != 0 || rmdir(dir) != 0) {
        fail("cleanup", "cannot remove the work directory");
    }
    puts("PASS: minimize rejects damaged CM files before allocating");
    return 0;
}
