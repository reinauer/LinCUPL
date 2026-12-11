#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""timing_report: the "Path Delays" section of the ATF150x .fit report.

Small designs are fitted through cupl with PROPERTY ATMEL timing_report =
on, and the reported delays are compared with sums of the internal
parameters of the data sheets (AC characteristics).  Several of them are
paths the data sheets also give as external limits: tPD1, tCOP (tCO1),
tSU, tH, tASU, tAH, tACOP and fCNT.  The ATF1502AS(L) is checked path by
path; every other device and technology with a table (ATF1504AS(L),
ATF1508AS(L), ATF1502ASV(L), ATF1504ASV(L), ATF1508ASV(L)) is checked
against the external tPD1, tCOP and tSU of its data sheet in each grade.

Without the property the report has no such section, and with it the
JEDEC file and the rest of the report do not change.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

# ATF1502AS(L) data sheet, internal parameters, speed grades -7, -10 and
# -25 (tOD3 of -7 as in the ATF1504AS(L) and ATF1508AS(L) data sheets)
P7 = dict(tIN=0.5, tIO=0.5, tFIN=1, tSEXP=4, tPEXP=0.8, tLAD=3, tLAC=3, tIOE=2,
          tOD1=2, tOD3=5, tZX1=4, tZX3=9, tXZ=4, tSU=3, tH=2, tFSU=3, tFH=0.5, tRD=1,
          tCOMB=1, tIC=3, tEN=3, tGLOB=1, tPRE=2, tCLR=2, tUIM=1, tRPA=10)
P10 = dict(P7, tLAD=5, tIC=5, tOD1=1.5, tRD=2, tCOMB=2)
P25 = dict(tIN=2, tIO=2, tUIM=2, tLAD=8, tCOMB=2, tOD1=6, tOD3=12, tGLOB=1, tRD=2, tCLR=6, tSU=6)

# The parameters of the paths checked for the other devices, from their
# data sheets: (cupl device, technology property or None, grade,
# {parameters}, external (tPD1, tCOP, tSU)).  tOD is the fast-slew output
# delay at the device's default I/O supply (5.0 V for AS, 3.3 V for ASV).
AS7 = dict(tIN=0.5, tIO=0.5, tUIM=1, tLAD=3, tCOMB=1, tOD=2, tGLOB=1, tRD=1, tSU=3)
AS10 = dict(tIN=0.5, tIO=0.5, tUIM=1, tLAD=5, tCOMB=2, tOD=1.5, tGLOB=1, tRD=2, tSU=3)
AS25 = dict(tIN=2, tIO=2, tUIM=2, tLAD=8, tCOMB=2, tOD=6, tGLOB=1, tRD=2, tSU=6)
ASV15 = dict(tIN=2, tIO=2, tUIM=2, tLAD=6, tCOMB=2, tOD=3, tGLOB=2, tRD=2, tSU=5)
ASV20 = dict(tIN=2.5, tIO=2.5, tUIM=2.5, tLAD=8, tCOMB=3, tOD=4, tGLOB=3, tRD=2.5, tSU=6)
DEVICES = [
    ('f1504ispplcc44', None, 'ATF1504AS(L)', 7, AS7, (7.5, 4.5, 6)),
    ('f1504ispplcc44', None, 'ATF1504AS(L)', 10, AS10, (10, 5, 7)),
    ('f1504ispplcc44', None, 'ATF1504AS(L)', 25, AS25, (25, 13, 20)),
    ('f1508ispplcc84', None, 'ATF1508AS(L)', 7, AS7, (7.5, 4.5, 6)),
    ('f1508ispplcc84', None, 'ATF1508AS(L)', 10, dict(AS10, tSU=2), (10, 5, 7)),
    ('f1508ispplcc84', None, 'ATF1508AS(L)', 15,
     dict(tIN=2, tIO=2, tUIM=2, tLAD=6, tCOMB=1, tOD=4, tGLOB=1, tRD=1, tSU=4), (15, 8, 11)),
    ('f1508ispplcc84', None, 'ATF1508AS(L)', 20,
     dict(tIN=2, tIO=2, tUIM=2, tLAD=7, tCOMB=2, tOD=5, tGLOB=1, tRD=2, tSU=5), (20, 10, 16)),
    ('f1508ispplcc84', None, 'ATF1508AS(L)', 25, AS25, (25, 13, 20)),
    ('f1502ispplcc44', 'ATF1502ASV', 'ATF1502ASV(L)', 15,
     dict(tIN=2, tIO=2, tUIM=2, tLAD=6, tCOMB=1, tOD=3, tGLOB=1, tRD=1, tSU=4), (15, 8, 11)),
    ('f1504ispplcc44', 'ATF1504ASV', 'ATF1504ASV(L)', 15, ASV15, (15, 9, 11)),
    ('f1504ispplcc44', 'ATF1504ASVL', 'ATF1504ASV(L)', 20, ASV20, (20, 12, 13.5)),
    ('f1508ispplcc84', 'ATF1508ASV', 'ATF1508ASV(L)', 15, ASV15, (15, 9, 11)),
    ('f1508ispplcc84', 'ATF1508ASV', 'ATF1508ASV(L)', 20, ASV20, (20, 12, 13.5)),
]


