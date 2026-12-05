/* Check cover complementation and minimisation against truth tables. */
#include <stdio.h>
#include <stdlib.h>

#include "base.h"
#include "min.h"
#include "fit150x_test_alloc.h"

static int cover_value(const FitList *cover, unsigned input, const int *vars)
{
    if (cover == NULL)
        return 0;
    for (int i = 0; i < cover->count; i++) {
        const FitPTerm *term = cover->items[i];
        int matches = 1;

        for (int j = 0; j < 3; j++) {
            unsigned mask = 1u << ((vars[j] - 1) % 32);
            int word = (vars[j] - 1) / 32;
            int bits = !!(term->bits[word] & mask);
            int care = !!(term->care[word] & mask);

            if (bits == care && bits != (int)((input >> j) & 1u))
                matches = 0;
        }
        if (matches)
            return 1;
    }
    return 0;
}

static void free_cover(FitList **list)
{
    if (*list != NULL) {
        for (int i = 0; i < (*list)->count; i++) {
            FitPTerm *p = (*list)->items[i];

            pterm_free(&p);
        }
        list_destroy(list);
    }
}

static int check_cover(FitList *cover, const int *vars)
{
    size_t baseline = fit_test_allocation_count();
    int nvars = vars[2], nw = (nvars + 31) / 32;
    unsigned *support = pterm_list_support(cover, nw);
    FitList *complement = domlist_factor_cover(cover, nw, support);
    FitList *minimum = domlist_minimise_pterms(cover, NULL, (unsigned)nvars, 0);
    int ok = 1;

    for (unsigned input = 0; input < 8; input++) {
        int expected = cover_value(cover, input, vars);

        if (cover_value(complement, input, vars) != !expected ||
            cover_value(minimum, input, vars) != expected) {
            fprintf(stderr, "cover mismatch: %d variables, input %u\n",
                    nvars, input);
            ok = 0;
        }
    }
    free_cover(&complement);
    free_cover(&minimum);
    free(support);
    if (fit_test_allocation_count() != baseline) {
        fprintf(stderr, "cover operation did not release its allocations\n");
        ok = 0;
    }
    return ok;
}

int main(void)
{
    const int positions[][3] = {{1, 2, 3}, {1, 33, 65}};
    unsigned checks = 0;

    g_msg = stderr;
    fit_test_allocation_context("DomList truth tables");
    for (unsigned layout = 0; layout < sizeof positions / sizeof positions[0];
         layout++) {
        const int *vars = positions[layout];
        int nw = (vars[2] + 31) / 32;

        if (!check_cover(NULL, vars))
            return 1;
        checks++;
        /* Every truth function of three variables, including false and
         * true.  The second layout exercises three separate term words. */
        for (unsigned truth = 0; truth < 256; truth++) {
            FitList *cover = list_create();

            for (unsigned input = 0; input < 8; input++) {
                FitPTerm *p;

                if (!(truth & (1u << input)))
                    continue;
                p = pterm_new(nw);
                for (int j = 0; j < 3; j++)
                    pterm_set_literal(p, vars[j],
                                      input & (1u << j) ? '1' : '0');
                list_add(cover, p);
            }
            if (!check_cover(cover, vars))
                return 1;
            free_cover(&cover);
            checks++;
        }
        /* Include absent variables and a single constant-true term. */
        for (unsigned cube = 0; cube < 27; cube++) {
            FitList *cover = list_create();
            FitPTerm *p = pterm_new(nw);
            unsigned digits = cube;

            for (int j = 0; j < 3; j++, digits /= 3)
                pterm_set_literal(p, vars[j], "-01"[digits % 3]);
            list_add(cover, p);
            if (!check_cover(cover, vars))
                return 1;
            free_cover(&cover);
            checks++;
        }
    }
    printf("DomList truth tables: %u covers passed\n", checks);
    return 0;
}
