// SPDX-License-Identifier: BSD-2-Clause
import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowDown,
  ArrowUp,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  Grid2X2,
  Plus,
  Trash2,
} from 'lucide-react';
import {
  appendVector,
  changeVectorCell,
  deleteVector,
  moveVector,
  parseVectorDocument,
  vectorStates,
  type VectorCell,
} from './vector_document';
import './vector-editor.css';

export interface VectorEditorProps {
  text: string;
  onChange(text: string): void;
  readOnly?: boolean;
  source?: string;
}

const labels: Record<string, string> = {
  '0': 'Drive low',
  '1': 'Drive high',
  C: 'Clock pulse',
  K: 'Inverted clock pulse',
  P: 'Preload',
  L: 'Expect low',
  H: 'Expect high',
  Z: 'Expect high impedance',
  X: 'Undefined input or expected undefined output',
  '*': 'Show output without checking',
  N: 'Do not check output',
  R: 'Random input',
};
const pageSize = 100;

function CellInput({
  cell,
  label,
  readOnly,
  onSelect,
  onCommit,
}: {
  cell: VectorCell;
  label: string;
  readOnly: boolean;
  onSelect(): void;
  onCommit(value: string): boolean;
}) {
  const [draft, setDraft] = useState(cell.text);
  const skipBlur = useRef(false);
  useEffect(() => setDraft(cell.text), [cell.text]);
  const commit = () => {
    if (draft !== cell.text && !onCommit(draft)) {
      setDraft(cell.text);
      return false;
    }
    return true;
  };
  return (
    <input
      className={`vector-value ${cell.width > 1 ? 'vector-bus' : `vector-state-${cell.states}`}`}
      aria-label={label}
      title={cell.width > 1 ? `${cell.width} bits · ${cell.states}` : labels[cell.states]}
      value={draft}
      readOnly={readOnly}
      spellCheck={false}
      autoComplete="off"
      onFocus={(event) => {
        onSelect();
        event.currentTarget.select();
      }}
      onChange={(event) => setDraft(event.currentTarget.value)}
      onBlur={() => {
        if (!skipBlur.current) commit();
        skipBlur.current = false;
      }}
      onKeyDown={(event) => {
        if (
          (event.metaKey || event.ctrlKey) &&
          (event.key.toLowerCase() === 's' || event.key === 'Enter')
        ) {
          // Apply the cell before the application's save/build shortcut reads
          // its buffers. The next task observes the committed React update.
          event.preventDefault();
          event.stopPropagation();
          if (commit()) {
            const { key, metaKey, ctrlKey, shiftKey, altKey } = event;
            skipBlur.current = true;
            event.currentTarget.blur();
            setTimeout(
              () =>
                window.dispatchEvent(
                  new KeyboardEvent('keydown', { key, metaKey, ctrlKey, shiftKey, altKey }),
                ),
              0,
            );
          }
          return;
        }
        if (event.key === 'Enter') {
          event.preventDefault();
          event.currentTarget.blur();
        }
        if (event.key === 'Escape') {
          event.preventDefault();
          event.stopPropagation();
          skipBlur.current = true;
          setDraft(cell.text);
          event.currentTarget.blur();
        }
      }}
    />
  );
}

