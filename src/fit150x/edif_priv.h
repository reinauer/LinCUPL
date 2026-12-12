/* Lowering of EDIF 2 0 0 netlists (edif.h) into the fitter's entity. */
#ifndef FIT150X_EDIF_PRIV_H
#define FIT150X_EDIF_PRIV_H

#include "edif.h"
#include "tt_priv.h"

/* The fitter's state while it lowers a netlist (EdRead.client). */
typedef struct EdFit {
    FitList *library;
    FitLibHeader *lib_header;
    FitEntity *entity;
    FILE *pin_file;
    int next_id;
} EdFit;

#define ED_FIT(r) ((EdFit *)(r)->client)

/* Port names are mapped to fitter names in place. */
_Static_assert(sizeof(((EdTop *)0)->mapped) == FIT_NAME_MAX,
               "EdTop.mapped must hold a fitter name");

void ed_lower(EdRead *r, FitList *params);

#endif
