# SPDX-License-Identifier: BSD-2-Clause
"""Lower named native logic fabrics without exposing table resource numbers.

Signal paths feed product banks and named control nets. A bank groups its
product geometry and ordered output/register alternatives. The DL backend
allocates resources from declaration order, preserving the priority of views
that share a pin. Compiler workspace and inactive operands remain explicit;
they are not interpreted as additional physical logic.
"""
from dataclasses import dataclass, field
import re

from . import binary, catalog
from .syntax import Block, Error, Expr, evaluate, symbol

require = catalog.require


@dataclass
class Resource:
    name: str
    number: int
    views: list = field(default_factory=list)


@dataclass
class Fabric:
    mnemonic: str = ''
    arrays: dict = field(default_factory=dict)
    cell_origin: int = 1
    signals: dict = field(default_factory=dict)
    cells: dict = field(default_factory=dict)
    nets: dict = field(default_factory=dict)
    products: list = field(default_factory=list)
    choices: list = field(default_factory=list)
    routes: list = field(default_factory=list)
    or_offsets: list = field(default_factory=list)
    def declare(self, kind, name):
        domain = {'signal': self.signals, 'cell': self.cells, 'net': self.nets}[kind]
        if name not in domain:
            require(len(domain) < 65535, f'too many {kind} resources')
            origin = self.cell_origin if kind == 'cell' else 1
            require(origin != 0 or name != 'reserved', 'zero-origin cells use ordinary resource names')
            number = 0 if name == 'reserved' else origin + sum(n != 'reserved' for n in domain)
            domain[name] = Resource(name, number)
        return domain[name]

    def resolve(self, expression):
        require(isinstance(expression, Expr) and expression.op == 'call' and
                len(expression.args) == 2 and expression.args[0] in
                (symbol('signal'), symbol('cell')), 'source must name signal(...) or cell(...)')
        kind = expression.args[0].args[0]
        name = catalog.bare_name(expression.args[1], 'source')
        domain = self.signals if kind == 'signal' else self.cells
        require(name in domain, f'unknown {kind} source {name}')
        return kind, domain[name]


@dataclass
class AddressSpace:
    fuses: int
    compiler: list = field(default_factory=list)


def defaults(fields):
    return {f.name: ([] if f.names else '') if f.text else 0 for f in fields}


def record(table, values):
    index, fields = catalog.TABLES[table]
    require(set(values) <= {f.name for f in fields}, f'{table}: unknown fields')
    result = defaults(fields)
    result.update(values)
    return catalog.write_record(binary.WIDTHS[index], catalog.field_values(fields, result, table))


def number(value, limit, label):
    require(type(value) is int and 0 <= value < limit, f'{label}: invalid unsigned value')
    return value


def flat(block, fields, *, name=False):
    require(block.parent is None and not block.children and set(block.fields) <= set(fields),
            f'{block.kind}: invalid fields or child declarations')
    require(name or block.name is None, f'{block.kind}: unexpected name')
    return dict(block.fields)


