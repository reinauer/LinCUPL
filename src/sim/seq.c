/* SPDX-License-Identifier: BSD-2-Clause
 * Copyright (c) 2026, LinCUPL team
 *
 * Backend-independent front end of the sequential models: argument
 * checks, the unknown-value policy and load-time facts such as names.
 */
#include "seq.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct sim_seq_model {
    void *context;
    const sim_seq_ops_t *ops;
    int combinational;
    char reason[160];
    char *names[SIM_TRUTH_PINS];
    unsigned char low[SIM_TRUTH_PINS];
    unsigned char clock[SIM_TRUTH_PINS];
};

sim_seq_model_t *sim_seq_create(void *context, const sim_seq_ops_t *ops)
{
    sim_seq_model_t *model = calloc(1, sizeof(*model));
    if (model) {
        model->context = context;
        model->ops = ops;
        snprintf(model->reason, sizeof(model->reason), "combinational admission was not checked");
    }
    return model;
}

void sim_seq_set_combinational(sim_seq_model_t *m, int combinational, const char *reason)
{
    m->combinational = combinational;
    snprintf(m->reason, sizeof(m->reason), "%s", combinational ? "" : reason);
}

int sim_seq_set_pin_name(sim_seq_model_t *m, unsigned pin, const char *name, int active_low)
{
    if (!pin || pin >= SIM_TRUTH_PINS) return 0;
    size_t len = strlen(name);
    char *copy = malloc(len + 1);
    if (!copy) return 0;
    memcpy(copy, name, len + 1);
    free(m->names[pin]);
    m->names[pin] = copy;
    m->low[pin] = active_low != 0;
    return 1;
}

void sim_seq_set_clock(sim_seq_model_t *m, unsigned pin)
{
    if (pin && pin < SIM_TRUTH_PINS) m->clock[pin] = 1;
}

int sim_seq_is_clock(const sim_seq_model_t *m, unsigned pin)
{
    return pin < SIM_TRUTH_PINS && m->clock[pin];
}

const char *sim_seq_pin_name(const sim_seq_model_t *m, unsigned pin, int *active_low)
{
    const char *name = pin < SIM_TRUTH_PINS ? m->names[pin] : NULL;
    if (active_low) *active_low = name ? m->low[pin] : 0;
    return name;
}

int sim_seq_combinational(const sim_seq_model_t *m, char *reason, size_t size)
{
    if (reason && size) snprintf(reason, size, "%s", m->reason);
    return m->combinational;
}

const sim_truth_t *sim_seq_pins(const sim_seq_model_t *m)
{ return m->ops->pins(m->context); }
size_t sim_seq_state_size(const sim_seq_model_t *m)
{ return m->ops->size(m->context); }
void sim_seq_initial(sim_seq_model_t *m, unsigned char *s)
{ m->ops->initial(m->context, s); }

int sim_seq_step(sim_seq_model_t *m, const unsigned char *s,
                 const unsigned char *in, unsigned char *next,
                 unsigned char *out, char *error, size_t size)
{
    const sim_truth_t *pins = sim_seq_pins(m);
    for (unsigned i = 0; i < pins->ninputs; i++) {
        if (in[pins->inputs[i]] > 1) {
            snprintf(error, size, "P%u requires a binary input", pins->inputs[i]);
            return 0;
        }
    }
    return sim_seq_step_ex(m, s, next, in, 0, out, NULL, error, size);
}

int sim_seq_step_ex(sim_seq_model_t *m, const unsigned char *state,
                    unsigned char *next, const unsigned char *drive,
                    unsigned flags, unsigned char *outputs,
                    unsigned char *status, char *error, size_t size)
{
    const sim_truth_t *pins = sim_seq_pins(m);
    unsigned char local[SIM_TRUTH_PINS];
    if (!status) status = local;
    if (flags & ~(unsigned)(SIM_SEQ_ALLOW_UNKNOWN | SIM_SEQ_DRIVE_OUTPUTS)) {
        snprintf(error, size, "invalid step flags");
        return 0;
    }
    for (unsigned i = 0; i < pins->ninputs; i++) {
        unsigned p = pins->inputs[i];
        if (drive[p] > 1 && drive[p] != SIM_SEQ_X) {
            snprintf(error, size, "P%u: drive an input with 0, 1 or X", p);
            return 0;
        }
    }
    if (flags & SIM_SEQ_DRIVE_OUTPUTS) {
        for (unsigned i = 0; i < pins->noutputs; i++) {
            unsigned p = pins->outputs[i];
            if (drive[p] > 1 && drive[p] != SIM_SEQ_X && !SIM_SEQ_UNDRIVEN_CODE(drive[p])) {
                snprintf(error, size, "P%u: drive an output pin with 0, 1, X, Z, H or *", p);
                return 0;
            }
        }
    }
    memset(status, 0, SIM_TRUTH_PINS);
    if (!m->ops->step(m->context, state, next, drive, flags, outputs, status, error, size))
        return 0;
    if (flags & SIM_SEQ_DRIVE_OUTPUTS) {
        for (unsigned i = 0; i < pins->noutputs; i++) {
            unsigned p = pins->outputs[i];
            if (!SIM_SEQ_UNDRIVEN_CODE(drive[p]) && outputs[p] != 'Z') {
                status[p] |= SIM_SEQ_CONFLICT;
                outputs[p] = 'X';
            }
        }
    }
    if (flags & SIM_SEQ_ALLOW_UNKNOWN) return 1;
    for (unsigned i = 0; i < pins->noutputs; i++) {
        unsigned p = pins->outputs[i];
        if (status[p] & SIM_SEQ_CONFLICT) {
            snprintf(error, size, "P%u is driven from outside while its output is enabled", p);
            return 0;
        }
        if (outputs[p] == 'X') {
            snprintf(error, size, "P%u is indeterminate in a reachable state", p);
            return 0;
        }
    }
    return 1;
}

void sim_seq_free(sim_seq_model_t *m)
{
    if (!m) return;
    m->ops->free(m->context);
    for (unsigned p = 0; p < SIM_TRUTH_PINS; p++) free(m->names[p]);
    free(m);
}
unsigned sim_seq_storage_count(const sim_seq_model_t *m)
{ return m->ops->storage_count(m->context); }
int sim_seq_storage(const sim_seq_model_t *m, unsigned i, char *name,
                    size_t size, unsigned char *powerup)
{ return m->ops->storage(m->context, i, name, size, powerup); }
int sim_seq_preload(sim_seq_model_t *m, unsigned char *s,
                    unsigned i, unsigned value)
{ return value <= 1 && !s[0] && m->ops->set_storage(m->context, s, i, (int)value); }
int sim_seq_storage_value(const sim_seq_model_t *m, const unsigned char *s, unsigned i)
{ return i < sim_seq_storage_count(m) ? m->ops->storage_value(m->context, s, i) : 0; }
int sim_seq_set_storage(sim_seq_model_t *m, unsigned char *s, unsigned i, int value)
{
    if (value != 0 && value != 1 && value != SIM_SEQ_X) return 0;
    return i < sim_seq_storage_count(m) && m->ops->set_storage(m->context, s, i, value);
}
