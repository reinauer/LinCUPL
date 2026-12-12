/* SPDX-License-Identifier: BSD-2-Clause
 * Copyright (c) 2026, LinCUPL team
 *
 * xc95_net.c - netlist storage.
 */
#include "xc95_net.h"

#include <stdlib.h>
#include <string.h>

static void *grow(void *p, size_t n, size_t size)
{
    void *q = realloc(p, n * size);
    if (!q) {
        fprintf(stderr, "xc95fit: out of memory\n");
        exit(2);
    }
    return q;
}

void xnet_init(XNet *net)
{
    memset(net, 0, sizeof(*net));
}

void xnet_free(XNet *net)
{
    for (int i = 0; i < net->n_sig; i++) free(net->sig[i].name);
    for (int i = 0; i < net->n_node; i++) {
        XNode *n = &net->node[i];
        xcover_free(&n->sum);
        xcover_free(&n->xor_pt);
        for (int k = 0; k < XC_COUNT; k++) xcover_free(&n->c[k].pt);
    }
    free(net->sig);
    free(net->node);
    free(net->source);
    xnet_init(net);
}

int xnet_add_sig(XNet *net, const char *name, int kind)
{
    if (net->n_sig == net->cap_sig) {
        net->cap_sig = net->cap_sig ? net->cap_sig * 2 : 64;
        net->sig = grow(net->sig, (size_t)net->cap_sig, sizeof(XSig));
    }
    XSig *s = &net->sig[net->n_sig];
    memset(s, 0, sizeof(*s));
    size_t len = strlen(name);
    s->name = grow(NULL, len + 1, 1);
    memcpy(s->name, name, len + 1);
    s->kind = kind;
    s->node = -1;
    return net->n_sig++;
}

int xnet_add_node(XNet *net, int sig, int kind)
{
    if (net->n_node == net->cap_node) {
        net->cap_node = net->cap_node ? net->cap_node * 2 : 64;
        net->node = grow(net->node, (size_t)net->cap_node, sizeof(XNode));
    }
    XNode *n = &net->node[net->n_node];
    memset(n, 0, sizeof(*n));
    n->sig = sig;
    n->kind = kind;
    n->f = XBDD_FALSE;
    for (int k = 0; k < XC_COUNT; k++) n->ctl[k] = n->orig_ctl[k] = XBDD_NONE;
    net->sig[sig].node = net->n_node;
    return net->n_node++;
}

int xnet_find_sig(const XNet *net, const char *name)
{
    for (int i = 0; i < net->n_sig; i++)
        if (!strcmp(net->sig[i].name, name)) return i;
    return -1;
}
