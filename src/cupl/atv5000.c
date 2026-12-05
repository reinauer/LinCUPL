/*
 * atv5000.c - device specific product-term placement: ATV5000 (local and
 * global product terms of a macrocell) and the quadrant check of the EP1800.
 */
#include "fusemap.h"
#include "atv5000.h"

/* ep1800 pins and nodes with the quadrant they belong to ('i' = global input) */
static const struct { int32_t pin; char quadrant; } k_ep1800_pins[0x50] = {
    { 14, 'i' },
    { 15, 'i' },
    { 16, 'i' },
    { 17, 'i' },
    { 19, 'i' },
    { 20, 'i' },
    { 21, 'i' },
    { 22, 'i' },
    { 48, 'i' },
    { 49, 'i' },
    { 50, 'i' },
    { 51, 'i' },
    { 53, 'i' },
    { 54, 'i' },
    { 55, 'i' },
    { 56, 'i' },
    { 2, 'a' },
    { 3, 'a' },
    { 4, 'a' },
    { 5, 'a' },
    { 6, 'a' },
    { 7, 'a' },
    { 8, 'a' },
    { 9, 'a' },
    { 10, 'a' },
    { 11, 'a' },
    { 12, 'a' },
    { 13, 'a' },
    { 69, 'a' },
    { 70, 'a' },
    { 71, 'a' },
    { 72, 'a' },
    { 23, 'b' },
    { 24, 'b' },
    { 25, 'b' },
    { 26, 'b' },
    { 27, 'b' },
    { 28, 'b' },
    { 29, 'b' },
    { 30, 'b' },
    { 31, 'b' },
    { 32, 'b' },
    { 33, 'b' },
    { 34, 'b' },
    { 73, 'b' },
    { 74, 'b' },
    { 75, 'b' },
    { 76, 'b' },
    { 36, 'c' },
    { 37, 'c' },
    { 38, 'c' },
    { 39, 'c' },
    { 40, 'c' },
    { 41, 'c' },
    { 42, 'c' },
    { 43, 'c' },
    { 44, 'c' },
    { 45, 'c' },
    { 46, 'c' },
    { 47, 'c' },
    { 77, 'c' },
    { 78, 'c' },
    { 79, 'c' },
    { 80, 'c' },
    { 57, 'd' },
    { 58, 'd' },
    { 59, 'd' },
    { 60, 'd' },
    { 61, 'd' },
    { 62, 'd' },
    { 63, 'd' },
    { 64, 'd' },
    { 65, 'd' },
    { 66, 'd' },
    { 67, 'd' },
    { 68, 'd' },
    { 81, 'd' },
    { 82, 'd' },
    { 83, 'd' },
    { 84, 'd' },
};

#define LOCAL_WIDTH 0x50        /* fuses of a local (quadrant) product term */
#define GLOBAL_WIDTH 0xb8       /* fuses of a global product term */
#define IO_MODE_BASE 0x27b40
#define IO_MODE_STRIDE 9
#define IO_CELL_COUNT 52


static int32_t s_cells[V5000_CELLS][7];     /* working copy of the table */
static uint8_t s_secondary_used[IO_CELL_COUNT];
static uint8_t s_primary_used[IO_CELL_COUNT];
static uint8_t s_bus_used[IO_CELL_COUNT];

void dev_reset(void)
{
    memcpy(s_cells, v5000_cells, sizeof(s_cells));
    memset(s_secondary_used, 0, sizeof(s_secondary_used));
    memset(s_primary_used, 0, sizeof(s_primary_used));
    memset(s_bus_used, 0, sizeof(s_bus_used));
}

/* Index of the cell of a pin in s_cells, or -1.  The pin column is never
 * changed; the table ends with pin 0xfffe in its last entry. */
static int cell_index(unsigned pin)
{
    for (int i = 0; i < V5000_CELLS && ((unsigned)s_cells[i][VC_PIN] & 0xffff) != 0xfffe; i++) {
        if (((unsigned)s_cells[i][VC_PIN] & 0xffff) == pin) {
            return i;
        }
    }
    return -1;
}