def expand_device(device):
    """Instantiate semantic graph fragments, including nested named resources."""
    templates = {}
    for template in device.all('template'):
        require(isinstance(template.name, str) and template.parent is None and
                set(template.fields) == {'parameters'} and template.children,
                'template requires a name, parameters and a nonempty body')
        params = evaluate(template.fields['parameters'])
        require(isinstance(params, list), 'template parameters must be a list')
        params = [catalog.bare_name(p, 'parameter') for p in params]
        require(len(set(params)) == len(params) and template.name not in templates,
                'duplicate template or parameter')
        templates[template.name] = params, template.children

    count = 0
    def expand(block, env, stack=()):
        nonlocal count
        count += 1
        require(count <= 200000, 'expanded fabric exceeds 200000 declarations')
        require(len(stack) < 32, 'template nesting exceeds 32')
        if block.kind in ('instance', 'instances'):
            require(block.parent in templates and not block.children,
                    'unknown template or invalid instance')
            require(block.parent not in stack, 'recursive graph template')
            params, body = templates[block.parent]
            require(set(block.fields) == set(params), 'template arguments do not match parameters')
            arguments = {p: evaluate(block.fields[p], env) for p in params}
            if block.kind == 'instances':
                require(arguments and all(isinstance(v, list) for v in arguments.values()),
                        'instances requires parameter lists')
                lengths = {len(v) for v in arguments.values()}
                require(len(lengths) == 1 and 0 < next(iter(lengths)) <= 65535,
                        'instances parameter lists must have the same nonzero length')
                scopes = (dict(zip(params, row)) for row in zip(*(arguments[p] for p in params)))
            else:
                scopes = [arguments]
            result = []
            for scope in scopes:
                for child in body:
                    result.extend(expand(child, scope, (*stack, block.parent)))
            return result
        require(block.kind != 'template', 'nested template definitions are not supported')
        name = block.name
        if isinstance(name, str) and name in env:
            name = evaluate(env[name])
            name = catalog.bare_name(name, 'resource name') if isinstance(name, Expr) else name
        fields = {k: evaluate(v, env) for k, v in block.fields.items()}
        children = [out for child in block.children for out in expand(child, env, stack)]
        return [Block(block.kind, name, block.parent, fields, children)]

    children = [out for child in device.children if child.kind != 'template'
                for out in expand(child, {})]
    return Block(device.kind, device.name, fields={k: evaluate(v) for k, v in device.fields.items()},
                 children=children)


def subfields(block, name, fields):
    matches = block.all(name)
    require(len(matches) <= 1, f'{block.kind}: duplicate {name}')
    return flat(matches[0], fields) if matches else {}


def physical_extent(block, start, count, fuses):
    space = block.fields.get('address_space', symbol('physical'))
    require(space in (symbol('physical'), symbol('compiler')),
            f'{block.kind}: address_space must be physical or compiler')
    number(start, 1 << 32, f'{block.kind} first fuse')
    number(count, 1 << 32, f'{block.kind} fuse span')
    if count and space == symbol('physical'):
        require(start + count <= fuses.fuses, f'{block.kind}: physical encoding exceeds the fuse map')
    elif count:
        require(any(first <= start and start + count <= limit for first, limit, _ in fuses.compiler),
                f'{block.kind}: compiler address range has no documented storage contract')


def selector(parent, name, prefix, fields, fuses, *, value=True):
    matches = parent.all(name)
    require(len(matches) <= 1, f'{parent.kind}: duplicate {name}')
    if not matches:
        return
    block = matches[0]
    values = flat(block, ('first_fuse', 'bits', 'value', 'gap', 'address_space') if value else
                  ('first_fuse', 'bits', 'address_space'))
    first, bits = values.get('first_fuse', 0), values.get('bits', 0)
    number(bits, 256, f'{name} bits')
    gap = values.get('gap', 0)
    number(gap, 256, f'{name} gap')
    require(not gap or prefix[2:] == ('select_value',),
            'only a macrocell selector can have a gap after its first bit')
    physical_extent(block, first, bits + (gap if bits > 1 else 0), fuses)
    fields[prefix[0]], fields[prefix[1]] = first, bits
    if value:
        encoded = number(values.get('value', 0), 256, f'{name} value')
        require(not bits or encoded < 1 << bits, f'{name}: value exceeds its encoding width')
        fields[prefix[2]] = encoded | gap << 8


DEFAULTS = {'none': 0, 'preset_inverse_output': 1, 'preset_output': 2,
            'warn_if_missing': 3, 'bank0': 4, 'bank1': 5, 'bank2': 6,
            'bank3': 7, 'required': 8, 'data_mode': 9}
SHARING = {'independent': 0, 'exclusive': 1, 'forbidden': 2,
           'fixed_selector': 3, 'compiler_mode4': 4, 'compiler_mode8': 8,
           'compiler_mode255': 255}
REGISTER_TYPES = ('d', 's', 'r', 'j', 'k', 't', 'l', 'inverted_latch',
                  'd_special', 'd_enabled', 'dq', 'lq')


