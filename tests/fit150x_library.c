/* SPDX-License-Identifier: BSD-2-Clause */
/* Exercise gate-library ownership on successful and rejected reads. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "base_int.h"
#include "lib.h"
#include "fit150x_test_alloc.h"

#undef malloc
#undef calloc
#undef realloc
#undef free

static const char *case_name;
static int first_free_descriptor;

static void fail(const char *message)
{
    fprintf(stderr, "%s: %s\n", case_name, message);
    exit(1);
}

static void write_library(const char *path, const char *text)
{
    FILE *f = fopen(path, "w");

    if (f == NULL || fputs(text, f) < 0 || fclose(f) != 0)
        fail("could not write fixture");
}

static int next_descriptor(void)
{
    FILE *f = tmpfile();
    int descriptor;

    if (f == NULL)
        fail("could not open descriptor probe");
    descriptor = fileno(f);
    fclose(f);
    return descriptor;
}

static void check_balanced(size_t baseline)
{
    if (g_open_files->count != 0)
        fail("library file remains registered");
    if (next_descriptor() != first_free_descriptor)
        fail("library file descriptor remains open");
    if (fit_test_allocation_count() != baseline) {
        fprintf(stderr, "%s: %zu allocations remain (expected %zu)\n",
                case_name, fit_test_allocation_count(), baseline);
        exit(1);
    }
}

static void check_parse(const char *path, const char *text, int expected)
{
    FitList *gates = NULL;
    FitLibHeader *header = NULL;
    size_t baseline = fit_test_allocation_count();

    fit_test_allocation_context(case_name);
    write_library(path, text);
    if (lib_parse_file(path, &gates, &header) != expected)
        fail("unexpected parser result");
    if (expected) {
        if (gates == NULL || gates->count != 1 || header == NULL)
            fail("missing parsed library");
        list_free_all(&gates, lib_gate_free);
        lib_header_free(&header);
    } else if (gates != NULL || header != NULL) {
        fail("rejected library retained partial results");
    }
    check_balanced(baseline);
}

/* Binary libraries: little-endian words, strings with a length word. */
typedef struct {
    unsigned char data[16384];
    size_t length;
} BinLib;

static void bin_word(BinLib *b, unsigned value)
{
    if (b->length + 4 > sizeof b->data)
        fail("binary fixture too large");
    for (int i = 0; i < 4; i++)
        b->data[b->length++] = (unsigned char)(value >> (8 * i));
}

static void bin_float(BinLib *b, float value)
{
    unsigned bits;

    memcpy(&bits, &value, sizeof bits);
    bin_word(b, bits);
}

static void bin_string(BinLib *b, const char *text)
{
    size_t n;

    if (text == NULL) {
        bin_word(b, 0);
        return;
    }
    n = strlen(text) + 1;
    bin_word(b, (unsigned)n);
    if (b->length + n > sizeof b->data)
        fail("binary fixture too large");
    memcpy(&b->data[b->length], text, n);
    b->length += n;
}

/* magic, comment, default fanout and the gate count */
static void bin_header(BinLib *b, unsigned gates)
{
    b->length = 0;
    bin_word(b, 0x30);
    bin_word(b, 0x0d);
    bin_string(b, "binary");
    bin_float(b, 1.0f);
    bin_word(b, gates);
}

/* a D flip-flop gate up to (not including) its outpins */
static void bin_dff_head(BinLib *b, unsigned name_length)
{
    bin_word(b, 3);         /* FIT_GATE_DFF */
    bin_word(b, 0);
    bin_word(b, 0);
    if (name_length != 0) {
        bin_word(b, name_length);
        return;             /* the bytes are missing */
    }
    bin_string(b, "reg");
    bin_float(b, 1.0f);
    bin_string(b, "CLK");
    bin_word(b, 0);
    for (int i = 0; i < 4; i++) {   /* ar ap ce oe and polarities */
        bin_string(b, NULL);
        bin_word(b, 0);
    }
    bin_string(b, "D");
    bin_string(b, NULL);    /* j */
    bin_word(b, 0);
    bin_string(b, NULL);    /* k */
    bin_word(b, 0);
    bin_string(b, NULL);    /* mux a, b, sel */
    bin_string(b, NULL);
    bin_string(b, NULL);
    bin_string(b, "Q");
    bin_string(b, NULL);    /* qn, z */
    bin_string(b, NULL);
}

/* one output pin Q related to input D with `timing` timing values */
static void bin_outpins(BinLib *b, unsigned outpins, unsigned timing)
{
    bin_word(b, outpins);
    if (outpins != 1)
        return;
    bin_string(b, "Q");
    bin_float(b, 1.0f);
    bin_word(b, 1);         /* pins */
    bin_word(b, 0);         /* not shared */
    bin_string(b, "D");
    bin_word(b, 0);
    bin_word(b, timing);
    for (unsigned i = 0; i < timing && i < 8; i++)
        bin_float(b, (float)i);
}