/* Quadrant of a pin (5 for pins outside the quadrants), or -1 */
static int quadrant_of(unsigned pin)
{
    int i = cell_index(pin);
    return i < 0 ? -1 : s_cells[i][VC_QUADRANT];
}

/* Mode word of a cell.  Some are addressed relative to another cell; an
 * index outside the table gives a scratch word. */
static int32_t *cell_mode(int index)
{
    static int32_t outside;
    if (index < 0 || index >= V5000_CELLS) {
        return &outside;
    }
    return &s_cells[index][VC_MODE];
}

/* Mode word of I/O cell io, counted from the cell of pin 4 */
static int32_t *io_cell_mode(int io)
{
    int base = cell_index(4);
    return cell_mode(base < 0 || io < 0 || io >= IO_CELL_COUNT ? -1 : base + io);
}

static int term_is_false(const uint16_t *care, const uint16_t *val)
{
    return (term_bit(care, 0) && term_bit(val, 0)) || (term_bit(care, 1) && !term_bit(val, 1));
}

/* Regional feedback columns name registers in the consumer's quadrant.
 * Check their owners before any output file can contain a misrouted map. */
int v5000_check_feedback(void)
{
    int bad = 0;
    for (int a = 0; a < g.nor_arrays; a++) {
        for (const equation_t *eq = g.or_arrays[a].eq; eq != NULL; eq = eq->next) {
            const symbol_t *owner = &g.syms[eq->symbol];
            int own = quadrant_of(owner->pin);
            for (int t = 0; t < eq->nterms; t++) {
                const uint16_t *care = TERM_CARE(eq, t);
                if ((care[0] & TERM_DELETED) || term_is_false(care, TERM_VAL(eq, t))) {
                    continue;
                }
                for (int i = 2; i < g.nsyms; i++) {
                    const symbol_t *s = &g.syms[i];
                    if (!term_bit(care, i) || s->pin_index < 0) {
                        continue;
                    }
                    const uint8_t *p = pin_rec(s->pin_index);
                    unsigned pin = rd16(p + PIN_NUMBER);
                    int other = quadrant_of(pin);
                    int io = cell_index(pin) - cell_index(4);
                    if (io >= 0 && io < IO_CELL_COUNT && s_bus_used[io] &&
                        (p[PIN_TRUE_COL] >= LOCAL_WIDTH || p[PIN_COMP_COL] >= LOCAL_WIDTH)) {
                        report_from_to_error(ERR_PINNODE_CONFLICT, s, owner);
                        bad++;
                    }
                    if (p[PIN_TRUE_COL] < LOCAL_WIDTH && p[PIN_COMP_COL] < LOCAL_WIDTH &&
                        other != 5 && other != own) {
                        report_from_to_error(ERR_LOCAL_FEEDBACK, s, owner);
                        bad++;
                    }
                }
            }
        }
    }
    return bad;
}

/* Can the term be a local term of the macrocell's quadrant?
 * Returns 0 if it needs a global term. */
static int term_is_local(const uint16_t *care, int owner_index)
{
    const symbol_t *owner = &g.syms[owner_index];
    int local = 1;
    if (node16(owner->or_index, NODE_MAX_TERMS) == 1 && node8(owner->or_index, NODE_ROW_WIDTH) == GLOBAL_WIDTH) {
        return 0;
    }
    if (term_bit(care, 0) || term_bit(care, 1)) {
        return 1;
    }
    for (int i = 0; i < g.nsyms; i++) {
        if (!term_bit(care, i)) {
            continue;
        }
        const symbol_t *s = &g.syms[i];
        if (s->pin_index < 0) {
            report_symbol_error(1008, s);
            continue;
        }
        const uint8_t *p = pin_rec(s->pin_index);
        if (p[PIN_TRUE_COL] >= LOCAL_WIDTH || p[PIN_COMP_COL] >= LOCAL_WIDTH) {
            local = 0;
        }
    }
    return local;
}

