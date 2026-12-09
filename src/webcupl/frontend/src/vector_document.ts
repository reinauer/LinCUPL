// SPDX-License-Identifier: BSD-2-Clause
// Source ranges keep edits independent of a document's spelling and layout.
export const vectorStates = ['0', '1', 'C', 'K', 'P', 'L', 'H', 'Z', 'X', '*', 'N', 'R'] as const;
const statePattern = /^[01CKPLHZX*NR]$/i;
const namePattern = /^!?[A-Za-z_][\w$]*$/;
type Span = { start: number; end: number };
export interface VectorColumn {
  name: string;
  group: string;
  // Only a FIELD's first member changes quoted-literal width in csim.
  fieldWidth: number;
}
export interface VectorCell extends Span {
  text: string;
  column: number;
  width: number;
  states: string;
}
export interface VectorRow extends Span {
  blockStart: number;
  line: number;
  step: number;
  repeat: number;
  messages: string[];
  cells: VectorCell[];
}
export interface VectorDocument {
  text: string;
  source: string;
  columns: VectorColumn[];
  rows: VectorRow[];
  radix: number;
  bodyStart: number;
  newline: string;
  steps: number;
}

function problem(text: string, offset: number, message: string): never {
  const line = text.slice(0, offset).split(/\r\n|\r|\n/).length;
  throw new Error(`Line ${line}: ${message}`);
}

function maskComments(text: string): string {
  const result = text.split('');
  let quote = '';
  for (let i = 0; i < text.length; i++) {
    if (quote) {
      if (text[i] === quote) quote = '';
      else if (text[i] === '\n' || text[i] === '\r') quote = '';
    } else if (text[i] === '"' || text[i] === "'") quote = text[i];
    else if (text.slice(i, i + 2) === '/*') {
      const end = text.indexOf('*/', i + 2);
      if (end < 0) problem(text, i, 'The block comment is not closed.');
      for (let j = i; j < end + 2; j++) if (!/[\r\n]/.test(text[j])) result[j] = ' ';
      i = end + 1;
    }
  }
  return result.join('');
}

function splitStatements(
  text: string,
  masked: string,
  end: number,
): Array<Span & { value: string }> {
  const statements: Array<Span & { value: string }> = [];
  let start = 0,
    quote = '';
  for (let i = 0; i < end; i++) {
    const char = masked[i];
    if (quote) {
      if (char === quote) quote = '';
    } else if (char === '"' || char === "'") quote = char;
    else if (char === ';') {
      statements.push({ start, end: i + 1, value: masked.slice(start, i).trim() });
      start = i + 1;
    }
  }
  if (masked.slice(start, end).trim())
    problem(text, start, 'A header statement is missing its semicolon.');
  return statements;
}

function names(body: string): string[] {
  const members: string[] = [];
  for (const item of body.split(',')) {
    const token = item.trim().replace(/^!\s+/, '!');
    if (namePattern.test(token)) members.push(token);
    else {
      const range = /^(!?)([A-Za-z_][\w$]*?)(\d+)\s*\.\.\s*([A-Za-z_][\w$]*?)?(\d+)$/.exec(token);
      if (!range || (range[4] && range[4] !== range[2]))
        throw new Error(
          `Unsupported signal or range “${token}”. Use the source editor for this declaration.`,
        );
      const first = Number(range[3]),
        last = Number(range[5]);
      if (
        !Number.isSafeInteger(first) ||
        !Number.isSafeInteger(last) ||
        Math.abs(last - first) > 511
      )
        throw new Error('Signal ranges must contain at most 512 members.');
      // Zero-padded ranges do not have one consistent spelling in all readers.
      if (/^0\d/.test(range[3]) || /^0\d/.test(range[5]))
        throw new Error('Use explicit signal names for zero-padded ranges in the vector editor.');
      for (let value = first; ; value += first <= last ? 1 : -1) {
        members.push(range[1] + range[2] + value);
        if (value === last) break;
      }
    }
    if (members.length > 512) throw new Error('The vector editor supports at most 512 columns.');
  }
  return members;
}