def allocation(block):
    values = subfields(block, 'allocation', ('default', 'generates_default', 'sharing',
                       'selectable', 'term_limit', 'split_after', 'alternate_step', 'group'))
    aliases = {'default': 'default_rule', 'generates_default': 'has_default',
               'sharing': 'sharing_mode', 'selectable': 'active', 'term_limit': 'max_terms',
               'split_after': 'split_terms', 'alternate_step': 'alternate_step',
               'group': 'first_or_fuse'}
    result = {}
    for key, value in values.items():
        if key in ('default', 'sharing'):
            mapping = DEFAULTS if key == 'default' else SHARING
            name = catalog.bare_name(value, key)
            require(name in mapping, f'unknown allocation {key} {name}')
            value = mapping[name]
        result[aliases[key]] = value
    return result


def node(block, cell, graph, fuses):
    product = block.kind in ('products', 'selection')
    fields = dict(array=cell.number)
    if product:
        require(block.name is None, 'products must not have a name')
        allowed = ('pin', 'first_fuse', 'columns', 'terms', 'polarity', 'address_space',
                   'array', 'first_row', 'count', 'view', 'input_view')
        aliases = {'first_fuse': 'first_row_fuse', 'columns': 'row_width', 'terms': 'max_terms'}
        fields['function'] = symbol('array')
        if block.kind == 'selection':
            fields['sharing_mode'] = 3
    else:
        require(block.kind in ('combinational', 'register', 'control') and
                isinstance(block.name, (str, type(None))),
                'cell requires product banks and named output choices')
        allowed = ('pin', 'polarity', 'invert', 'or_offset')
        aliases = {'type': 'function'}
        if block.kind == 'register':
            allowed += ('type',)
            require(block.fields.get('type') in tuple(symbol(k) for k in REGISTER_TYPES),
                    'register requires a supported state function')
        elif block.kind == 'control':
            allowed += ('function',)
            require('function' in block.fields, 'control requires its function')
            function_field = next(f for f in catalog.FIELDS[7] if f.name == 'function')
            function = int.from_bytes(function_field.encode(block.fields['function']), 'little')
            state_functions = {n for n, label in catalog.EXTENSIONS.items() if label in REGISTER_TYPES}
            require(function not in {0, 14, *state_functions},
                    'control cannot declare products, a combinational output or a register')
        else:
            fields['function'] = symbol('none')
    require(block.parent is None and set(block.fields) <= set(allowed),
            f'{block.kind}: unsupported hardware fields')
    children = ('selector', 'configuration', 'pair', 'compatibility', 'allocation')
    if product:
        children += ('or_plane',)
    require(all(c.kind in children
                for c in block.children), f'{block.kind}: unknown encoding declaration')
    for key, value in block.fields.items():
        if key not in ('address_space', 'array', 'first_row', 'count', 'view', 'or_offset', 'input_view'):
            fields[aliases.get(key, key)] = value
    if 'input_view' in block.fields:
        require(block.kind == 'products' and graph.mnemonic == 'f502' and
                block.fields['input_view'] == symbol('alternate'),
                'alternate product input views are defined only for the F502 clock array')
        fields['sharing_mode'] = 3
    if 'or_offset' in block.fields:
        offset = number(block.fields['or_offset'], 1 << 32, 'OR offset')
        fields['first_or_fuse'] = offset
        graph.or_offsets.append((cell.name, offset))
    if 'array' in block.fields:
        require(product and not {'first_fuse', 'columns', 'terms', 'address_space'} & set(block.fields),
                'products use either a shared array or explicit selection geometry')
        name = catalog.bare_name(block.fields['array'], 'product array')
        require(name in graph.arrays, f'unknown physical array {name}')
        geometry = graph.arrays[name]
        start, count = block.fields.get('first_row', 0), block.fields.get('count', 0)
        number(start, 65536, 'first product row')
        require(type(count) is int and count > 0 and start + count <= geometry['rows'],
                'product rows exceed their array')
        fields.update(first_row_fuse=geometry['first_fuse'] + start * geometry['stride'],
                      row_width=geometry['columns'], or_width=geometry.get('or_columns', 0),
                      max_terms=count)
        if 'view' in block.fields:
            require(block.fields['view'] == symbol('all_literals') and
                    geometry.get('or_layout', symbol('interleaved')) == symbol('interleaved'),
                    'all-literal view requires an interleaved array')
            fields['row_width'] += fields['or_width']
            fields['or_width'] = 0
    else:
        require(not {'first_row', 'count', 'view'} & set(block.fields), 'product rows require a named array')
        require(block.kind != 'products', 'products require a named physical or compiler array')
    if product:
        require('selector' not in [c.kind for c in block.children],
                'product geometry cannot contain an output selector')
    else:
        selector(block, 'selector', ('first_row_fuse', 'row_width', 'select_value'), fields, fuses)
    selector(block, 'configuration', ('config_first_fuse', 'config_bits', 'config_value'), fields, fuses)
    selector(block, 'pair', ('pair_first_fuse', 'pair_bits'), fields, fuses, value=False)
    plane = subfields(block, 'or_plane', ('first_fuse', 'columns'))
    if 'first_fuse' in plane:
        fields['first_or_fuse'] = plane['first_fuse']
    if 'columns' in plane:
        require('or_width' not in fields or fields['or_width'] == plane['columns'],
                'product OR width must match its physical array')
        fields['or_width'] = plane['columns']
    policy = allocation(block)
    require(not set(policy).intersection(fields), 'duplicate hardware and allocation field')
    fields.update(policy)
    compatibility = subfields(block, 'compatibility', ('legacy_width', 'select_value'))
    require(not set(compatibility).intersection(fields), 'duplicate hardware and compatibility field')
    fields.update(compatibility)
    if product and 'array' not in block.fields:
        width, rows = fields.get('row_width', 0), fields.get('max_terms', 0)
        number(width, 256, 'product columns')
        number(rows, 65536, 'product terms')
        # Dedicated AND planes and programmable AND/OR matrices have a
        # row stride equal to their combined literal and sum columns.
        physical_extent(block, fields.get('first_row_fuse', 0),
                        rows * (width + fields.get('or_width', 0)), fuses)
    return record('node_functions', fields)