/* Give the cell the larger of its two term configurations */
static void enlarge_cell(int idx, int nlocal, int nglobal)
{
    int32_t *c = s_cells[idx];
    int32_t *mode = ((unsigned)c[VC_PIN] & 0xffff) < 0x44 ? &c[VC_MODE] : cell_mode(idx - 128);
    if (nglobal < 4 && nglobal + nlocal < 10) {
        c[VC_GLOBAL] = 3;
        c[VC_LOCAL] = 6;
        c[VC_LAYOUT] = 3;
        *mode = 0;
        c[VC_FUSE] -= 0xf0;
    } else {
        c[VC_GLOBAL] = 4;
        c[VC_LOCAL] = 9;
        c[VC_LAYOUT] = 4;
        *mode = 2;
        if (((unsigned)c[VC_PIN] & 0xffff) < 0x44) {
            c[VC_FUSE] -= 0xf0;
        }
    }
}

/* Choose the term configuration of the cells an array feeds */
static int route_array(const or_array_t *oa)
{
    for (const equation_t *eq = oa->eq; eq != NULL; eq = eq->next) {
        if (eq->nterms == 0 || node8(oa->sym->or_index, NODE_B24) == 3) {
            continue;
        }
        const symbol_t *s = &g.syms[eq->symbol];
        int nglobal = 0;
        int nlocal = 0;
        for (int t = 0; t < eq->nterms; t++) {
            if (term_is_local(TERM_CARE(eq, t), eq->symbol)) {
                nlocal++;
            } else {
                nglobal++;
            }
        }
        int idx = cell_index(s->pin);
        if (idx < 0) {
            continue;       /* pin without a cell */
        }
        int32_t *c = s_cells[idx];
        int io = idx - cell_index(4);
        if (io >= 0 && io < IO_CELL_COUNT && s_bus_used[io]) {
            /* B drives the universal bus independently. The pad must
             * use Q1, with A as its only available data sum. */
            if (node8(s->node_index, NODE_EXT) == 0 || s_primary_used[io]) {
                report_symbol_error(ERR_PINNODE_CONFLICT, s);
                return 0;
            }
            if (nglobal > 1 || nlocal + nglobal > 4) {
                report_symbol_error(ERR_TOO_MANY_PTERMS, s);
                return 0;
            }
            c[VC_FUSE] = v5000_cells[idx][VC_FUSE] - 3 * LOCAL_WIDTH;
            c[VC_LOCAL] = 3;
            c[VC_GLOBAL] = 1;
            c[VC_LAYOUT] = 1;
            c[VC_MODE] = 1;
            continue;
        }
        if (io >= 0 && io < IO_CELL_COUNT && s_primary_used[io]) {
            /* A belongs to the buried Q1. The pad can use B, or B+C if
             * the secondary register has not reserved C. */
            if (node8(s->node_index, NODE_EXT) != 0) {
                report_symbol_error(ERR_PINNODE_CONFLICT, s);
                return 0;
            }
            int combine_c = nglobal > 2 || nlocal + nglobal > 5;
            if (nglobal > 3 || nlocal + nglobal > 9 ||
                (combine_c && s_secondary_used[io])) {
                report_symbol_error(ERR_TOO_MANY_PTERMS, s);
                return 0;
            }
            c[VC_FUSE] = v5000_cells[idx][VC_FUSE];
            c[VC_LOCAL] = combine_c ? 6 : 3;
            c[VC_GLOBAL] = combine_c ? 3 : 2;
            c[VC_LAYOUT] = combine_c ? 6 : 0;
            c[VC_MODE] = combine_c ? 3 : 1;
            continue;
        }
        /* Q2 owns all of sum C, even if its equation uses fewer than four
         * terms. Enlarging Q1 into unused C rows would also change Q2. */
        if (io >= 0 && io < IO_CELL_COUNT && s_secondary_used[io] &&
            (nglobal > 3 || nlocal + nglobal > 9)) {
            report_symbol_error(ERR_TOO_MANY_PTERMS, s);
            return 0;
        }
        int fixed = node8(s->node_index, NODE_EXT) == 0 || node16(s->node_index, NODE_NUMBER) > 0x41;
        if (!fixed && nglobal <= 1 && nglobal + nlocal <= 4) {
            c[VC_FUSE] -= 0xf0;
            c[VC_LAYOUT] = 1;
            c[VC_GLOBAL] = 1;
            c[VC_LOCAL] = 3;
        } else if (!fixed && nglobal == 2 && nlocal + 2 <= 9) {
            c[VC_GLOBAL] = 3;
            c[VC_LOCAL] = 6;
            c[VC_LAYOUT] = 3;
            c[VC_MODE] = 0;
            c[VC_FUSE] -= 0xf0;
        } else if (c[VC_GLOBAL] < nglobal || c[VC_GLOBAL] + c[VC_LOCAL] < nglobal + nlocal) {
            enlarge_cell(idx, nlocal, nglobal);
        }
    }
    return 1;
}

