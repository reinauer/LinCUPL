/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef LINCUPL_JEDCOMPARE_SEQ_H
#define LINCUPL_JEDCOMPARE_SEQ_H

#include <stddef.h>
#include <stdint.h>

#include "sim_truth.h"

#define JED_SEQ_DEFAULT_STATES 10000U
#define JED_SEQ_MAX_STATES 1000000U
#define JED_SEQ_DEFAULT_TRANSITIONS UINT64_C(1000000)
#define JED_SEQ_MAX_TRANSITIONS UINT64_C(1000000000)

typedef struct {
    unsigned char pin[SIM_TRUTH_PINS];  /* nonzero: not compared */
    unsigned count;
} jed_ignore_t;

int jedcompare_sequential(const char *const paths[2], const char *library,
                          const char *device, unsigned max_inputs,
                          size_t max_states, uint64_t max_transitions,
                          const char *const preload[2], const jed_ignore_t *ignore);
int jedcompare_list_state(const char *path, const char *library, const char *device);
/* Compare pin roles, skipping ignored pins. map_registers treats a
 * registered pin as an output. Returns 0 if the interfaces match, or the
 * exit status after printing the difference (1) or a conflict (2). */
int jedcompare_interface(const sim_truth_t *a, const sim_truth_t *b,
                         const jed_ignore_t *ignore, int map_registers);
/* "Outputs compared: n (ignored: P14, P15)" if any pin is ignored. */
void jedcompare_print_ignored(unsigned compared, const jed_ignore_t *ignore);

#endif