def compile_model(device):
    d = expand_device(device)
    require(set(d.fields) == {'architecture', 'mnemonic'} and
            d.fields['architecture'] == symbol('native_graph'),
            'native graph requires architecture and mnemonic')
    name = catalog.bare_name(d.fields['mnemonic'], 'mnemonic')
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', name), 'invalid graph mnemonic')
    graph = Fabric(mnemonic=name)
    allowed = {*catalog.ATTRIBUTES, 'array', 'signal', 'cell', 'net', 'compiler_workspace', 'drawing',
               'extension', 'fitter_extension', 'initialize', 'argument', 'alternative',
               'compiler_address_space'}
    require(all(b.kind in allowed for b in d.children), 'unknown native graph declaration')
    workspaces = d.all('compiler_workspace')
    require(len(workspaces) <= 1, 'duplicate compiler_workspace')
    workspace = flat(workspaces[0], ('arrays', 'signals', 'cell_origin')) if workspaces else {}
    graph.cell_origin = number(workspace.get('cell_origin', 1), 2, 'cell allocation origin')
    for block in d.children:
        if block.kind in ('signal', 'cell', 'net'):
            require(isinstance(block.name, str) and re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', block.name),
                    f'{block.kind} requires a resource name')
            graph.declare(block.kind, block.name)
    sections = [[] for _ in range(binary.SECTION_COUNT)]
    attrs = {}
    for kind, fields in catalog.ATTRIBUTES.items():
        blocks = d.all(kind)
        require(len(blocks) <= 1, f'duplicate {kind} attributes')
        values = defaults(fields)
        if kind == 'compiler':
            values.update(revision=1, array_slots=graph.cell_origin + sum(n != 'reserved' for n in graph.cells),
                          input_line_slots=1 + sum(n != 'reserved' for n in graph.signals))
        if blocks:
            values.update(flat(blocks[0], values))
            require(kind != 'compiler' or not {'array_slots', 'input_line_slots'} & set(blocks[0].fields),
                    'resource counts are derived; use compiler_workspace for legacy allocation limits')
        attrs.update(catalog.field_values(fields, values, kind))
    if workspaces:
        overrides = {'arrays': 'array_slots', 'signals': 'input_line_slots'}
        fields = {f.name: f for f in catalog.ATTRIBUTES['compiler']}
        for key, value in workspace.items():
            if key == 'cell_origin':
                continue
            f = fields[overrides[key]]
            attrs[f] = f.encode(value)
    sections[3] = [catalog.write_record(152, attrs)]
    header = sections[3][0]
    require(header[:2] != bytes(2), 'compiler revision cannot be zero')
    require(header[17] != 9, 'external-fitter interfaces require their own family model')
    require(header[19] in (0, 1), 'default fuse state must be binary')
    fuses = AddressSpace(int.from_bytes(header[21:25], 'little'))
    require(fuses.fuses, 'native graph requires a nonempty fuse map')
    contracts = set()
    for block in d.all('compiler_address_space'):
        require(isinstance(block.name, str) and block.name not in contracts,
                'compiler address contracts require unique names')
        contracts.add(block.name)
        values = flat(block, ('first_address', 'address_limit', 'reason'), name=True)
        require(set(values) == {'first_address', 'address_limit', 'reason'} and
                isinstance(values['reason'], str) and values['reason'].strip(),
                'compiler address contract requires its exact range and a reason')
        first = number(values['first_address'], 1 << 32, 'compiler first address')
        limit = number(values['address_limit'], 1 << 32, 'compiler address limit')
        require(first < limit, 'compiler address range must be nonempty')
        fuses.compiler.append((first, limit, values['reason']))
    occupied = []
    for block in d.all('array'):
        require(isinstance(block.name, str) and block.name not in graph.arrays,
                'physical arrays require unique names')
        values = flat(block, ('first_fuse', 'rows', 'columns', 'or_columns', 'or_layout', 'address_space'), name=True)
        require({'first_fuse', 'rows', 'columns'} <= set(values), 'array requires its complete geometry')
        rows, columns = values['rows'], values['columns']
        require(type(rows) is int and 0 < rows < 65536 and type(columns) is int and 0 < columns < 256,
                'array rows and columns must be positive')
        or_columns = number(values.get('or_columns', 0), 256, 'OR columns')
        layout = values.get('or_layout', symbol('interleaved'))
        require(layout in (symbol('interleaved'), symbol('separate')), 'unknown AND/OR array layout')
        if or_columns:
            expected = symbol('separate') if header[17] in (0, 1, 2) else symbol('interleaved')
            require(layout == expected, 'array layout does not match the native writer addressing mode')
        stride = columns + (or_columns if layout == symbol('interleaved') else 0)
        physical_extent(block, values['first_fuse'], rows * stride, fuses)
        if values.get('address_space', symbol('physical')) == symbol('physical'):
            start, stop = values['first_fuse'], values['first_fuse'] + rows * stride
            require(all(stop <= a or b <= start for a, b in occupied),
                    'physical arrays overlap; use one shared array and explicit product views')
            occupied.append((start, stop))
        values['stride'] = stride
        graph.arrays[block.name] = values
    direct = {'extension': 'extensions', 'fitter_extension': 'fitter_extensions',
              'initialize': 'initialization', 'argument': 'fitter_arguments',
              'alternative': 'alternatives'}
    for block in d.children:
        if block.kind in ('signal', 'cell', 'net'):
            resource = graph.declare(block.kind, block.name)
            require(block.parent is None, 'graph resources do not use inheritance')
            if block.fields.get('reserve') == symbol('yes'):
                require(block.fields == {'reserve': symbol('yes')} and not block.children,
                        'reserved graph resources must not carry hardware')
                continue
            if block.kind == 'signal':
                require(set(block.fields) <= {'pin', 'path', 'view', 'state', 'true_column', 'complement_column'} and
                        'pin' in block.fields and all(c.kind == 'selector' for c in block.children),
                        'signal requires a pin and named path attributes')
                aliases = {'path': 'compiler_type', 'view': 'function', 'state': 'variant'}
                values = {aliases.get(k, k): v for k, v in block.fields.items()}
                values['line'] = resource.number
                selector(block, 'selector', ('config_first_fuse', 'config_bits', 'config_value'), values, fuses)
                result = record('pin_functions', values)
                require(resource.number != 0 or result == bytes(len(result)) or
                        result == bytes(5) + bytes([19]) + bytes(len(result) - 6),
                        'reserved signal can only emit an empty compatibility view')
                resource.views.append(result)
                sections[6].append(result)
            elif block.kind == 'cell':
                require(not block.fields and block.children, 'cell requires product geometry or output choices')
                for child in block.children:
                    result = node(child, resource, graph, fuses)
                    require(graph.cell_origin == 0 or resource.number != 0 or result == bytes(len(result)),
                            'reserved cell can only emit an empty compatibility view')
                    resource.views.append(result)
                    sections[7].append(result)
                    (graph.products if child.kind in ('products', 'selection') else graph.choices).append((resource.name, result))
            else:
                require(not block.fields and block.children and all(c.kind == 'link' for c in block.children),
                        'net requires control links')
                for link in block.children:
                    values = flat(link, ('source', 'endpoint', 'member', 'source_pin',
                                         'compiler_link', 'config_value'), name=True)
                    require('source' in values and 'endpoint' in values, 'control link requires source and endpoint')
                    endpoint = values.pop('endpoint')
                    require(isinstance(endpoint, Expr) and endpoint.op == 'member',
                            'net endpoint must be pin(number).function')
                    pin, function = endpoint.args
                    require(isinstance(pin, Expr) and pin.op == 'call' and
                            len(pin.args) == 2 and pin.args[0] == symbol('pin'),
                            'net endpoint must be pin(number).function')
                    values.update(pin=pin.args[1], function=symbol(function))
                    kind, source = graph.resolve(values.pop('source'))
                    values.update(line=source.number, group=resource.number)
                    result = record('connections', values)
                    resource.views.append(result)
                    sections[10].append(result)
                    graph.routes.append((resource.name, kind, source.name, values['pin'], result))
        elif block.kind == 'drawing':
            require(block.name is None and block.parent is None and not block.fields and
                    all(c.kind == 'step' for c in block.children), 'drawing requires named plot operations')
            for step in block.children:
                sections[8].append(record('plot', flat(step, {f.name for f in catalog.FIELDS[8]}, name=True)))
        elif block.kind in direct:
            table = direct[block.kind]
            index, fields = catalog.TABLES[table]
            values = flat(block, {f.name for f in fields}, name=True)
            if block.kind == 'initialize':
                first, last = values.get('first_fuse', 0), values.get('last_fuse', 0)
                require(type(first) is int and type(last) is int and
                        0 <= first <= last < fuses.fuses and values.get('value', 0) in (0, 1),
                        'initialization must assign a binary value within the physical fuse map')
            sections[index].append(record(table, values))
    require(sections[6] and sections[7], 'native graph requires signal paths and logic cells')
    if header[17] in (1, 2):
        for resource_name, row in graph.products:
            first = int.from_bytes(row[14:18], 'little')
            count = int.from_bytes(row[31:33], 'little')
            require(not row[28] or first + count * row[28] <= fuses.fuses,
                    f'{resource_name}: separate OR clear span exceeds the physical fuse map')
    # An output OR operand is an offset into the selected bank, not an
    # absolute fuse address. Separate-plane writers advance by OR width;
    # interleaved writers address it relative to the whole physical row.
    for resource_name, offset in graph.or_offsets:
        candidates = [r for r in graph.cells[resource_name].views if r[4] == binary.ARRAY and r[28]]
        require(candidates, f'{resource_name}: OR offset requires a programmable OR bank')
        valid = False
        for row in candidates:
            count = int.from_bytes(row[31:33], 'little')
            if header[17] in (0, 1, 2):
                first = int.from_bytes(row[14:18], 'little')
                valid |= count > 0 and first + (count - 1) * row[28] + offset < fuses.fuses
            else:
                valid |= row[27] <= offset < row[27] + row[28]
        require(valid, f'{resource_name}: OR offset exceeds its native addressing span')
    require(all(len(rows) <= 65535 for rows in sections), 'native graph exceeds DL table limits')
    return dict(name=device.name, architecture='native_graph', mnemonic=name,
                variants={name: ()}, graph=graph, sections=sections, declarations=d.children)


def sections(model, options):
    require(not options, 'native graph options must use explicit family variants')
    return model['sections']