/* First fuse of the next free global term of a cell */
static uint32_t next_global_row(int idx, const symbol_t *s)
{
    int32_t *c = s_cells[idx];
    uint32_t base = node32(s->or_index, NODE_ROW_FUSE);
    int offset;
    switch (c[VC_LAYOUT]) {
    case 0:
        c[VC_GLOBAL]--;
        offset = (1 - c[VC_GLOBAL]) + 1;
        break;
    case 1:
    case 2:
        c[VC_GLOBAL]--;
        offset = 0;
        break;
    case 3:
        c[VC_GLOBAL]--;
        offset = 2 - c[VC_GLOBAL];
        break;
    case 4:
    case 6:                    /* B+C starts one universal row after A */
        c[VC_GLOBAL]--;
        offset = 3 - c[VC_GLOBAL];
        break;
    case 5:
        c[VC_GLOBAL]--;
        offset = 1 - c[VC_GLOBAL];
        break;
    default:
        return (uint32_t)idx * 7;
    }
    return base + (uint32_t)(offset * GLOBAL_WIDTH);
}

/* First fuse of the next free local term of a cell */
static uint32_t next_local_row(int idx)
{
    int32_t *c = s_cells[idx];
    int first;
    switch (c[VC_LAYOUT]) {
    case 0:
    case 1:
    case 5:
        first = 2;
        break;
    case 2:
        first = 3;
        break;
    case 3:
    case 6:
        first = 5;
        break;
    case 4:
        first = 8;
        break;
    default:
        return (uint32_t)idx * 7;
    }
    c[VC_LOCAL]--;
    return (uint32_t)((first - c[VC_LOCAL]) * LOCAL_WIDTH + c[VC_FUSE]);
}

/* Row for the next term of a list; *local is cleared when a
 * local term has to use a global row.  Returns -1 if the cell is full. */
static int64_t next_row(int owner_index, int *local)
{
    const symbol_t *s = &g.syms[owner_index];
    int idx = cell_index(s->pin);
    if (idx < 0) {
        fatal_error(1026, "");
    }
    if (*local == 0 && s_cells[idx][VC_GLOBAL] > 0) {
        return next_global_row(idx, s);
    }
    if (*local != 0) {
        if (s_cells[idx][VC_LOCAL] > 0) {
            return next_local_row(idx);
        }
        if (s_cells[idx][VC_GLOBAL] > 0) {
            *local = 0;
            return next_global_row(idx, s);
        }
    }
    report_symbol_error(ERR_TOO_MANY_PTERMS, s);
    return -1;
}

