#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Check complete interface groups against archival bytes and native readers."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import devcompile
from devlang import catalog
from devatv5000 import check_atv5000_records
from devpal20l10_ground import check_pal20l10_ground_records
from csim_rsp8_connections import check_rsp8_records
from devpal20xrp4_connections import check_xrp4_connections, PAL20XRP4
from csim_pal20rp_startup import check_pal20rp_records, PAL20RP_REPAIRED
from csim_pal20xrp_startup import check_pal20xrp_records, PAL20XRP_REPAIRED
from csim_pal20g10_connections import check_g10_clock_records, G10_PACKAGES
from csim_pal19_connections import check_pal19_records, PAL19_LCC
from csim_pal20x_startup import check_pal20x_startup, PAL20X as PAL20X_STARTUP
from csim_ra8_preload import check_ra8_records
from csim_ra10_startup import check_ra10_startup, PAL_RA10
from csim_pal20rp_feedback import check_pal20rp_feedback_records, PAL20RP_FEEDBACK
from csim_pal20rp8_input import check_pal20rp8_input_records
from pal32vx10lcc_feedback import check_pal32vx10lcc_feedback
from devpal24_power import check_pal24_power_records, PAL24_POWER
from gal20vp8_pins import check_vp8_pins, VP8_PLCC
from devmlcc_ground import check_mlcc_ground_records, MLCC_GROUND
from plc_v8_feedback import check_plc_records, PLC_REPAIRED
from gal16z8_simple_feedback import check_gal16z8_feedback, NAMES as GAL16Z8_SIMPLE

from gal16z8_simple_input import check_gal16z8_simple_input_records
from ecl_g8_output_modes import check_ecl_g8_mode_records
from gal16z8_startup import check_gal16z8_startup_records, GAL16Z8_STARTUP


def category(image):
    family = catalog.records(image)[3][0][17]
    return 'fitter' if family == 9 else 'prom' if family == 4 else 'native'


