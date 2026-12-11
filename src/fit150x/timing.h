/*
 * timing.h - delay model of the ATF1502 / ATF1504 / ATF1508 fitter.
 *
 * The parameters are those of the internal timing model of the data
 * sheets (input, switch matrix, logic array, register and output delays),
 * one table per device and technology with one column per speed grade.
 * timing.c sums them along the paths of the fitted design; the .fit report
 * prints the worst pin-to-pin delays (timing_write_report).  The same
 * tables and path rules are meant for netlist and SDF writers.
 *
 * A parameter the data sheet does not give is FIT_T_NA.
 */
#ifndef FIT150X_TIMING_H
#define FIT150X_TIMING_H

#include <stdio.h>

#include "fit_types.h"

#define FIT_T_NA (-1.0)

/* Internal parameters of one speed grade, in ns (maximum values; t_h and
 * t_fh are minimum values). */
typedef struct FitTimingParams {
    double t_in;        /* input pad and buffer delay (dedicated inputs) */
    double t_io;        /* I/O input pad and buffer delay */
    double t_fin;       /* fast input delay (I/O pin to register) */
    double t_sexp;      /* foldback term delay */
    double t_pexp;      /* cascade logic delay, per macrocell step */
    double t_lad;       /* logic array delay */
    double t_lac;       /* logic control delay (product-term reset, preset) */
    double t_ioe;       /* internal output enable delay (product-term OE) */
    double t_od1;       /* output buffer and pad delay: fast slew, VCCIO 5.0 V */
    double t_od2;       /* fast slew, VCCIO 3.3 V */
    double t_od3;       /* slow slew */
    double t_zx1;       /* output buffer enable delay: fast slew, VCCIO 5.0 V */
    double t_zx2;       /* fast slew, VCCIO 3.3 V */
    double t_zx3;       /* slow slew */
    double t_xz;        /* output buffer disable delay */
    double t_su;        /* register setup time */
    double t_h;         /* register hold time */
    double t_fsu;       /* register setup time of the fast input */
    double t_fh;        /* register hold time of the fast input */
    double t_rd;        /* register delay (clock to register output) */
    double t_comb;      /* combinational delay (macrocell output, no register) */
    double t_ic;        /* array clock delay (product-term clock) */
    double t_en;        /* register enable time (product-term clock enable) */
    double t_glob;      /* global control delay (global clock, clear, OE) */
    double t_pre;       /* register preset time */
    double t_clr;       /* register clear time */
    double t_uim;       /* switch matrix delay */
    double t_rpa;       /* reduced-power adder (t_lad, t_lac, t_ic, t_sexp;
                           t_en where the device says so) */
    double t_ch, t_cl;  /* global clock high and low time (minimum) */
    double t_ach, t_acl; /* array clock high and low time (minimum) */
    /* external parameters, for the report and the checks of the tables */
    double x_pd1;       /* input or feedback to non-registered output */
    double x_su;        /* global clock setup time */
    double x_h;         /* global clock hold time */
    double x_cop;       /* global clock to output delay */
    double x_asu;       /* array clock setup time */
    double x_ah;        /* array clock hold time */
    double x_acop;      /* array clock output delay */
    double x_fmax;      /* maximum clock frequency, MHz */
} FitTimingParams;

typedef struct FitTimingGrade {
    int ns;             /* speed grade: the -N of the part number */
    FitTimingParams p;
} FitTimingGrade;

enum FitTimingTech { FIT_TECH_AS = 0, FIT_TECH_ASV = 1, FIT_TECH_BE = 2 };

/* The output buffer variant: tOD1/tZX1 or tOD2/tZX2 for fast slew. */
enum FitTimingVccio { FIT_VCCIO_50 = 1, FIT_VCCIO_33 = 2 };

typedef struct FitTimingDevice {
    enum FitDevice device;
    enum FitTimingTech tech;
    const char *name;               /* "ATF1502AS(L)" */
    enum FitTimingVccio vccio;      /* the I/O supply the delays are taken for
                                       unless timing_vccio names one */
    int rpa_en;                     /* tRPA also adds to tEN */
    const FitTimingGrade *grades;   /* fastest first */
    int n_grades;
} FitTimingDevice;

/* The table of a device and technology, NULL when there is none yet. */
const FitTimingDevice *timing_device(enum FitDevice device, enum FitTimingTech tech);

/* The speed grade `ns` of the table, or its fastest grade when ns is 0 or
 * names no grade of the table (*exact is then 0). */
const FitTimingGrade *timing_grade(const FitTimingDevice *dev, int ns, int *exact);

/* Output buffer delays of one output: `fast` is the slew rate.  The
 * returned value is FIT_T_NA when the data sheet gives none. */
double timing_output_delay(const FitTimingParams *p, enum FitTimingVccio vccio, int fast);
double timing_enable_delay(const FitTimingParams *p, enum FitTimingVccio vccio, int fast);

/* The technology of the current run: ASV or BE when -tech (or PROPERTY
 * ATMEL tech) of the extended mode names it, AS otherwise.  The legacy
 * mode has no technology option and is always AS. */
enum FitTimingTech timing_current_tech(void);

/* "Path Delays" section of the .fit report for the fitted design: the
 * fuse image g_jed_map, the placement `slots` (g_fit_slots) and the
 * routing `uim` (g_fit_uim_slots).  Starts with two line ends and ends
 * with one. */
void timing_write_report(FILE *f, FitEntity *ent, FitList *slots, FitList *uim);

#endif /* FIT150X_TIMING_H */