def s(p, *names):
    return round(sum(p[n] for n in names), 2)


HEADER = 'Name {name}; Device {device};\n'

# combinational, registered with the global clock, product-term clock and
# product-term output enable
BASIC = """\
property atmel {output_fast = on};
pin 43 = clk;
pin 4 = a; pin 5 = b; pin 6 = c; pin 8 = en;
pin 16 = y; pin 17 = q; pin 18 = z; pin 19 = w;
y = a & b;
q.d = a # c; q.ck = clk;
z = a $ c; z.oe = en;
w.d = b; w.ck = a & b;
"""

# where the internal parameters of a data sheet add up to more than its
# external limit: tSU of -10 in the ATF1502AS(L) and ATF1504AS(L) (register
# tSU 3 ns; the ATF1508AS(L) gives 2 ns and reaches 7 ns)
ABOVE = {'ATF1504AS(L) -10': [('tSU', 8.0, 7)]}

# BASIC on an 84-pin package
BASIC84 = """\
property atmel {output_fast = on};
pin 83 = clk;
pin 4 = a; pin 5 = b; pin 6 = c; pin 8 = en;
pin 15 = y; pin 16 = q; pin 17 = z; pin 18 = w;
y = a & b;
q.d = a # c; q.ck = clk;
z = a $ c; z.oe = en;
w.d = b; w.ck = a & b;
"""

# a sum of ten products in two macrocells (cascade)
CASCADE = """\
property atmel {output_fast = on};
property atmel {cascade_logic = on};
pin 4 = a; pin 5 = b; pin 6 = c; pin 8 = d; pin 9 = e; pin 11 = f; pin 12 = g; pin 14 = h;
pin 16 = y;
y = a&b # c&d # e&f # g&h # a&c # b&d # e&g # f&h # a&!h # !b&g;
"""

# two sums of literals kept as foldback terms
FOLDBACK = """\
property atmel {output_fast = on};
pin 4 = a; pin 5 = b; pin 6 = c; pin 8 = d; pin 9 = e; pin 11 = f; pin 12 = g; pin 14 = h;
pin 16 = y; pin 17 = z;
node n1; node n2;
n1 = a # b # c;
n2 = d # e # f;
y = n1 & n2 & g;
z = n1 & h # n2 & !h;
"""

# a buried counter with global clear; slow-slew output with a global OE
COUNTER = """\
pin 43 = clk; pin 1 = rst; pin 2 = oe; pin 4 = en;
pin 16 = y;
pinnode = [n0..3];
n0.t = en;
n1.t = en & n0;
n2.t = en & n0 & n1;
n3.t = en & n0 & n1 & n2;
[n0..3].ck = clk; [n0..3].ar = rst;
y = n3 & n2;
y.oe = oe;
"""

# a gate on a TQFP44 (BE)
BASIC_BE = """\
pin 2 = a; pin 3 = b; pin 10 = y;
y = a & b;
"""

# reduced-power macrocells
LOWPOWER = """\
property atmel {output_fast = on};
property atmel {mc_power = on};
pin 4 = a; pin 5 = b;
pin 16 = y;
y = a & b;
"""


