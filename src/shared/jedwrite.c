/*
 * jedwrite.c - writing a JEDEC fuse map in canonical form (see jedwrite.h)
 */
#include "jedwrite.h"
#include "jedsum.h"

#include <string.h>

#define JED_STX 2
#define JED_ETX 3

/* Output with the transmission checksum of what has been written */
typedef struct {
    FILE *fp;
    int lf;
    int counting;               /* from STX through ETX */
    unsigned sum;
} emitter_t;

static int upper(int c)
{
    return (c >= 'a' && c <= 'z') ? c - 'a' + 'A' : c;
}

static void emit_char(emitter_t *out, int c)
{
    if (c == '\n' && !out->lf) {
        putc('\r', out->fp);
    }
    putc(c, out->fp);
    if (out->counting) {
        unsigned char byte = (unsigned char)c;
        /* the sum covers the bytes written: CR LF unless lf */
        out->sum = out->lf ? jedsum_bytes(out->sum, &byte, 1) : jedsum_char(out->sum, c);
    }
}

static void emit_text(emitter_t *out, const char *text)
{
    for (; *text != '\0'; text++) {
        emit_char(out, (unsigned char)*text);
    }
}

int jed_field_is(const char *field, const char *id)
{
    for (; *id != '\0'; field++, id++) {
        if (upper((unsigned char)*field) != upper((unsigned char)*id)) {
            return 0;
        }
    }
    return 1;
}

/* A kept field, its identifier (one letter, two for a Q field) in upper
 * case */
static void emit_field(emitter_t *out, const char *field)
{
    size_t id = jed_field_is(field, "Q") && field[1] != '\0' ? 2 : 1;
    emit_char(out, '*');
    for (size_t i = 0; field[i] != '\0'; i++) {
        emit_char(out, i < id ? upper((unsigned char)field[i]) : (unsigned char)field[i]);
    }
    emit_char(out, '\n');
}

/* The G field as cupl writes it ("*G0 ") if it holds a number */
static void emit_security(emitter_t *out, const char *field)
{
    const char *p = field + 1;
    char text[32];
    size_t digits;
    while (*p == ' ' || *p == '\t' || *p == '\n') {
        p++;
    }
    digits = strspn(p, "0123456789");
    if (digits == 0 || digits > 8 || p[digits] != '\0') {
        emit_field(out, field);
        return;
    }
    snprintf(text, sizeof(text), "*G%.*s \n", (int)digits, p);
    emit_text(out, text);
}

static int has_blown(const unsigned char *fuses, unsigned long first, unsigned long count)
{
    return memchr(fuses + first, 1, count) != NULL;
}

int jed_write(FILE *fp, const jed_map_t *map, const jed_write_opts *opts, unsigned *transmission)
{
    emitter_t out = { fp, opts->lf, 1, 0 };
    unsigned long width = opts->width != 0 ? opts->width : 32;
    int digits = 5;
    const char *security = NULL;
    char text[64];

    for (unsigned long n = map->nfuses > 0 ? map->nfuses - 1 : 0; n >= 100000; n /= 10) {
        digits++;
    }
    emit_char(&out, JED_STX);
    if (map->design != NULL) {
        emit_text(&out, map->design);
    }
    if (map->pins != 0) {
        snprintf(text, sizeof(text), "*QP%u \n", map->pins);
        emit_text(&out, text);
    }
    snprintf(text, sizeof(text), "*QF%lu \n", map->nfuses);
    emit_text(&out, text);
    for (size_t i = 0; i < map->nfields; i++) {
        if (jed_field_is(map->fields[i], "Q")) {
            emit_field(&out, map->fields[i]);
        } else if (security == NULL && jed_field_is(map->fields[i], "G")) {
            security = map->fields[i];
        }
    }
    if (security != NULL) {
        emit_security(&out, security);
    }
    emit_text(&out, "*F0 \n");

    for (unsigned long fuse = 0; fuse < map->nfuses; fuse += width) {
        unsigned long count = map->nfuses - fuse < width ? map->nfuses - fuse : width;
        if (!opts->full && !has_blown(map->fuses, fuse, count)) {
            continue;
        }
        snprintf(text, sizeof(text), "*L%0*lu ", digits, fuse);
        emit_text(&out, text);
        for (unsigned long i = 0; i < count; i++) {
            emit_char(&out, map->fuses[fuse + i] ? '1' : '0');
        }
        emit_char(&out, '\n');
    }

    snprintf(text, sizeof(text), "*C%04X\n", jed_fuse_checksum(map->fuses, map->nfuses));
    emit_text(&out, text);
    for (size_t i = 0; i < map->nfields; i++) {
        if (map->fields[i] != security && !jed_field_is(map->fields[i], "Q")) {
            emit_field(&out, map->fields[i]);
        }
    }
    emit_char(&out, '*');
    emit_char(&out, JED_ETX);
    out.counting = 0;
    if (opts->keep_disabled && map->transmission_status == JED_TRANSMISSION_DISABLED) {
        out.sum = 0;
    }
    snprintf(text, sizeof(text), "%04X", out.sum);
    emit_text(&out, text);
    if (transmission != NULL) {
        *transmission = out.sum;
    }
    return fflush(fp) != EOF && !ferror(fp);
}
