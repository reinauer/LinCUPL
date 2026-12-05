/* SPDX-License-Identifier: BSD-2-Clause */
/* Track allocations in the fitter sources used by the unit tests. */
#ifndef FIT150X_TEST_ALLOC_H
#define FIT150X_TEST_ALLOC_H

#include <stdlib.h>

void *fit_test_malloc(size_t size);
void *fit_test_calloc(size_t count, size_t size);
void *fit_test_realloc(void *ptr, size_t size);
void fit_test_free(void *ptr);

size_t fit_test_allocation_count(void);
void fit_test_allocation_context(const char *name);

#define malloc fit_test_malloc
#define calloc fit_test_calloc
#define realloc fit_test_realloc
#define free fit_test_free

#endif