class Fitter:
    def __init__(self, bindir, root):
        self.library = bindir.parent / 'share/lincupl/lincupl.dl'
        self.cupl = bindir / ('cupl.exe' if os.name == 'nt' else 'cupl')
        self.root = root
        self.count = 0

    def fit(self, body, timing=True, device='f1502plcc44', mode='legacy', extra=''):
        work = self.root / str(self.count)
        self.count += 1
        work.mkdir()
        text = HEADER.format(name='t', device=device)
        if timing:
            text += 'property atmel {timing_report = on};\n'
        text += extra + body
        (work / 't.pld').write_text(text)
        env = dict(os.environ, LINCUPL_SHARE=str(self.library.parent), LINCUPL_FIT150X_MODE=mode,
                   SOURCE_DATE_EPOCH='1700000000', TZ='UTC')
        env.pop('LIBCUPL', None)
        p = subprocess.run([str(self.cupl), '-j', '-u', str(self.library), 't.pld'], cwd=work, env=env,
                           capture_output=True, text=True, timeout=120)
        out = p.stdout + p.stderr
        assert 'runtime error:' not in out and 'Sanitizer' not in out, out
        assert p.returncode == 0, out
        report = (work / 't.fit').read_text()
        assert 'Design FITS' in report, report
        return report, (work / 't.jed').read_bytes()


def section(report):
    start = report.index('\n\n** Path Delays **\n')
    end = report.index('\nCreating pla file', start)
    return report[start:end], report[:start] + report[end:]


def tables(report):
    """{'outputs': {name: row}, 'registers': {name: row}, 'clocks': [lines]}"""
    text, _ = section(report)
    lines = text.splitlines()
    result = {'outputs': {}, 'registers': {}, 'clocks': [], 'text': text}
    part = None
    for line in lines:
        if line in ('Outputs', 'Registers', 'Clock frequency'):
            part = line
            continue
        if not line.strip():
            part = None
            continue
        if line.startswith(('Pin ', 'MC ')):
            continue
        if part == 'Outputs':
            f = line.split(None, 12)
            result['outputs'][f[1]] = dict(pin=f[0], type=f[2], slew=f[3], tPD=f[4], pd_from=f[5],
                                           tCO=f[6], clock=f[7], tAO=f[8], ao_from=f[9],
                                           tOE=f[10], tOD=f[11], oe=f[12])
        elif part == 'Registers':
            f = line.split()
            result['registers'][f[1]] = dict(mc=f[0], type=f[2], clock=f[3], kind=f[4], tSU=f[5],
                                             tH=f[6], data=f[7])
        elif part == 'Clock frequency':
            result['clocks'].append(line)
    return result


def num(v):
    return round(float(v), 2)


def check(cond, what):
    if not cond:
        raise AssertionError(what)