function fieldDeclarations(source: string): Map<string, string> {
  const fields = new Map<string, string>();
  const masked = maskComments(source).replace(/"[^"\r\n]*"|'[^'\r\n]*'/g, (value) =>
    ' '.repeat(value.length),
  );
  for (const match of masked.matchAll(/\b(?:FIELD|FLD)\s+([A-Za-z_][\w$]*)\s*=\s*([^;]+);/gi)) {
    const key = match[1].toLowerCase();
    if (fields.has(key))
      throw new Error(`The companion source declares FIELD ${match[1]} more than once.`);
    fields.set(key, match[2].trim());
  }
  return fields;
}

function quotedStates(raw: string, radix: number, fieldWidth: number): string {
  const quote = raw[0];
  if (raw.length < 3 || raw.at(-1) !== quote || (quote !== '"' && quote !== "'"))
    throw new Error('Close the quoted bus value with the same quote character.');
  const value = raw.slice(1, -1).toUpperCase();
  if (value.length > 1024) throw new Error('A quoted value exceeds the simulator token limit.');
  const bitsPerDigit = radix === 2 ? 1 : radix === 8 ? 3 : 4;
  const width = fieldWidth > 1 ? fieldWidth : value.length * bitsPerDigit;
  if (width > 512) throw new Error('The quoted value exceeds 512 bits.');
  // csim broadcasts a leading state. Reject ambiguous mixtures rather than
  // present them as numeric digits or a per-digit X/Z mask.
  if (/^[HLZXPKN*R]+$/.test(value)) {
    if (![...value].every((state) => state === value[0]))
      throw new Error('A quoted state must be uniform, such as "X" or "ZZ".');
    if (value[0] === '*' && value.length > 9)
      throw new Error('Long repeated star literals need individual states in the source editor.');
    return value[0].repeat(width);
  }
  const digits =
    radix === 16 ? /^[0-9A-F]+$/ : radix === 10 ? /^\d+$/ : radix === 8 ? /^[0-7]+$/ : /^[01]+$/;
  if (!digits.test(value)) throw new Error(`Enter base-${radix} digits or a uniform quoted state.`);
  let number = 0n;
  for (const digit of value) {
    number = number * BigInt(radix) + BigInt(parseInt(digit, radix));
    if (number > 0xffffffffn)
      throw new Error(
        'csim numeric literals are limited to 32 bits; enter individual states for a wider bus.',
      );
  }
  const binary = number.toString(2);
  if (binary.length > width) throw new Error(`This value does not fit in ${width} bits.`);
  return binary
    .padStart(width, '0')
    .replace(/[01]/g, (bit) => (quote === "'" ? bit : bit === '0' ? 'L' : 'H'));
}