/* Blow the fuses of a local or global product term */
static void blow_v5000_term(const uint16_t *care, const uint16_t *val, int owner_index, uint32_t fuse, int local)
{
    uint8_t row[256];
    uint8_t old[256];
    int width = local ? LOCAL_WIDTH : GLOBAL_WIDTH;
    if (row_state.stride > 200) {
        fatal_error(1025, "");
    }
    if (term_is_false(care, val)) {
        for (int i = 0; i < width; i++) {
            set_fuse(fuse + (uint32_t)i, 0);
        }
        return;
    }
    memset(row, 1, sizeof(row));
    if (term_bit(care, 0) || term_bit(care, 1)) {
        write_fuse_row(row, fuse, width);
        return;
    }
    if (row_state.fuse > attr32(ATTR_NFUSES)) {
        return;
    }
    int untouched = read_fuse_row(old, fuse, width);
    for (int i = 0; i < g.nsyms; i++) {
        if (!term_bit(care, i)) {
            continue;
        }
        const symbol_t *s = &g.syms[i];
        if (s->pin_index < 0) {
            report_symbol_error(1008, s);
            continue;
        }
        const uint8_t *p = pin_rec(s->pin_index);
        if (term_bit(val, i) == input_inverted(i, s->pin_index)) {
            row[p[PIN_TRUE_COL]] = 1;
            row[p[PIN_COMP_COL]] = 0;
        } else {
            row[p[PIN_TRUE_COL]] = 0;
            row[p[PIN_COMP_COL]] = 1;
        }
    }
    if (!untouched && memcmp(row, old, (size_t)width) != 0) {
        report_symbol_error(ERR_PINNODE_CONFLICT, &g.syms[owner_index]);
    }
    write_fuse_row(row, fuse, width);
}

/* Internal register numbering reverses in the first and third quadrants.
 * Its D-mode selector identifies the physical I/O cell (0 to IO_CELL_COUNT - 1,
 * counted from the cell of pin 4) without relying on the order of the node
 * records or the placement table. */
static int register_io_cell(unsigned pin)
{
    for (int i = 0; i < nnodes(); i++) {
        if (node16(i, NODE_NUMBER) != pin || node8(i, NODE_EXT) != 1) {
            continue;
        }
        uint32_t fuse = node32(i, NODE_ROW_FUSE);
        if (fuse >= IO_MODE_BASE && fuse < IO_MODE_BASE + IO_CELL_COUNT * IO_MODE_STRIDE) {
            return (int)((fuse - IO_MODE_BASE) / IO_MODE_STRIDE);
        }
    }
    fatal_error(1026, "internal register cell");
    return -1;
}

/* Place the product terms of an array in its macrocell */
static void place_array(or_array_t *oa)
{
    int orn = oa->sym->or_index;
    row_state.and_width = (int)node8(orn, NODE_ROW_WIDTH);
    if (row_state.and_width == 0) {
        return;
    }
    int split = (int)node8(orn, NODE_SPLIT_TERMS);
    row_state.or_width = (int)node8(orn, NODE_OR_WIDTH);
    row_state.fuse = node32(orn, NODE_ROW_FUSE);
    row_state.second = (uint32_t)((row_state.and_width + row_state.or_width) * split) + row_state.fuse;
    row_state.or_fuse = 0;
    row_state.stride = row_state.and_width;
    int placed = 0;
    for (equation_t *eq = oa->eq; eq != NULL; eq = eq->next) {
        check_macrocell(eq->symbol);
        if (eq->nterms == 0) {
            continue;
        }
        const symbol_t *s = &g.syms[eq->symbol];
        unsigned number = node16(s->node_index, NODE_NUMBER);
        if (number > 0xc4) {
            *io_cell_mode(register_io_cell(number - IO_CELL_COUNT)) = 1;
        }
        if (number < 0x91 && number > 0x5c) {
            *io_cell_mode(register_io_cell(number)) &= ~2;
        }
        if (number < 0xc5 && number > 0x90) {
            *io_cell_mode(register_io_cell(number)) |= 1;
        }
        if (node8(orn, NODE_B24) == 3) {
            placed++;
            continue;
        }
        /* after "global feedback in local product term" t is not advanced:
         * the remaining passes of the loop look at the same term again.
         * This is deliberate; the error messages and the term count checked
         * below depend on it. */
        int t = 0;
        for (int pass = 0; pass < eq->nterms; pass++) {
            uint16_t *care = TERM_CARE(eq, t);
            if (!(care[0] & TERM_DELETED)) {
                placed++;
                int local = term_is_local(care, eq->symbol);
                if (local == 0 && node8(orn, NODE_ROW_WIDTH) == LOCAL_WIDTH) {
                    report_symbol_error(ERR_GLOBAL_FEEDBACK, s);
                    continue;
                }
                int64_t fuse;
                if (node16(orn, NODE_MAX_TERMS) == 1) {
                    fuse = node32(orn, NODE_ROW_FUSE);
                } else {
                    fuse = next_row(eq->symbol, &local);
                }
                if (fuse != -1) {
                    blow_v5000_term(care, TERM_VAL(eq, t), eq->symbol, (uint32_t)fuse, local);
                }
            }
            if (care[0] & TERM_SPLIT) {
                row_state.fuse = row_state.second;
            }
            t++;
        }
    }
    if (oa->nterms != placed) {
        fatal_error(1006, "");
    }
}

