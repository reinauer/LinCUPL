/* Read an EDIF netlist with the shared reader (edif.h) and lower its
 * primitive instances into a fitter entity. */
#include "edif_priv.h"

int edif_read(FILE *file, FitEntity **entity, FitList *params)
{
    EdRead *r = util_calloc(1, sizeof(*r));
    EdFit *fit = util_calloc(1, sizeof(*fit));
    int success = 0;
    ed_init(r, file, g_in_name ? g_in_name : "input", g_msg);
    r->max_ports = 256;
    r->ports_error = "too many package ports for an ATF150x device";
    r->client = fit;
    *entity = NULL;
    if (setjmp(r->failed) == 0) {
        ed_load(r);
        ed_lower(r, params);
        *entity = fit->entity;
        fit->entity = NULL;
        success = 1;
    }
    entity_free(&fit->entity);
    if (fit->pin_file)
        fclose(fit->pin_file);
    list_free_all(&fit->library, lib_gate_free);
    lib_header_free(&fit->lib_header);
    ed_release(r);
    free(fit);
    free(r);
    return success;
}
