/* SPDX-License-Identifier: BSD-2-Clause
 * Copyright (c) 2026, LinCUPL team
 *
 * main.c - command line of xc95fit, the fitter for the XC9500XL CPLDs.
 *
 *   xc95fit <design.pla>             fit a design (cupl starts it so);
 *                                    not implemented yet: refused
 *   xc95fit -config <file> [-o <jed>] write the JEDEC file of a
 *                                    configuration (xc95_cfgtext.c)
 *   xc95fit -dump <jed> [-p <part>] [-o <file>]
 *                                    write the configuration of a JEDEC
 *                                    file in the text form
 *
 * The part of -dump comes from -p, else from the "N DEVICE" note of the
 * map, else from the fuse count (then the package is unknown).
 */
#include "xc95_cfg.h"
#include "cli.h"
#include "jedread.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifndef LINCUPL_VERSION
#define LINCUPL_VERSION "unknown"
#endif

static void usage(FILE *fp)
{
    fprintf(fp,
            "usage: xc95fit <design.pla>\n"
            "       xc95fit -config <configuration> [-o <file.jed>]\n"
            "       xc95fit -dump <file.jed> [-p <part>] [-o <configuration>]\n"
            "\n"
            "Fitter for the Xilinx XC9500XL CPLDs (XC9536XL, XC9572XL, XC95144XL,\n"
            "XC95288XL). -config writes the JEDEC fuse map of a device configuration,\n"
            "-dump writes the configuration of a fuse map. Fitting designs is not\n"
            "implemented yet.\n");
}

static FILE *open_output(const char *name, const char *mode)
{
    if (!name || !strcmp(name, "-")) return stdout;
    FILE *fp = fopen(name, mode);
    if (!fp) fprintf(stderr, "xc95fit: cannot write %s\n", name);
    return fp;
}

static int close_output(FILE *fp, const char *name)
{
    int ok = !ferror(fp);
    if (fp != stdout) ok = fclose(fp) == 0 && ok;
    else ok = fflush(fp) == 0 && ok;
    if (!ok) fprintf(stderr, "xc95fit: error writing %s\n", name ? name : "output");
    return ok;
}

/* "<base>.jed" for "<base>.<ext>" */
static char *jed_name(const char *input)
{
    size_t n = strlen(input);
    const char *dot = strrchr(input, '.');
    const char *slash = strrchr(input, '/');
    if (dot && (!slash || dot > slash)) n = (size_t)(dot - input);
    char *name = malloc(n + 5);
    if (!name) return NULL;
    memcpy(name, input, n);
    strcpy(name + n, ".jed");
    return name;
}

static int write_config_jed(const char *config, const char *output)
{
    char err[300];
    static Xc95Config cfg;
    FILE *fp = fopen(config, "r");
    if (!fp) {
        fprintf(stderr, "xc95fit: cannot read %s\n", config);
        return 2;
    }
    int ok = xc95_cfg_read(fp, config, &cfg, err, sizeof(err));
    fclose(fp);
    if (!ok) {
        fprintf(stderr, "xc95fit: %s\n", err);
        return 2;
    }
    uint8_t *fuses = malloc((size_t)cfg.device->n_fuses);
    if (!fuses) {
        fprintf(stderr, "xc95fit: out of memory\n");
        return 2;
    }
    if (!xc95_cfg_encode(&cfg, fuses, err, sizeof(err))) {
        fprintf(stderr, "xc95fit: %s: %s\n", config, err);
        free(fuses);
        return 2;
    }
    char *name = output ? NULL : jed_name(config);
    const char *target = output ? output : name;
    FILE *out = target ? open_output(target, "wb") : NULL;
    ok = out && xc95_jed_write(out, &cfg, fuses, "xc95fit " LINCUPL_VERSION);
    ok = out && close_output(out, target) && ok;
    free(name);
    free(fuses);
    return ok ? 0 : 2;
}

static int dump_jed(const char *input, const char *part, const char *output)
{
    char err[300];
    static Xc95Config cfg;
    jed_map_t map;
    FILE *fp = fopen(input, "rb");
    if (!fp) {
        fprintf(stderr, "xc95fit: cannot read %s\n", input);
        return 2;
    }
    int ok = jed_read(fp, &map, err, sizeof(err));
    fclose(fp);
    if (!ok) {
        fprintf(stderr, "xc95fit: %s: %s\n", input, err);
        return 2;
    }
    char named[64] = "";
    for (size_t i = 0; !part && i < map.nfields; i++)
        if (!strncmp(map.fields[i], "N DEVICE ", 9)) {
            snprintf(named, sizeof(named), "%s", map.fields[i] + 9);
            part = named;
        }
    if (!part) {
        const Xc95Device *d = xc95_device_by_fuses(map.nfuses);
        if (d) part = d->name;
    }
    if (!part) {
        fprintf(stderr, "xc95fit: %s: %lu fuses: not an XC9500XL fuse map\n", input, map.nfuses);
        jed_free(&map);
        return 2;
    }
    ok = xc95_cfg_init(&cfg, part, err, sizeof(err));
    if (ok && (unsigned long)cfg.device->n_fuses != map.nfuses) {
        snprintf(err, sizeof(err), "%lu fuses, but %s has %d", map.nfuses, part,
                 cfg.device->n_fuses);
        ok = 0;
    }
    if (!ok) {
        fprintf(stderr, "xc95fit: %s: %s\n", input, err);
        jed_free(&map);
        return 2;
    }
    xc95_cfg_decode(&cfg, map.fuses);
    jed_free(&map);
    FILE *out = open_output(output, "w");
    if (!out) return 2;
    fprintf(out, "# configuration of %s\n", input);
    xc95_cfg_write(out, &cfg);
    return close_output(out, output) ? 0 : 2;
}

int main(int argc, char **argv)
{
    const char *config = NULL, *dump = NULL, *part = NULL, *output = NULL, *design = NULL;
    if (cli_version_option(argc, argv, "xc95fit")) return 0;
    for (int i = 1; i < argc; i++) {
        const char *a = argv[i];
        if (!strcmp(a, "-h") || !strcmp(a, "-help") || !strcmp(a, "--help")) {
            usage(stdout);
            return 0;
        }
        const char **value = !strcmp(a, "-config") ? &config : !strcmp(a, "-dump") ? &dump :
                             !strcmp(a, "-p") ? &part : !strcmp(a, "-o") ? &output : NULL;
        if (value) {
            if (i + 1 == argc) {
                fprintf(stderr, "xc95fit: %s needs a value\n", a);
                return 2;
            }
            *value = argv[++i];
        } else if (a[0] == '-' && a[1]) {
            fprintf(stderr, "xc95fit: unknown option %s\n", a);
            usage(stderr);
            return 2;
        } else if (!design) {
            design = a;
        } else {
            fprintf(stderr, "xc95fit: more than one input file\n");
            return 2;
        }
    }
    if (config && !dump && !design) return write_config_jed(config, output);
    if (dump && !config && !design) return dump_jed(dump, part, output);
    if (design && !config && !dump) {
        fprintf(stderr,
                "xc95fit: %s: fitting designs is not implemented yet; this version only\n"
                "writes fuse maps from device configurations (-config)\n", design);
        return 1;
    }
    usage(stderr);
    return 2;
}
