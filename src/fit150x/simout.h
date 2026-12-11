/*
 * simout.h - Verilog netlist and SDF timing file of the fitted ATF1502 /
 * ATF1504 / ATF1508 design (-str Verilog_sim, timing_netlist).
 */
#ifndef FIT150X_SIMOUT_H
#define FIT150X_SIMOUT_H

#include "fit_types.h"

/* Writes <out_base>.vo, the netlist of the programmed device in the cells
 * of atf150x_cells.v, and with g_opt.verilog_sim 2 <out_base>.sdo, the
 * delays of its cell instances from the timing model (timing.h).  Takes
 * the fuse image g_jed_map after jed_write_file, the placement `slots`
 * and the routing `uim` (as timing_write_report).  Returns 0 when a file
 * cannot be written. */
int simout_write(const char *out_base, FitEntity *ent, FitList *slots, FitList *uim);

#endif /* FIT150X_SIMOUT_H */