export function parseVectorDocument(text: string, source = ''): VectorDocument {
  const masked = maskComments(text);
  // Search outside quoted header values, messages and comments.
  const keywords = masked.replace(/"[^"\r\n]*"|'[^'\r\n]*'/g, (value) => ' '.repeat(value.length));
  const vectors = [...keywords.matchAll(/\bVECTORS\s*:/gi)];
  const orders = [...keywords.matchAll(/\bORDER\s*:/gi)];
  if (vectors.length !== 1 || orders.length !== 1)
    throw new Error(
      'The vector editor needs one ORDER and one VECTORS section. Use the source editor for multiple sections.',
    );
  const vectorStart = vectors[0].index!;
  if (orders[0].index! > vectorStart) problem(text, vectorStart, 'ORDER must precede VECTORS.');
  const fields = fieldDeclarations(source);
  let order = '',
    radix = 16;
  for (const statement of splitStatements(text, masked, vectorStart)) {
    const value = statement.value;
    if (!value) continue;
    const field = /^(?:FIELD|FLD)\s+([A-Za-z_][\w$]*)\s*=\s*(.+)$/is.exec(value);
    const base = /^BASE\s*:\s*(hex|octal|decimal|binary)$/i.exec(value);
    const ordering = /^ORDER\s*:\s*(.+)$/is.exec(value);
    if (field) fields.set(field[1].toLowerCase(), field[2].trim());
    else if (base) radix = { hex: 16, octal: 8, decimal: 10, binary: 2 }[base[1].toLowerCase()]!;
    else if (ordering) order = ordering[1];
    else if (
      !/^(Name|PartNo|Date|Revision|Rev|Designer|Company|Assembly|Assy|Location|Loc|Device)\s+[^;]*$/is.test(
        value,
      )
    )
      problem(text, statement.start, 'This header construct needs the source editor.');
  }
  const columns: VectorColumn[] = [];
  for (const token of order.split(',')) {
    const label = token.trim().replace(/^!\s+/, '!');
    if (/^%\s*\d+$/.test(label)) continue;
    const field = fields.get(label.replace(/^!/, '').toLowerCase());
    if (field) {
      if (!/^\[[\s\S]*\]$/.test(field))
        throw new Error(`FIELD ${label} must use an explicit bracketed member list.`);
      const members = names(field.slice(1, -1));
      if (members.some((name) => fields.has(name.replace(/^!/, '').toLowerCase())))
        throw new Error(`Nested FIELD ${label} needs the source editor.`);
      members.forEach((name, index) =>
        columns.push({ name, group: label, fieldWidth: index === 0 ? members.length : 1 }),
      );
    } else {
      names(label).forEach((name) => columns.push({ name, group: '', fieldWidth: 1 }));
    }
  }
  if (!columns.length || columns.length > 512)
    throw new Error('ORDER must contain between 1 and 512 signals.');
  const afterColon = vectorStart + vectors[0][0].length;
  const remainder = masked.slice(afterColon).match(/^[^\r\n]*/)?.[0] ?? '';
  if (remainder.trim())
    problem(text, afterColon, 'Put the first vector on the line after VECTORS:.');
  const newline = text.match(/\r\n|\r|\n/)?.[0] ?? '\n';
  const bodyStart =
    afterColon +
    remainder.length +
    (masked.slice(afterColon + remainder.length).match(/^(\r\n|\r|\n)/)?.[0].length ?? 0);
  const rows: VectorRow[] = [];
  let blockStart = bodyStart,
    repeat = 1,
    hasRepeat = false,
    steps = 0;
  let lineNumber = text.slice(0, bodyStart).split(/\r\n|\r|\n/).length;
  let messages: string[] = [];
  for (const line of masked.slice(bodyStart).matchAll(/([^\r\n]*)(\r\n|\r|\n|$)/g)) {
    if (!line[0]) continue;
    const sourceLine = lineNumber++;
    const start = bodyStart + line.index!;
    const value = line[1].trim();
    if (!value) continue;
    if (value.startsWith('$')) {
      const msg = /^\$MSG\s+"([^"\r\n]*)"\s*;\s*$/i.exec(value);
      const times = /^\$REPEAT\s+(\d+)\s*;\s*$/i.exec(value);
      if (msg) messages.push(msg[1]);
      else if (times && !hasRepeat) {
        repeat = Number(times[1]);
        if (!Number.isSafeInteger(repeat) || repeat < 1 || repeat > 0x7fffffff)
          problem(text, start, '$REPEAT must be between 1 and 2147483647.');
        hasRepeat = true;
      } else
        problem(
          text,
          start,
          'Only $MSG and one $REPEAT per row are supported here. Use the source editor for control flow or other directives.',
        );
      continue;
    }
    const cells: VectorCell[] = [];
    let column = 0;
    for (let cursor = 0; cursor < line[1].length;) {
      const char = line[1][cursor];
      if (/\s/.test(char)) {
        cursor++;
        continue;
      }
      if (column >= columns.length)
        problem(
          text,
          start + cursor,
          'Too many states for ORDER. A companion FIELD definition may be missing.',
        );
      const begin = cursor;
      let states: string;
      if (char === '"' || char === "'") {
        const end = line[1].indexOf(char, cursor + 1);
        if (end < 0) problem(text, start + cursor, 'The bus value has no closing quote.');
        cursor = end + 1;
        try {
          states = quotedStates(line[1].slice(begin, cursor), radix, columns[column].fieldWidth);
        } catch (error) {
          problem(text, start + begin, (error as Error).message);
        }
      } else {
        if (!statePattern.test(char))
          problem(text, start + cursor, `“${char}” is not a supported vector state.`);
        states = char.toUpperCase();
        cursor++;
      }
      if (column + states.length > columns.length)
        problem(
          text,
          start + begin,
          'This value extends past ORDER. Supply the companion source for named fields.',
        );
      cells.push({
        start: start + begin,
        end: start + cursor,
        text: text.slice(start + begin, start + cursor),
        column,
        width: states.length,
        states,
      });
      column += states.length;
    }
    if (column !== columns.length)
      problem(
        text,
        start,
        `This row has ${column} states; ORDER needs ${columns.length}. Supply companion FIELD definitions if needed.`,
      );
    rows.push({
      start,
      end: start + line[0].length,
      blockStart,
      line: sourceLine,
      step: steps + 1,
      repeat,
      messages,
      cells,
    });
    steps += repeat;
    if (!Number.isSafeInteger(steps)) problem(text, start, 'The total vector count is too large.');
    blockStart = start + line[0].length;
    repeat = 1;
    hasRepeat = false;
    messages = [];
  }
  if (hasRepeat) problem(text, blockStart, '$REPEAT has no following vector.');
  return { text, source, columns, rows, radix, bodyStart, newline, steps };
}