/* a combinational gate whose expression or tree nests `depth` levels */
static void bin_nested_comb(BinLib *b, int tree, int depth)
{
    bin_word(b, 1);         /* FIT_GATE_COMB */
    bin_word(b, 0);
    bin_word(b, 0);
    bin_string(b, "deep");
    bin_string(b, "Y");
    bin_float(b, 1.0f);
    bin_float(b, 1.0f);
    for (int i = 0; i < (tree ? 1 : depth); i++) {
        bin_string(b, NULL);
        bin_word(b, 0);     /* op */
        bin_word(b, 0);     /* bin_word */
        bin_word(b, tree ? 0 : 1);
    }
    if (!tree)
        return;
    for (int i = 0; i < 4; i++)
        bin_word(b, 0);
    bin_word(b, 0);         /* pins */
    bin_word(b, 0);
    for (int i = 0; i < depth; i++) {
        bin_word(b, '!');
        bin_word(b, 1);
    }
}

static void check_binary(const char *path, const char *name, const BinLib *b, int expected)
{
    FitList *gates = NULL;
    FitLibHeader *header = NULL;
    size_t baseline = fit_test_allocation_count();
    FILE *f;

    case_name = name;
    fit_test_allocation_context(case_name);
    f = fopen(path, "wb");
    if (f == NULL || fwrite(b->data, 1, b->length, f) != b->length || fclose(f) != 0)
        fail("could not write binary fixture");
    if (lib_parse_file(path, &gates, &header) != expected)
        fail("unexpected binary reader result");
    if (expected) {
        if (gates == NULL || gates->count != 1 || header == NULL)
            fail("missing binary library");
        list_free_all(&gates, lib_gate_free);
        lib_header_free(&header);
    } else if (gates != NULL || header != NULL) {
        fail("rejected binary library retained partial results");
    }
    check_balanced(baseline);
}

static void check_binary_libraries(const char *path)
{
    BinLib b;
    size_t full;

    bin_header(&b, 1);
    bin_dff_head(&b, 0);
    bin_outpins(&b, 1, 2);
    full = b.length;
    check_binary(path, "binary: valid D flip-flop", &b, 1);

    b.length = full - 2;
    check_binary(path, "binary: truncated timing value", &b, 0);

    bin_header(&b, 1);
    bin_dff_head(&b, 0x7fffffffu);
    check_binary(path, "binary: oversized string", &b, 0);

    bin_header(&b, 1);
    bin_dff_head(&b, 0xffffffffu);
    check_binary(path, "binary: negative string length", &b, 0);

    bin_header(&b, 1);
    bin_dff_head(&b, 0);
    bin_outpins(&b, 0x7fffffffu, 0);
    check_binary(path, "binary: oversized output pin count", &b, 0);

    bin_header(&b, 1);
    bin_dff_head(&b, 0);
    bin_outpins(&b, 1, 0x80000000u);
    check_binary(path, "binary: negative timing count", &b, 0);

    bin_header(&b, 1);
    bin_word(&b, 10);       /* FIT_GATE_UNKNOWN */
    bin_word(&b, 0);
    bin_word(&b, 0);
    bin_string(&b, "user");
    bin_float(&b, 1.0f);
    bin_word(&b, 0);
    bin_word(&b, 0x40000000u);
    check_binary(path, "binary: oversized string list", &b, 0);

    bin_header(&b, 1);
    bin_nested_comb(&b, 0, 300);
    check_binary(path, "binary: deeply nested expression", &b, 0);

    bin_header(&b, 1);
    bin_nested_comb(&b, 1, 300);
    check_binary(path, "binary: deeply nested tree", &b, 0);
}

#define T6 "1 2 3 4 5 6\n"
#define T8 "1 2 3 4 5 6 7 8\n"
#define DG "PGATE 0 0 DG reg 1 CLK RECK AR AP CE OE D Q QN Z\n"
#define TH "PGATE 0 0 THG thru 1 D OE Q\n"
#define BUF "PGATE 0 0 BUF BI_BUF buf 1 D Q PAD OE\n"
#define UG "UGATE 0 0 user 1 2 A B 1 Q\n"