def main():
    bindir = Path(sys.argv[1]).resolve()
    checks = 0
    with tempfile.TemporaryDirectory(prefix='fit150x-timing-') as tmp:
        fitter = Fitter(bindir, Path(tmp))

        # The section is there only on request; the JEDEC file and the
        # rest of the report stay the same.
        for mode in ('legacy', 'extended'):
            plain, plain_jed = fitter.fit(BASIC, timing=False, mode=mode)
            timed, timed_jed = fitter.fit(BASIC, mode=mode)
            check('Path Delays' not in plain, f'{mode}: section without the property')
            check(plain_jed == timed_jed, f'{mode}: the JEDEC file changed')
            _, rest = section(timed)
            strip = lambda r: [l for l in r.splitlines() if 'completed in' not in l]
            check(strip(rest) == strip(plain), f'{mode}: the rest of the report changed')
            checks += 3

        t = tables(fitter.fit(BASIC)[0])
        text = t['text']
        check('speed grade -7 (the fastest' in text, text)
        out, reg = t['outputs'], t['registers']
        # input to combinational output: tPD1
        tpd = s(P7, 'tIO', 'tUIM', 'tLAD', 'tCOMB', 'tOD1')
        check(tpd == 7.5 and num(out['y']['tPD']) == tpd and out['y']['pd_from'] in ('a', 'b'), out['y'])
        # global clock to output: tCOP (tCO1); setup and hold: tSU, tH
        tco = s(P7, 'tIN', 'tGLOB', 'tRD', 'tOD1')
        check(tco == 4.5 and num(out['q']['tCO']) == tco and out['q']['clock'] == 'clk', out['q'])
        tsu = s(P7, 'tIO', 'tUIM', 'tLAD', 'tSU') - s(P7, 'tIN', 'tGLOB')
        check(tsu == 6.0 and num(reg['q']['tSU']) == tsu and reg['q']['kind'] == 'global', reg['q'])
        check(num(reg['q']['tH']) == 0.0, reg['q'])     # negative, shown as 0
        # product-term clock: tACOP, tASU, tAH
        taco = s(P7, 'tIO', 'tUIM', 'tIC', 'tRD', 'tOD1')
        check(taco == 7.5 and num(out['w']['tCO']) == taco, out['w'])
        tasu = s(P7, 'tIO', 'tUIM', 'tLAD', 'tSU') - s(P7, 'tIO', 'tUIM', 'tIC')
        tah = s(P7, 'tIO', 'tUIM', 'tIC', 'tH') - s(P7, 'tIO', 'tUIM', 'tLAD')
        check(tasu == 3.0 and num(reg['w']['tSU']) == tasu and reg['w']['kind'] == 'PT', reg['w'])
        check(tah == 2.0 and num(reg['w']['tH']) == tah, reg['w'])
        # product-term output enable
        check(num(out['z']['tPD']) == tpd, out['z'])
        check(num(out['z']['tOE']) == s(P7, 'tIO', 'tUIM', 'tIOE', 'tZX1'), out['z'])
        check(num(out['z']['tOD']) == s(P7, 'tIO', 'tUIM', 'tIOE', 'tXZ'), out['z'])
        check(out['z']['oe'] == 'PT en', out['z'])
        check(out['y']['oe'] == 'on' and out['y']['tOE'] == '-', out['y'])
        checks += 12

        # speed grade -10
        t = tables(fitter.fit(BASIC, extra='property atmel {tPD = 10};\n')[0])
        check('speed grade -10\n' in t['text'], t['text'])
        check(num(t['outputs']['y']['tPD']) == s(P10, 'tIO', 'tUIM', 'tLAD', 'tCOMB', 'tOD1') == 10.0,
              t['outputs']['y'])
        check(num(t['outputs']['q']['tCO']) == s(P10, 'tIN', 'tGLOB', 'tRD', 'tOD1') == 5.0, t['outputs']['q'])
        checks += 2

        # cascade: one tPEXP step
        t = tables(fitter.fit(CASCADE)[0])
        check(num(t['outputs']['y']['tPD']) == s(P7, 'tIO', 'tUIM', 'tLAD', 'tPEXP', 'tCOMB', 'tOD1'),
              t['outputs']['y'])
        checks += 1

        # foldback: tSEXP before the logic array
        t = tables(fitter.fit(FOLDBACK)[0])
        fold = s(P7, 'tIO', 'tUIM', 'tSEXP', 'tLAD', 'tCOMB', 'tOD1')
        check(num(t['outputs']['y']['tPD']) == fold and num(t['outputs']['z']['tPD']) == fold, t['outputs'])
        checks += 1

        # buried counter: the register-to-register path is the data
        # sheet's fCNT period; slow-slew output (tOD3) with global clear
        # and OE
        t = tables(fitter.fit(COUNTER)[0])
        reg = t['registers']
        check(sorted(reg) == ['n0', 'n1', 'n2', 'n3'], reg)
        check(all(r['type'] == 'T' and r['clock'] == 'clk' for r in reg.values()), reg)
        period = s(P7, 'tRD', 'tUIM', 'tLAD', 'tSU')
        check(period == 8.0, period)
        check(t['clocks'] == [f'clk (global): register to register {period:.1f} ns, minimum clock period '
                              f'{period:.1f} ns, fMAX 125.0 MHz'], t['clocks'])
        y = t['outputs']['y']
        check(y['slew'] == 'slow', y)
        check(y['tCO'] == '%.1f' % s(P7, 'tIN', 'tGLOB', 'tRD', 'tUIM', 'tLAD', 'tCOMB', 'tOD3'), y)
        check(y['tAO'] == '%.1f' % s(P7, 'tIN', 'tGLOB', 'tCLR', 'tUIM', 'tLAD', 'tCOMB', 'tOD3')
              and y['ao_from'] == 'rst', y)
        check(num(y['tOE']) == s(P7, 'tIN', 'tGLOB', 'tZX3') and y['oe'] == 'global oe', y)
        check(num(y['tOD']) == s(P7, 'tIN', 'tGLOB', 'tXZ'), y)
        check('+ :' not in t['text'], t['text'])
        checks += 7

        # -25: the slow-slew output delay is the larger of the two values
        # the ATF1504AS and ATF1508AS give for that grade, 12 ns
        t = tables(fitter.fit(COUNTER, extra='property atmel {tPD = 25};\n')[0])
        y = t['outputs']['y']
        check(y['tCO'] == '%.1f' % s(P25, 'tIN', 'tGLOB', 'tRD', 'tUIM', 'tLAD', 'tCOMB', 'tOD3'), y)
        check(y['tAO'] == '%.1f' % s(P25, 'tIN', 'tGLOB', 'tCLR', 'tUIM', 'tLAD', 'tCOMB', 'tOD3'), y)
        check('slow slew tOD n/a' not in t['text'] and '+ :' not in t['text'], t['text'])
        checks += 3

        # reduced power: tRPA on tLAD
        t = tables(fitter.fit(LOWPOWER)[0])
        check(num(t['outputs']['y']['tPD']) == s(P7, 'tIO', 'tUIM', 'tLAD', 'tRPA', 'tCOMB', 'tOD1'),
              t['outputs']['y'])
        checks += 1

        # VCCIO 3.3 V: tOD2
        t = tables(fitter.fit(BASIC, extra='property atmel {timing_vccio = 3.3};\n')[0])
        check('VCCIO 3.3 V\n' in t['text'], t['text'])
        check(num(t['outputs']['y']['tPD']) == s(dict(P7, tOD2=2.5), 'tIO', 'tUIM', 'tLAD', 'tCOMB', 'tOD2'),
              t['outputs']['y'])
        checks += 2

        # the other devices: their data sheets' tPD1, tCOP and tSU.  The
        # ASV parts are selected in the extended mode by their technology.
        for device, tech, name, grade, p, (x_pd1, x_cop, x_su) in DEVICES:
            extra = f'property atmel {{tPD = {grade}}};\n'
            mode = 'legacy'
            if tech is not None:
                extra += f'property atmel {{tech = {tech}}};\n'
                mode = 'extended'
            body = BASIC84 if device.endswith('84') else BASIC
            t = tables(fitter.fit(body, device=device, mode=mode, extra=extra)[0])
            what = f'{name} -{grade}'
            check(f'Timing model : {name}, speed grade -{grade}\n' in t['text'], (what, t['text']))
            out, reg = t['outputs'], t['registers']
            tpd = s(p, 'tIO', 'tUIM', 'tLAD', 'tCOMB', 'tOD')
            tco = s(p, 'tIN', 'tGLOB', 'tRD', 'tOD')
            tsu = s(p, 'tIO', 'tUIM', 'tLAD', 'tSU') - s(p, 'tIN', 'tGLOB')
            check(num(out['y']['tPD']) == tpd, (what, out['y']))
            check(num(out['q']['tCO']) == tco, (what, out['q']))
            check(num(reg['q']['tSU']) == tsu, (what, reg['q']))
            limits = f'Data sheet limits (-{grade}): tPD1 {x_pd1:.1f}, tSU {x_su:.1f}, tH 0.0, tCOP {x_cop:.1f},'
            check(limits in t['text'], (what, t['text']))
            # the model reaches the limits, or the report says it stays
            # below them; above them only where the data sheet's own sum is
            paths = (('tPD1', tpd, x_pd1), ('tSU', tsu, x_su), ('tCOP', tco, x_cop))
            below = [f'{n} {m:.1f}' for n, m, x in paths if m < x]
            above = [(n, m, x) for n, m, x in paths if m > x]
            check(not below or 'add up to less: ' + ', '.join(below) in t['text'], (what, below, t['text']))
            check(above == ABOVE.get(what, []), (what, above))
            checks += 7

        # the grades whose model stays below the external tPD1
        check([(d[2], d[3]) for d in DEVICES if s(d[4], 'tIO', 'tUIM', 'tLAD', 'tCOMB', 'tOD') < d[5][0]]
              == [('ATF1504AS(L)', 25), ('ATF1508AS(L)', 20), ('ATF1508AS(L)', 25),
                  ('ATF1502ASV(L)', 15)], DEVICES)
        checks += 1

        # the ATF1504ASV data sheet gives no 5.0 V output delays
        t = tables(fitter.fit(BASIC, device='f1504ispplcc44', mode='extended',
                              extra='property atmel {tech = ATF1504ASV};\n'
                                    'property atmel {timing_vccio = 5.0};\n')[0])
        check('VCCIO 3.3 V (the data sheet gives no output delays for VCCIO 5.0 V)' in t['text'], t['text'])
        checks += 1

        # the legacy mode cannot tell ASV parts: AS, and the report says so
        t = tables(fitter.fit(BASIC, device='f1504ispplcc44')[0])
        check('Technology   : AS (5 V) assumed' in t['text'], t['text'])
        checks += 1

        # no table for the BE devices yet
        report, _ = fitter.fit(BASIC_BE, device='f1504isptqfp44', mode='extended',
                               extra='property atmel {tech = ATF1504BE};\n')
        text, _ = section(report)
        check('Timing data for ATF1504BE is not available yet.' in text, text)
        checks += 1

    print(f'PASS: {checks} path delay checks')


if __name__ == '__main__':
    main()