function checked(document: VectorDocument, text: string): string {
  parseVectorDocument(text, document.source);
  return text;
}

export function changeVectorCell(
  document: VectorDocument,
  rowIndex: number,
  cellIndex: number,
  value: string,
): string {
  const cell = document.rows[rowIndex]?.cells[cellIndex];
  if (!cell) throw new Error('Select a vector cell first.');
  const replacement = value.trim();
  const states =
    replacement.startsWith('"') || replacement.startsWith("'")
      ? quotedStates(replacement, document.radix, document.columns[cell.column].fieldWidth)
      : [...replacement].every((char) => statePattern.test(char))
        ? replacement
        : '';
  if (states.length !== cell.width)
    throw new Error(
      `Enter exactly ${cell.width} state${cell.width === 1 ? '' : 's'}; keep quotes around numeric bus values.`,
    );
  return checked(
    document,
    document.text.slice(0, cell.start) + replacement + document.text.slice(cell.end),
  );
}

export function appendVector(document: VectorDocument): string {
  const at = document.rows.at(-1)?.end ?? document.bodyStart;
  const prefix = at > 0 && !/[\r\n]/.test(document.text[at - 1]) ? document.newline : '';
  return checked(
    document,
    document.text.slice(0, at) +
      prefix +
      document.columns.map(() => 'X').join(' ') +
      document.newline +
      document.text.slice(at),
  );
}

export function deleteVector(document: VectorDocument, rowIndex: number): string {
  const row = document.rows[rowIndex];
  if (!row) throw new Error('Select a vector first.');
  return checked(document, document.text.slice(0, row.blockStart) + document.text.slice(row.end));
}

export function moveVector(document: VectorDocument, rowIndex: number, direction: -1 | 1): string {
  const first = Math.min(rowIndex, rowIndex + direction);
  const left = document.rows[first],
    right = document.rows[first + 1];
  if (!left || !right) throw new Error('The vector cannot move further in this direction.');
  const before = document.text.slice(left.blockStart, left.end);
  const after = document.text.slice(right.blockStart, right.end);
  const separator = /[\r\n]$/.test(after) ? '' : document.newline;
  return checked(
    document,
    document.text.slice(0, left.blockStart) +
      after +
      separator +
      before +
      document.text.slice(right.end),
  );
}