/* Mode fuses of the cells of pins 4 to 65 */
static void write_cell_modes(void)
{
    uint32_t fuse = IO_MODE_BASE;
    int base = cell_index(4);
    if (base < 0 || base >= V5000_CELLS) {
        return;
    }
    for (int io = 0; io < IO_CELL_COUNT && base + io < V5000_CELLS &&
                     ((unsigned)s_cells[base + io][VC_PIN] & 0xffff) < 0x42;
         io++, fuse += IO_MODE_STRIDE) {
        unsigned mode = (unsigned)s_cells[base + io][VC_MODE] & 0xff;
        set_fuse(fuse, mode & 1);
        set_fuse(fuse + 3, (mode >> 1) & 1);
        if (s_bus_used[io]) {
            /* The independent B bus is selected only in registered-pad
             * mode, including when the pad itself is unused. */
            set_fuse(fuse + 6, 0);
        }
    }
}

/* The regional clock is gated by the clock product term. A register with
 * no CK or CE equation needs a true term and the regional-clock selector,
 * just as if its CE equation had explicitly been written constant true. */
static void write_default_clocks(void)
{
    uint8_t row[GLOBAL_WIDTH];
    memset(row, 1, sizeof(row));
    for (int i = 0; i < g.nsyms; i++) {
        const symbol_t *s = &g.syms[i];
        if (!(s->flags & 0x40) || s->node_index < 0) {
            continue;
        }
        unsigned ext = node8(s->node_index, NODE_EXT);
        if (ext != 1 && ext != 0x1b) {
            continue;
        }
        for (int ce = 0; ce < nnodes(); ce++) {
            if (node16(ce, NODE_NUMBER) != s->pin || node8(ce, NODE_EXT) != 0x1f) {
                continue;
            }
            unsigned array = node16(ce, NODE_ARRAY);
            if (array >= (unsigned)g.nor_arrays || g.or_arrays[array].eq != NULL) {
                continue;
            }
            for (int term = 0; term < nnodes(); term++) {
                if (node16(term, NODE_ARRAY) == array && node8(term, NODE_EXT) == 0x0e) {
                    unsigned width = node8(term, NODE_ROW_WIDTH);
                    if (width > sizeof(row)) {
                        fatal_error(1025, "default clock term");
                    }
                    write_fuse_row(row, node32(term, NODE_ROW_FUSE), (int)width);
                    unsigned select = node16(ce, NODE_SEL_VALUE);
                    uint32_t first = node32(ce, NODE_ROW_FUSE);
                    int bits = fuses_in_map(first, (int)node8(ce, NODE_ROW_WIDTH));
                    for (int bit = 0; bit < bits; bit++) {
                        set_fuse(first + (uint32_t)bit, select & 1);
                        select >>= 1;
                    }
                    break;
                }
            }
        }
    }
}

/* Product-term placement of the ATV5000, called while the fuse map is
 * built.  The arrays are placed by pin range: I/O cells of the quadrants,
 * buried cells, then the remaining pins and nodes. */