int main(int argc, char **argv)
{
    static const char *const valid[] = {
        DG,
        DG "RELATED_OUTPUT_PIN Q 1 PIN * NONINV " T8,
        DG "RELATED_OUTPUT_PIN Q 1 PIN D NONINV " T8,
        "PGATE 0 0 TG toggle 1 CLK FECK * * * * * Q * *\n",
        "PGATE 0 0 JKG jk 1 CLK RECK * * * * J K Q * *\n",
        "PGATE 0 0 DMUXG mux 1 CLK RECK * * * * S A B Q * *\n",
        TH "RELATED_OUTPUT_PIN Q 1 PIN * INV " T8,
        "PGATE 0 0 ITHG invthru 1 D * Q\n",
        BUF "RELATED_OUTPUT_PIN PAD 1 PIN * NONINV " T6,
        UG "RELATED_OUTPUT_PIN Q 1 PIN A NONINV " T8,
        UG "UGATE_IS adder1 A B Q END_UGATE_IS\n",
        "UGATE 0 0 empty 1 0 1 Q\n"
    };
    static const char *const invalid[] = {
        "PGATE 0 0 BUF bogus\n",
        "PGATE 0 0 BUF I_BUF buf bogus\n",
        "PGATE 0 0 BUF I_BUF buf 1 D Q D *\n",
        BUF "RELATED_OUTPUT_PIN unknown 1 PIN * NONINV " T6,
        "PGATE 0 0 THG thru bogus\n",
        "PGATE 0 0 THG thru 1 D D Q\n",
        TH "RELATED_OUTPUT_PIN Q bogus\n",
        TH "RELATED_OUTPUT_PIN Q 1 missing_pin\n",
        "PGATE 0 0 DG reg bogus\n",
        "PGATE 0 0 DG reg 1 CLK bogus\n",
        "PGATE 0 0 DG reg 1 CLK RECK CLK\n",
        "PGATE 0 0 DG reg 1 CLK RECK * * * * D Q Q\n",
        DG "RELATED_OUTPUT_PIN Q 1 PIN * bad_phase\n",
        DG "RELATED_OUTPUT_PIN Q 1 PIN * INV 1 bogus\n",
        DG "RELATED_OUTPUT_PIN Q 1 PIN missing INV " T8,
        DG "RELATED_OUTPUT_PIN Q 1 PIN D bad_phase\n",
        DG "RELATED_OUTPUT_PIN Q 1 PIN D INV 1 bogus\n",
        DG "RELATED_OUTPUT_PIN Q 1 PIN D INV " T8 "PIN bogus\n",
        DG "RELATED_OUTPUT_PIN Q 1 PIN * INV " T8
           "RELATED_OUTPUT_PIN Q 1 PIN * INV " T8,
        "UGATE bogus\n",
        "UGATE 0 bogus\n",
        "UGATE 0 0 user bogus\n",
        "UGATE 0 0 user 1 *\n",
        "UGATE 0 0 user 1 1 A *\n",
        UG "UGATE_IS bogus\n",
        UG "UGATE_IS adder2 B A Q END_UGATE_IS\n",
        UG "RELATED_OUTPUT_PIN Q 1 PIN A INV 1 bogus\n",
        DG "PGATE 0 0 BUF bogus\n"
    };
    FILE *messages;
    FitLibHandle *handle;
    size_t baseline;

    case_name = "setup";
    if (argc != 2)
        fail("expected a temporary library filename");
    base_util_reset();
    base_lex_reset();
    lib_reset();
    entity_table_init();
    messages = tmpfile();
    if (messages == NULL)
        fail("could not open diagnostics stream");
    g_msg = messages;
    g_open_files = list_create();
    g_lib_prefix = "";
    baseline = fit_test_allocation_count();
    first_free_descriptor = next_descriptor();

    for (size_t i = 0; i < sizeof valid / sizeof valid[0]; i++) {
        case_name = valid[i];
        check_parse(argv[1], valid[i], 1);
    }
    for (size_t i = 0; i < sizeof invalid / sizeof invalid[0]; i++) {
        case_name = invalid[i];
        check_parse(argv[1], invalid[i], 0);
    }

    check_binary_libraries(argv[1]);

    case_name = "library open and replacement";
    write_library(argv[1], DG);
    for (int i = 0; i < 3; i++) {
        if (!lib_open(argv[1], NULL, NULL, &handle) || handle == NULL)
            fail("could not open valid library");
        if (handle->kind != 1 || strcmp(handle->file, argv[1]) != 0)
            fail("incorrect library handle");
    }
    entity_table_store(2, "", "", FIT_ENT_FREE, NULL);
    check_balanced(baseline);

    case_name = "unsupported library formats";
    for (int i = 0; i < 3; i++) {
        char *formats[] = { "PAL", "MACH", "invalid" };

        handle = (FitLibHandle *)(void *)&baseline;
        if (lib_open(argv[1], NULL, formats[i], &handle) || handle != NULL)
            fail("unsupported format produced a library handle");
        check_balanced(baseline);
    }

    case_name = "full entity table";
    for (int slot; entity_table_new_slot(&slot); ) {
        char name[32];

        snprintf(name, sizeof name, "occupied%d", slot);
        entity_table_store(slot, name, "", FIT_ENT_ENTITY, NULL);
    }
    if (lib_open(argv[1], "no_free_slot", NULL, &handle))
        fail("registered library in a full table");
    check_balanced(baseline);
    entity_table_init();

    case_name = "invalid library";
    write_library(argv[1], invalid[0]);
    if (lib_open(argv[1], NULL, NULL, &handle))
        fail("opened invalid library");
    check_balanced(baseline);

    case_name = "missing library";
    if (remove(argv[1]) != 0)
        fail("could not remove fixture");
    if (lib_open(argv[1], NULL, NULL, &handle))
        fail("opened missing library");
    check_balanced(baseline);

    list_destroy(&g_open_files);
    fclose(messages);
    if (fit_test_allocation_count() != 0)
        fail("test allocations remain");
    puts("PASS: library parsing and registration release owned resources");
    return 0;
}
