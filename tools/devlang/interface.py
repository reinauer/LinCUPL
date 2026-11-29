# SPDX-License-Identifier: BSD-2-Clause
"""Reusable compiler-interface graphs with named resources and typed records.

Native logic and external-fitter interfaces share the DL ABI, but an
external-fitter interface does not necessarily describe physical fuses.
This lowering preserves all explicitly declared compiler semantics.
"""
from . import binary, catalog
from .model import inherited_devices
from .syntax import Expr, evaluate, expanded, symbol

require = catalog.require

# Declarations describe roles, sums and connections; resource numbers are
# assigned once from named registries rather than repeated in every row.
KINDS = {
    'input': ('pin_functions', {'signal': 'line', 'role': 'compiler_type',
                                'high': 'true_column', 'low': 'complement_column'}),
    'product': ('node_functions', {'resource': 'array', 'columns': 'row_width',
                                  'count': 'max_terms', 'first_fuse': 'first_row_fuse'}),
    'output': ('node_functions', {'products': 'array'}),
    'connection': ('connections', {'source': 'line'}),
    'extension': ('extensions', {}),
    'fitter_extension': ('fitter_extensions', {}),
    'initialize': ('initialization', {}),
    'argument': ('fitter_arguments', {}),
    'alternative': ('alternatives', {}),
    'plot_step': ('plot', {}),
}


def defaults(fields):
    return {f.name: ([] if f.names else '') if f.text else 0 for f in fields}


def resources(device):
    blocks = device.all('resources')
    require(len(blocks) == 1, 'interface requires named resource registries')
    block = expanded(blocks[0])
    require(block.name is None and block.parent is None and not block.children and
            set(block.fields) == {'signals', 'products', 'groups'}, 'invalid resources block')
    result = {}
    for domain, values in block.fields.items():
        require(isinstance(values, list) and len(values) <= 65535,
                f'{domain}: expected at most 65535 resource names')
        names = [catalog.bare_name(v, domain) for v in values]
        require(len(names) == len(set(names)), f'{domain}: duplicate resource name')
        result[domain] = {name: i for i, name in enumerate(names)}
    return result


def reference(value, domain, registries):
    name = catalog.bare_name(value, domain)
    require(name in registries[domain], f'{domain}: unknown resource {name}')
    return registries[domain][name]


