# SPDX-License-Identifier: BSD-2-Clause
"""Lower reusable fitter capabilities, terminal maps and exchange contracts.

A fitter description models what CUPL passes to a fitting program. Its
optional logic graph is a compiler contract, not an assertion that every
resource is an independently programmable physical array.
"""
from . import binary, catalog
from .model import inherited_devices
from .syntax import Expr, evaluate, expanded, symbol

require = catalog.require
UNUSED = {'unused16': 1 << 16, 'unused17': 1 << 17}
PIN_FIELDS = {'role': 'compiler_type', 'high': 'true_column',
              'low': 'complement_column', 'selector': 'config_first_fuse',
              'selector_value': 'config_value', 'selector_bits': 'config_bits'}
LOGIC_FIELDS = {'compatibility_width': 'legacy_width', 'terms': 'max_terms',
                'columns': 'row_width', 'address': 'first_row_fuse',
                'paired_address': 'pair_first_fuse', 'or_address': 'first_or_fuse',
                'selector': 'config_first_fuse', 'selector_bits': 'config_bits',
                'selector_value': 'config_value'}
EXCHANGE_FIELDS = {'format': 'input_format', 'executable': 'name',
                   'options': 'pla_options'}


def name(value):
    return catalog.bare_name(value, 'fitter resource')


def uint(value, limit=65535):
    require(type(value) is int and 0 <= value <= limit,
            f'fitter coordinate must be an integer in 0..{limit}')
    return value


def vector(value):
    value = evaluate(value)
    require(isinstance(value, list) and 0 < len(value) <= 65535,
            'fitter mapping requires a nonempty list of at most 65535 values')
    return value


def leaf(block, allowed, required=()):
    require(block.parent is None and not block.children and
            set(required) <= block.fields.keys() <= set(allowed),
            f'invalid {block.kind} declaration')


def defaults(fields):
    return {f.name: ([] if f.names else '') if f.text else 0 for f in fields}


def record(section, values, aliases=None):
    aliases = aliases or {}
    fields = catalog.FIELDS[section]
    accepted = {f.name for f in fields} - set(aliases.values()) | set(aliases)
    require(values.keys() <= accepted,
            f'unknown fitter fields: {sorted(values.keys() - accepted)}')
    values = {aliases.get(k, k): v for k, v in values.items()}
    values = {k: UNUSED.get(v.args[0], v)
              if isinstance(v, Expr) and v.op == 'name' else v
              for k, v in values.items()}
    values = dict(defaults(fields), **values)
    return catalog.write_record(binary.WIDTHS[section],
                                catalog.field_values(fields, values, 'fitter'))


def template_set(device, kind, child_kinds):
    result = {}
    for template in device.all(kind):
        require(isinstance(template.name, str) and template.parent is None and
                set(template.fields) <= {'parameters'} and template.children and
                all(c.kind in child_kinds for c in template.children),
                f'invalid {kind} template')
        parameters = evaluate(template.fields.get('parameters', []))
        require(isinstance(parameters, list), 'template parameters must be a list')
        parameters = [name(p) for p in parameters]
        reserved_parameters = {'capability': {'pins', 'signals'},
                               'route_type': {'group'}, 'cell_type': set()}[kind]
        require(not (set(parameters) & reserved_parameters),
                'template parameter collides with instance mapping fields')
        require(len(parameters) == len(set(parameters)) and
                template.name not in result, 'duplicate fitter template or parameter')
        for child in template.children:
            if kind == 'capability':
                allowed = ({f.name for f in catalog.FIELDS[6]} - {'line', 'pin'} -
                           set(PIN_FIELDS.values())) | set(PIN_FIELDS) | {'repeat'}
                required = ()
            elif kind == 'cell_type':
                allowed = ({f.name for f in catalog.FIELDS[7]} - {'array', 'pin'} -
                           set(LOGIC_FIELDS.values())) | set(LOGIC_FIELDS) | {'pins'}
                required = ()
                require(child.kind != 'products' or 'function' not in child.fields,
                        'product function is implicit')
            else:
                allowed = {'pins', 'functions', 'resources', 'source_signals',
                           'member', 'source_pin', 'config_value', 'compiler_link'}
                required = ('pins', 'functions')
                require(('resources' in child.fields) != ('source_signals' in child.fields),
                        'route requires exactly one source kind')
            leaf(child, allowed, required)
        result[template.name] = parameters, template.children
    return result


def instantiate(block, templates, extra=()):
    require(block.parent in templates and not block.children,
            f'{block.kind}: unknown fitter template or nested instance')
    parameters, children = templates[block.parent]
    require(set(block.fields) - set(extra) == set(parameters),
            f'{block.kind}: template parameters do not match')
    return parameters, children


