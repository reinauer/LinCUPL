/* SPDX-License-Identifier: BSD-2-Clause */
/* Driver state and allocation accounting for fitter unit tests. */
#include <stdio.h>
#include <stdlib.h>
#include "fit.h"
#include "fit150x_test_alloc.h"

#undef malloc
#undef calloc
#undef realloc
#undef free

/* Driver state used by the linked fitter modules. */
FitOptions g_opt;
int g_fit_mode;
const char *g_family;
char *g_version;
char *g_command;
FitList *g_preassign;
char *g_tech_name;
char *g_in_name;

static void *allocations[65536];
static size_t allocation_count;
static const char *case_name = "fitter test";

static void fail(const char *message)
{
    fprintf(stderr, "%s: %s\n", case_name, message);
    exit(1);
}

static void track(void *ptr)
{
    if (ptr == NULL)
        fail("allocation failed");
    if (allocation_count == sizeof allocations / sizeof allocations[0])
        fail("allocation tracker exhausted");
    allocations[allocation_count++] = ptr;
}

static size_t find_allocation(void *ptr)
{
    for (size_t i = 0; i < allocation_count; i++)
        if (allocations[i] == ptr)
            return i;
    fail("free or realloc of an unowned allocation");
    return 0;
}

void *fit_test_malloc(size_t size)
{
    void *ptr = malloc(size);

    track(ptr);
    return ptr;
}

void *fit_test_calloc(size_t count, size_t size)
{
    void *ptr = calloc(count, size);

    track(ptr);
    return ptr;
}

void *fit_test_realloc(void *ptr, size_t size)
{
    if (ptr == NULL)
        return fit_test_malloc(size);
    size_t index = find_allocation(ptr);
    void *next = realloc(ptr, size);

    if (next == NULL)
        fail("reallocation failed");
    allocations[index] = next;
    return next;
}

void fit_test_free(void *ptr)
{
    if (ptr != NULL) {
        size_t index = find_allocation(ptr);

        allocations[index] = allocations[--allocation_count];
        free(ptr);
    }
}

size_t fit_test_allocation_count(void)
{
    return allocation_count;
}

void fit_test_allocation_context(const char *name)
{
    case_name = name;
}