def compile_device(device):
    require(device.fields == {'representation': symbol('interface')} and
            isinstance(device.name, str) and len(device.name) <= 16,
            'interface device requires representation = interface and a library mnemonic')
    registries = resources(device)
    sections = [[] for _ in range(binary.SECTION_COUNT)]
    attrs = {}
    allowed = {*catalog.ATTRIBUTES, *KINDS, 'resources', 'template', 'instance', 'instances'}
    require(all(c.kind in allowed for c in device.children), 'unknown interface declaration')
    for kind, fields in catalog.ATTRIBUTES.items():
        blocks = device.all(kind)
        require(len(blocks) <= 1, f'duplicate {kind} block')
        values = defaults(fields)
        if kind == 'compiler':
            values['revision'] = 1
        if blocks:
            b = expanded(blocks[0])
            require(b.name is None and b.parent is None and not b.children and
                    set(b.fields) <= set(values), f'invalid {kind} attributes')
            values.update(b.fields)
        if kind == 'compiler':
            for field, domain in [('array_slots', 'products'), ('input_line_slots', 'signals')]:
                if values[field] == symbol('auto'):
                    values[field] = len(registries[domain])
        attrs.update(catalog.field_values(fields, values, kind))
    sections[3] = [catalog.write_record(152, attrs)]
    require(sections[3][0][:2] != bytes(2), 'compiler revision cannot be zero')
    templates = {}
    for t in device.all('template'):
        require(isinstance(t.name, str) and t.parent is None and set(t.fields) == {'parameters'},
                'template requires a name and parameters')
        params = evaluate(t.fields['parameters'])
        require(isinstance(params, list), 'template parameters must be a list')
        params = [catalog.bare_name(p, 'parameter') for p in params]
        require(len(set(params)) == len(params) and t.name not in templates,
                'duplicate template or parameter')
        require(t.children and all(c.kind in KINDS for c in t.children),
                'template must contain typed interface declarations')
        for child in t.children:
            table, aliases = KINDS[child.kind]
            fields = {f.name for f in catalog.TABLES[table][1]}
            accepted = (fields - set(aliases.values())) | set(aliases)
            require(child.parent is None and not child.children and
                    set(child.fields) <= accepted, 'invalid template declaration')
        templates[t.name] = (params, t.children)

    def emit(block, env=None):
        b = expanded(block, env)
        require(b.kind in KINDS and b.parent is None and not b.children,
                'invalid interface record declaration')
        table, aliases = KINDS[b.kind]
        section, fields = catalog.TABLES[table]
        names = {aliases.get(name, name): value for name, value in b.fields.items()}
        require(len(names) == len(b.fields), 'duplicate field alias')
        # ABI spellings of renamed fields are not accepted as an escape hatch.
        require(not (set(b.fields) & set(aliases.values())), 'use named interface fields')
        values = defaults(fields)
        require(set(names) <= set(values), f'{b.kind}: unknown fields {sorted(set(names) - set(values))}')
        values.update(names)
        if b.kind == 'input':
            require('line' in names, 'input requires a signal resource')
            values['line'] = reference(values['line'], 'signals', registries)
        elif b.kind in ('product', 'output'):
            require('array' in names, f'{b.kind} requires a product resource')
            values['array'] = reference(values['array'], 'products', registries)
            if b.kind == 'product':
                require('function' not in names, 'product function is implicit')
                values['function'] = symbol('array')
            else:
                require(values['function'] not in (14, symbol('array')), 'use a product declaration for arrays')
        elif b.kind == 'connection':
            require('line' in names and 'group' in names, 'connection requires source and group')
            source = values['line']
            require(isinstance(source, Expr) and source.op == 'call' and
                    len(source.args) == 2 and source.args[0] in
                    (symbol('signal'), symbol('product')),
                    'connection source requires signal(name) or product(name)')
            domain = 'signals' if source.args[0] == symbol('signal') else 'products'
            values['line'] = reference(source.args[1], domain, registries)
            values['group'] = reference(values['group'], 'groups', registries)
        require(len(sections[section]) < 65535, 'interface has too many records')
        sections[section].append(catalog.write_record(binary.WIDTHS[section],
                                catalog.field_values(fields, values, b.kind)))

    for block in device.children:
        if block.kind in KINDS:
            emit(block)
        elif block.kind in ('instance', 'instances'):
            require(block.parent in templates and not block.children, 'unknown template or invalid instance')
            params, body = templates[block.parent]
            require(set(block.fields) == set(params), 'instance parameters do not match its template')
            env = {k: evaluate(v) for k, v in block.fields.items()}
            if block.kind == 'instances':
                require(env and all(isinstance(v, list) for v in env.values()),
                        'instances requires parameter lists')
                sizes = {len(v) for v in env.values()}
                require(len(sizes) == 1 and 0 < next(iter(sizes)) <= 65535,
                        'instance parameter lists must have the same nonzero length')
                environments = (dict(zip(params, values)) for values in
                                zip(*(env[p] for p in params)))
            else:
                environments = [env]
            for bindings in environments:
                for child in body:
                    emit(child, bindings)
    return dict(name=device.name, image=binary.image(sections))


def compile_tree(tree):
    catalog.validate_coverage(catalog.FIELDS, binary.WIDTHS)
    require(tree.fields == {'format': 1} and tree.children and
            all(c.kind in ('family', 'device') for c in tree.children),
            'interface description requires format = 1 and family/device blocks')
    devices = inherited_devices(tree)
    require(devices, 'interface description has no concrete device')
    result = [compile_device(d) for d in devices]
    require(len({e['name'] for e in result}) == len(result), 'duplicate interface mnemonic')
    return result
