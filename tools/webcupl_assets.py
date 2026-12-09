# SPDX-License-Identifier: BSD-2-Clause
"""Stage static browser data using the same library field definitions."""
import json
from pathlib import Path
import shutil
import sys

from devlang.catalog import ATTRIBUTES, entries, records

library, destination = map(Path, sys.argv[1:])
root = Path(__file__).resolve().parent.parent
catalog = {}
for entry in entries(library.read_bytes()):
    attributes = records(entry['image'])[3][0]
    def value(group, name):
        field = next(f for f in ATTRIBUTES[group] if f.name == name)
        return int.from_bytes(attributes[field.offset:field.offset + field.width], 'little')
    name = entry['name'].lower()
    surface = name.endswith(('lcc', 'plcc', 'jlcc', 'pga')) or any(
        kind in name for kind in ('plcc', 'tqfp', 'pqfp', 'qfp'))
    catalog[name] = dict(pins=value('package', 'pins'), fuses=value('fuses', 'count'),
                         terms=value('compiler', 'product_rows'),
                         package='LCC / PLCC' if surface else 'DIP / Standard')
destination.mkdir(parents=True, exist_ok=True)
(destination / 'devices.json').write_text(json.dumps(catalog, separators=(',', ':')) + '\n')
examples = destination / 'examples'
examples.mkdir(exist_ok=True)
for name in ('counter.pld', 'counter.si', 'gates.pld', 'gates.si'):
    shutil.copyfile(root / 'doc/help/examples' / name, examples / name)