def main():
    bindir = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None
    manifest = json.loads((ROOT / 'devices/manifest.json').read_text())
    hardware = {n for h in manifest['hardware'] + manifest.get('fitters', []) for n in h['devices']}
    archive = catalog.entries(devcompile.compile_directory(ROOT / 'devices', hardware=False))
    originals = {e['name']: e for e in archive}
    folder = ROOT / 'devices' / manifest['interfaces']
    expected = {group: {e['name'] for e in archive if e['name'] not in hardware and category(e['image']) == group}
                for group in ('native', 'fitter', 'prom')}
    found = {}
    sources = set()
    for registration in sorted(folder.glob('*.json')):
        definition = json.loads(registration.read_text())
        source = folder / definition['file']
        sources.add(source.name)
        entries = catalog.entries(devcompile.compile_text(source.read_text(), str(source)))
        assert [e['name'] for e in entries] == definition['devices'], registration
        for entry in entries:
            name = entry['name']
            assert name not in found and name not in hardware, name
            if name == 'p20l10mlcc':
                check_pal20l10_ground_records(entry['image'], originals[name]['image'])
            elif name in ('p1020g8', 'p1020g8lcc'):
                check_ecl_g8_mode_records(entry['image'], originals[name]['image'], name)
            elif name == 'g16z8slcc':
                check_gal16z8_simple_input_records(entry['image'], originals[name]['image'], feedback=True)
            elif name in GAL16Z8_STARTUP:
                check_gal16z8_startup_records(entry['image'], originals[name]['image'], name)
            elif name == 'v5000':
                check_atv5000_records(entry['image'], originals[name]['image'])
            elif name in PAL20XRP4:
                check_xrp4_connections(entry['image'], originals[name]['image'], name)
            elif name in ('p20rsp8', 'p20rsp8lcc'):
                check_rsp8_records(entry['image'], originals[name]['image'], name)
            elif name == 'p32vx10lcc':
                check_pal32vx10lcc_feedback(entry['image'], originals[name]['image'], name)
            elif name in PAL20RP_FEEDBACK:
                check_pal20rp_feedback_records(entry['image'], originals[name]['image'], name)
            elif name == 'p20rp8alcc':
                check_pal20rp8_input_records(entry['image'], originals[name]['image'], name)
            elif name in G10_PACKAGES:
                check_g10_clock_records(entry['image'], originals[name]['image'], name)
            elif name in PAL19_LCC:
                check_pal19_records(entry['image'], originals[name]['image'], name)
            elif name in PAL20X_STARTUP:
                check_pal20x_startup(entry['image'], originals[name]['image'], name)
            elif name in MLCC_GROUND:
                check_mlcc_ground_records(entry['image'], originals[name]['image'], name)
            elif name in VP8_PLCC:
                check_vp8_pins(entry['image'], originals[name]['image'], name)
            elif name == 'p16ra8':
                check_ra8_records(entry['image'], originals[name]['image'], name)
            elif name in PAL_RA10:
                check_ra10_startup(entry['image'], originals[name]['image'], name)
            elif name in PAL20XRP_REPAIRED:
                check_pal20xrp_records(entry['image'], originals[name]['image'], name)
            elif name in PAL20RP_REPAIRED:
                check_pal20rp_records(entry['image'], originals[name]['image'], name)
            elif name in PAL24_POWER:
                check_pal24_power_records(entry['image'], originals[name]['image'])
            elif name in GAL16Z8_SIMPLE:
                check_gal16z8_feedback(entry['image'], originals[name]['image'], name)
            elif name in PLC_REPAIRED:
                check_plc_records(entry['image'], originals[name]['image'], name)
            else:
                assert entry['image'] == originals[name]['image'], name
            found[name] = entry
    assert sources == {p.name for p in folder.glob('*.dev')}, 'unregistered interface source'
    # Each published group is complete. Missing members cannot silently fall
    # back to the archive while a partially converted group passes this test.
    for group, names in expected.items():
        selected = names & found.keys()
        if selected:
            assert selected == names, (group, sorted(names - selected))
            print(f'{group}: all {len(names)} interfaces preserve archival bytes with reviewed additions', flush=True)
    assert found
    default = catalog.entries(devcompile.compile_directory(ROOT / 'devices'))
    assert [(e['name'], e['flags']) for e in default] == [(e['name'], e['flags']) for e in archive]
    for entry in default:
        if entry['name'] in found:
            assert entry['image'] == found[entry['name']]['image']
    chosen = list(found)[::37]
    selected = catalog.entries(devcompile.compile_directory(ROOT / 'devices', chosen))
    assert [(e['name'], e['image'], e['flags']) for e in selected] == [
        (e['name'], e['image'], e['flags']) for e in default if e['name'] in chosen]
    if bindir:
        executable = bindir / ('devlib_read_test.exe' if os.name == 'nt' else 'devlib_read_test')
        with tempfile.TemporaryDirectory(prefix='devinterfaces-') as temp:
            work = Path(temp)
            old, new = work / 'archival.dl', work / 'interfaces.dl'
            old.write_bytes(catalog.pack_library([originals[n] for n in found]))
            new.write_bytes(catalog.pack_library(list(found.values())))
            for name in found:
                outputs = []
                for source in (old, new):
                    output = work / (source.stem + '.image')
                    p = subprocess.run([str(executable), str(source), name, str(output)],
                                       capture_output=True, text=True, timeout=15)
                    assert p.returncode == 0, (name, p.stdout, p.stderr)
                    outputs.append(output.read_bytes())
                if name == 'v5000':
                    check_atv5000_records(outputs[1], outputs[0])
                else:
                    assert outputs[0] == outputs[1], name
    print(f'PASS: {len(found)} registered interfaces, standalone compilation, default selection and native readers')


if __name__ == '__main__':
    main()