void v5000_build(void)
{
    static const struct {
        unsigned first, last;
        int route;
    } k_ranges[4] = { { 0x45, 0x90, 0 }, { 0x91, 0xc4, 0 }, { 0, 0x44, 1 }, { 0xc5, 0xffff, 0 } };
    for (int i = 0; i < g.nsyms; i++) {
        const symbol_t *s = &g.syms[i];
        if ((s->flags & 0x40) && s->node_index >= 0 &&
            s->pin >= 197 && s->pin <= 248) {
            int parent = register_io_cell(s->pin - IO_CELL_COUNT);
            if (parent >= 0 && parent < IO_CELL_COUNT) s_bus_used[parent] = 1;
        }
        if ((s->flags & 0x40) && s->node_index >= 0 &&
            s->pin >= 93 && s->pin <= 196 &&
            (node8(s->node_index, NODE_EXT) == 1 ||
             node8(s->node_index, NODE_EXT) == 0x1b)) {
            int parent = register_io_cell(s->pin);
            if (parent >= 0 && parent < IO_CELL_COUNT) {
                if (s->pin <= 144) s_secondary_used[parent] = 1;
                else s_primary_used[parent] = 1;
            }
        }
    }
    if (v5000_check_feedback() != 0) return;
    for (int r = 0; r < 4; r++) {
        for (int i = 0; i < g.nor_arrays; i++) {
            or_array_t *oa = &g.or_arrays[i];
            if (oa->sym == NULL || oa->sym->or_index < 0 || oa->nterms <= 0 || oa->sym->pin < k_ranges[r].first
                || oa->sym->pin > k_ranges[r].last) {
                continue;
            }
            if (k_ranges[r].route && node8(oa->sym->node_index, NODE_B25) != 0 &&
                !route_array(oa)) {
                continue;
            }
            place_array(oa);
        }
    }
    write_cell_modes();
    write_default_clocks();
}

/* -------------------------------------------------------------------------
 * EP1800
 * ------------------------------------------------------------------------- */

/* Quadrant letter of an EP1800 pin or node ('i' = global input) */
static int ep1800_quadrant(unsigned pin)
{
    for (int i = 0; i < 0x50; i++) {
        if ((unsigned)k_ep1800_pins[i].pin == pin) {
            return k_ep1800_pins[i].quadrant;
        }
    }
    return 0;       /* not in the table */
}

/* Inputs of a term must come from the quadrant of the macrocell
 * or be global */
static int ep1800_check_term(const uint16_t *care, int owner_index, int owner_quadrant)
{
    int errors = 0;
    if (term_bit(care, 0) || term_bit(care, 1)) {
        return 0;
    }
    for (int i = 0; i < g.nsyms; i++) {
        if (!term_bit(care, i)) {
            continue;
        }
        const symbol_t *s = &g.syms[i];
        if (s->pin_index < 0) {
            report_symbol_error(1008, s);
            continue;
        }
        int quadrant = ep1800_quadrant(s->pin);
        if (owner_quadrant != quadrant && quadrant != 'i' && pin8(s->pin_index, PIN_COMP_COL) < 0x18) {
            report_from_to_error(ERR_LOCAL_FEEDBACK, s, &g.syms[owner_index]);
            errors++;
        }
    }
    return errors;
}

/* Number of product terms of the array with an illegal feedback */
int ep1800_check_array(or_array_t *oa)
{
    int bad = 0;
    for (const equation_t *eq = oa->eq; eq != NULL; eq = eq->next) {
        if (eq->nterms == 0 || node8(oa->sym->or_index, NODE_B24) == 3) {
            continue;
        }
        int quadrant = ep1800_quadrant(g.syms[eq->symbol].pin);
        for (int t = 0; t < eq->nterms; t++) {
            if (ep1800_check_term(TERM_CARE(eq, t), eq->symbol, quadrant) != 0) {
                bad++;
            }
        }
    }
    return bad;
}