export default function VectorEditor({
  text,
  onChange,
  readOnly = false,
  source = '',
}: VectorEditorProps) {
  const parsed = useMemo(() => {
    try {
      return { document: parseVectorDocument(text, source), error: '' };
    } catch (error) {
      return { document: undefined, error: (error as Error).message };
    }
  }, [text, source]);
  const [selected, setSelected] = useState<{ row: number; cell: number }>();
  const [error, setError] = useState('');
  const [page, setPage] = useState(0);
  useEffect(() => setError(''), [text]);
  if (!parsed.document)
    return (
      <section className="vector-unavailable" aria-label="Vector editor unavailable">
        <CircleAlert size={28} />
        <h2>Open this vector file in the source editor</h2>
        <p>{parsed.error}</p>
        <span>The file has not been changed.</span>
      </section>
    );
  const document = parsed.document;
  const selectedRow = selected && document.rows[selected.row];
  const selectedCell = selectedRow && selectedRow.cells[selected!.cell];
  const pages = Math.max(1, Math.ceil(document.rows.length / pageSize));
  const visiblePage = Math.min(page, pages - 1);
  const visibleRows = document.rows.slice(visiblePage * pageSize, (visiblePage + 1) * pageSize);
  function edit(action: () => string): boolean {
    if (readOnly) return false;
    try {
      const next = action();
      setError('');
      onChange(next);
      return true;
    } catch (error) {
      setError((error as Error).message);
      return false;
    }
  }
  function move(direction: -1 | 1) {
    if (!selected) return;
    if (edit(() => moveVector(document, selected.row, direction))) {
      setSelected({ row: selected.row + direction, cell: selected.cell });
      setPage(Math.floor((selected.row + direction) / pageSize));
    }
  }
  return (
    <section className="vector-editor" aria-label="Graphical test vectors">
      <div className="vector-toolbar">
        <div className="vector-title">
          <Grid2X2 size={16} />
          <strong>Test vectors</strong>
          <span>
            {document.steps.toLocaleString()} steps · {document.columns.length} signals
          </span>
        </div>
        <div className="vector-actions">
          <button
            type="button"
            title="Move selected vector up"
            aria-label="Move vector up"
            disabled={readOnly || !selectedRow || selected?.row === 0}
            onClick={() => move(-1)}
          >
            <ArrowUp size={15} />
          </button>
          <button
            type="button"
            title="Move selected vector down"
            aria-label="Move vector down"
            disabled={readOnly || !selectedRow || selected?.row === document.rows.length - 1}
            onClick={() => move(1)}
          >
            <ArrowDown size={15} />
          </button>
          <button
            type="button"
            title="Delete selected vector, including its repeat and attached notes"
            aria-label="Delete vector"
            disabled={readOnly || !selectedRow}
            onClick={() => {
              if (selected && edit(() => deleteVector(document, selected.row)))
                setSelected(undefined);
            }}
          >
            <Trash2 size={15} />
          </button>
          <span className="vector-divider" />
          <button
            type="button"
            className="vector-add"
            disabled={readOnly}
            onClick={() => {
              if (edit(() => appendVector(document))) {
                setSelected({ row: document.rows.length, cell: 0 });
                setPage(Math.floor(document.rows.length / pageSize));
              }
            }}
          >
            <Plus size={15} />
            Add vector
          </button>
        </div>
      </div>
      {error && (
        <div className="vector-error" role="alert">
          <CircleAlert size={15} />
          {error}
        </div>
      )}
      <div className="vector-table-scroll">
        <table className="vector-table">
          <caption>Input states and expected outputs. Quoted values span their bus bits.</caption>
          <thead>
            <tr>
              <th className="vector-index" scope="col">
                Step
              </th>
              {document.columns.map((column, index) => (
                <th scope="col" key={index}>
                  {column.group && <span className="vector-group">{column.group}</span>}
                  {column.name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visibleRows.map((row, offset) => {
              const rowIndex = visiblePage * pageSize + offset;
              return (
                <tr key={rowIndex} className={selected?.row === rowIndex ? 'vector-selected' : ''}>
                  <th scope="row" className="vector-index">
                    <button
                      type="button"
                      aria-label={`Select vector ${rowIndex + 1}`}
                      aria-pressed={selected?.row === rowIndex}
                      onClick={() => setSelected({ row: rowIndex, cell: 0 })}
                      title={`Source line ${row.line}${row.messages.length ? ` · ${row.messages.join(' · ')}` : ''}`}
                    >
                      <span>{row.step.toLocaleString()}</span>
                      {row.repeat > 1 && <small>×{row.repeat}</small>}
                      {row.messages.length > 0 && (
                        <i className="vector-note" aria-label={row.messages.join('. ')} />
                      )}
                    </button>
                  </th>
                  {row.cells.map((cell, cellIndex) => (
                    <td
                      key={cell.column}
                      colSpan={cell.width}
                      className={
                        selected?.row === rowIndex && selected.cell === cellIndex
                          ? 'vector-active'
                          : ''
                      }
                    >
                      <CellInput
                        cell={cell}
                        label={`Vector ${rowIndex + 1}, ${document.columns[cell.column].group || document.columns[cell.column].name}${cell.width > 1 ? `, ${cell.width} bits` : ''}`}
                        readOnly={readOnly}
                        onSelect={() => setSelected({ row: rowIndex, cell: cellIndex })}
                        onCommit={(value) =>
                          edit(() => changeVectorCell(document, rowIndex, cellIndex, value))
                        }
                      />
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
        {!document.rows.length && (
          <div className="vector-empty">
            <Grid2X2 size={30} />
            <h3>Start with a test vector</h3>
            <p>Add a row, then choose an input state or expected output for each signal.</p>
          </div>
        )}
      </div>
      <div className="vector-palette" aria-label="Vector states">
        <span>
          {selectedCell
            ? `${selectedCell.width > 1 ? `${selectedCell.width}-bit value` : document.columns[selectedCell.column].name}`
            : 'Choose a cell'}
        </span>
        {vectorStates.map((value) => (
          <button
            type="button"
            key={value}
            title={labels[value]}
            aria-label={`${value}: ${labels[value]}`}
            disabled={readOnly || !selectedCell || selectedCell.width !== 1}
            onClick={() => {
              if (selected)
                edit(() => changeVectorCell(document, selected.row, selected.cell, value));
            }}
          >
            {value}
          </button>
        ))}
      </div>
      <div className="vector-footer">
        <span>
          {selectedRow?.messages.length
            ? selectedRow.messages.join(' · ')
            : `Base ${document.radix} · 'value' drives inputs · "value" checks outputs`}
        </span>
        {pages > 1 && (
          <div className="vector-pages">
            <button
              type="button"
              aria-label="Previous vector page"
              disabled={visiblePage === 0}
              onClick={() => setPage(visiblePage - 1)}
            >
              <ChevronLeft size={14} />
            </button>
            <span>
              {visiblePage + 1} / {pages}
            </span>
            <button
              type="button"
              aria-label="Next vector page"
              disabled={visiblePage === pages - 1}
              onClick={() => setPage(visiblePage + 1)}
            >
              <ChevronRight size={14} />
            </button>
          </div>
        )}
        <span>{readOnly ? 'Read only' : 'Enter to apply · Esc to cancel'}</span>
      </div>
    </section>
  );
}