def compile_device(device):
    require(device.fields == {'architecture': symbol('external_fitter')} and
            isinstance(device.name, str) and len(device.name) <= 16,
            'fitter device requires architecture = external_fitter')
    allowed = (set(catalog.ATTRIBUTES) - {'fitter'}) | {
        'exchange', 'extensions', 'aliases', 'arguments', 'capability',
        'portmap', 'cell_type', 'logic', 'route_type', 'routing'}
    require(all(c.kind in allowed for c in device.children),
            'unknown fitter family declaration')
    sections = [[] for _ in range(binary.SECTION_COUNT)]

    seen_ports = {}

    def emit(section, values, aliases=None, repeat=False):
        require(len(sections[section]) < 65535, 'too many fitter records')
        encoded = record(section, values, aliases)
        if section == 6:
            identity = encoded[:7]
            if repeat:
                require(seen_ports.get(identity) == encoded,
                        'repeated terminal view must match a preceding view exactly')
            else:
                require(identity not in seen_ports,
                        'duplicate or conflicting terminal view requires an exact repeat')
            seen_ports[identity] = encoded
        sections[section].append(encoded)

    # A terminal capability expands all views of the same signal. The
    # normal signal identity is its terminal address; explicit overrides
    # retain legacy maps whose terminal and compiler addresses differ.
    capabilities = template_set(device, 'capability', {'view'})
    portmap = device.one('portmap')
    require(not portmap.fields and portmap.parent is None and portmap.name is None,
            'invalid fitter portmap')
    for ports in portmap.children:
        require(ports.kind == 'ports' and isinstance(ports.name, str),
                'portmap accepts only named ports')
        parameters, views = instantiate(ports, capabilities, ('pins', 'signals'))
        pins = [uint(v) for v in vector(ports.fields.get('pins'))]
        signals = [uint(v) for v in vector(ports.fields.get('signals', pins))]
        arguments = {p: vector(ports.fields[p]) for p in parameters}
        require(len(signals) == len(pins) and
                all(len(v) == len(pins) for v in arguments.values()),
                'port mapping parameter lengths differ')
        for i, (pin, signal) in enumerate(zip(pins, signals)):
            for view in views:
                leaf(view, ({f.name for f in catalog.FIELDS[6]} -
                            {'line', 'pin'} - set(PIN_FIELDS.values())) | set(PIN_FIELDS) | {'repeat'})
                values = expanded(view, {p: values[i] for p, values in arguments.items()}).fields
                repeat = values.pop('repeat', symbol('no'))
                require(repeat in (symbol('yes'), symbol('no')), 'repeat must be yes or no')
                emit(6, dict(values, pin=pin, line=signal), PIN_FIELDS, repeat == symbol('yes'))

    # Resources receive consecutive IDs from declaration order. Templates
    # describe control products and the output/register modes they feed.
    cell_types = template_set(device, 'cell_type', {'mode', 'products'})
    logic = device.one('logic')
    require(not logic.fields and logic.parent is None and logic.name is None,
            'invalid fitter logic graph')
    reserved = logic.one('reserved')
    leaf(reserved, ({f.name for f in catalog.FIELDS[7]} -
                   {'array', 'pin'} - set(LOGIC_FIELDS.values())) | set(LOGIC_FIELDS))
    emit(7, reserved.fields, LOGIC_FIELDS)
    resources = {}
    for resource in logic.children:
        if resource.kind == 'reserved':
            continue
        require(resource.kind == 'resource' and isinstance(resource.name, str) and
                resource.name not in resources, 'invalid or duplicate fitter resource')
        parameters, modes = instantiate(resource, cell_types)
        resources[resource.name] = len(resources) + 1
        for raw in modes:
            mode = expanded(raw, {p: evaluate(resource.fields[p]) for p in parameters})
            leaf(mode, ({f.name for f in catalog.FIELDS[7]} -
                        {'array', 'pin'} - set(LOGIC_FIELDS.values())) |
                        set(LOGIC_FIELDS) | {'pins'})
            values = dict(mode.fields)
            pins = [uint(v) for v in vector(values.pop('pins', [0]))]
            if mode.kind == 'products':
                require('function' not in values, 'product function is implicit')
                require(type(values.get('columns')) is int and values['columns'] > 0 and
                        type(values.get('terms')) is int and values['terms'] > 0,
                        'product resources require positive columns and terms')
                values['function'] = symbol('array')
            else:
                require(values.get('function') not in (14, symbol('array')),
                        'use products for fitter product resources')
            for pin in pins:
                emit(7, dict(values, pin=pin, array=resources[resource.name]), LOGIC_FIELDS)

    signals = {int.from_bytes(row[:2], 'little') for row in sections[6]}
    route_types = template_set(device, 'route_type', {'link'})
    routes = device.all('routing')
    require(len(routes) <= 1, 'duplicate fitter routing graph')
    if routes:
        routing = expanded(routes[0])
        require(routing.name is None and routing.parent is None and
                set(routing.fields) == {'groups'}, 'invalid fitter routing graph')
        groups = [name(n) for n in vector(routing.fields['groups'])]
        require(len(set(groups)) == len(groups), 'duplicate routing group')
        groups = {n: i + 1 for i, n in enumerate(groups)}
        for route in routing.children:
            require(route.kind == 'route' and isinstance(route.name, str),
                    'routing accepts only named route instances')
            parameters, links = instantiate(route, route_types, ('group',))
            group = name(route.fields.get('group', symbol(route.name)))
            require(group in groups, 'unknown fitter routing group')
            for raw in links:
                link = expanded(raw, {p: evaluate(route.fields[p]) for p in parameters})
                leaf(link, {'pins', 'functions', 'resources', 'source_signals',
                            'member', 'source_pin', 'config_value', 'compiler_link'}, ('pins', 'functions'))
                values = dict(link.fields)
                pins = [uint(v) for v in vector(values.pop('pins'))]
                functions = vector(values.pop('functions'))
                direct = 'source_signals' in values
                require(direct != ('resources' in values),
                        'route requires exactly one source kind')
                sources = vector(values.pop('source_signals' if direct else 'resources'))
                require(len(sources) == len(pins), 'routing source and pin counts differ')
                for source, pin in zip(sources, pins):
                    if direct:
                        line = uint(source)
                        require(line in signals, 'unknown fitter signal resource')
                    else:
                        require(name(source) in resources, 'unknown fitter logic resource')
                        line = resources[name(source)]
                    for function in functions:
                        emit(10, dict(values, line=line, pin=pin, function=function,
                                      group=groups[group]))

    attributes = {}
    for kind, fields in catalog.ATTRIBUTES.items():
        if kind == 'fitter':
            blocks = device.all('exchange')
            aliases = EXCHANGE_FIELDS
        else:
            blocks = device.all(kind)
            aliases = {}
        require(len(blocks) <= 1, f'duplicate fitter {kind} attributes')
        values = {}
        if blocks:
            b = expanded(blocks[0])
            leaf(b, ({f.name for f in fields} - set(aliases.values())) | set(aliases))
            require(b.name is None, f'{kind} attributes cannot be named')
            values = {aliases.get(k, k): v for k, v in b.fields.items()}
        if kind == 'compiler':
            require('family' not in values, 'fitter compiler family is implicit')
            values['family'] = symbol('external_fitter')
            for field, count in [('array_slots', len(resources) + 1),
                                 ('input_line_slots', max((int.from_bytes(r[:2], 'little')
                                                          for r in sections[6]), default=0) + 1)]:
                if values.get(field) == symbol('auto'):
                    values[field] = count
        attributes.update(catalog.field_values(fields, dict(defaults(fields), **values), kind))
    sections[3] = [catalog.write_record(152, attributes)]
    require(sections[3][0][:2] != bytes(2), 'fitter compiler revision cannot be zero')

    for kind, first, second, section, left, right in (
            ('extensions', 'names', 'functions', 4, 'name', 'function'),
            ('aliases', 'names', 'values', 5, 'extension', 'alias'),
            ('arguments', 'kinds', 'values', 11, 'kind', 'text')):
        blocks = device.all(kind)
        require(len(blocks) <= 1, f'duplicate fitter {kind}')
        if not blocks:
            continue
        b = expanded(blocks[0])
        leaf(b, (first, second), (first, second))
        require(b.name is None and isinstance(b.fields[first], list) and
                isinstance(b.fields[second], list) and
                len(b.fields[first]) == len(b.fields[second]),
                f'fitter {kind} requires equally sized lists')
        for a, b in zip(b.fields[first], b.fields[second]):
            emit(section, {left: a, right: b})
    require(all(len(section) <= 65535 for section in sections), 'too many fitter records')
    return dict(name=device.name, image=binary.image(sections))


def compile_tree(tree):
    catalog.validate_coverage(catalog.FIELDS, binary.WIDTHS)
    require(tree.fields == {'format': 1} and tree.children and
            all(c.kind in ('family', 'device') for c in tree.children),
            'fitter description requires format = 1 and family/device blocks')
    devices = inherited_devices(tree)
    require(devices, 'fitter description has no devices')
    return [compile_device(d) for d in devices]
