import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { SheetCell, SheetData, SheetViewerData } from '../../api/types'
import { cn } from '../../lib/cn'

/** 1-based column number -> Excel letters (1 -> A, 27 -> AA). */
export function columnName(index: number): string {
  let value = index
  let letters = ''
  while (value > 0) {
    const remainder = (value - 1) % 26
    letters = String.fromCharCode(65 + remainder) + letters
    value = Math.floor((value - 1) / 26)
  }
  return letters
}

/** Letters -> 1-based column number (A -> 1). Returns 0 for invalid input. */
function columnIndex(letters: string): number {
  if (!/^[A-Z]{1,3}$/.test(letters)) {
    return 0
  }
  let value = 0
  for (const char of letters) {
    value = value * 26 + (char.charCodeAt(0) - 64)
  }
  return value
}

interface MergedCell {
  rowSpan: number
  colSpan: number
}

interface GridInfo {
  cells: Map<string, SheetCell>
  comments: Map<string, string>
  merged: Map<string, MergedCell>
  covered: Set<string>
}

function cellKey(row: number, col: number): string {
  return `${row}:${col}`
}

function parseRange(range: string): { r1: number; c1: number; r2: number; c2: number } | null {
  const match = /^([A-Z]{1,3})([1-9]\d*):([A-Z]{1,3})([1-9]\d*)$/.exec(range.trim().toUpperCase())
  if (!match) {
    return null
  }
  return {
    r1: Number.parseInt(match[2], 10),
    c1: columnIndex(match[1]),
    r2: Number.parseInt(match[4], 10),
    c2: columnIndex(match[3]),
  }
}

function buildGrid(sheet: SheetData): GridInfo {
  const cells = new Map<string, SheetCell>()
  for (const cell of sheet.cells) {
    cells.set(cellKey(cell.row, cell.col), cell)
  }
  const comments = new Map<string, string>()
  for (const comment of sheet.comments) {
    comments.set(comment.address, comment.text)
  }
  const merged = new Map<string, MergedCell>()
  const covered = new Set<string>()
  for (const raw of sheet.merged_ranges) {
    const parsed = parseRange(raw)
    if (!parsed) {
      continue
    }
    const { r1, c1 } = parsed
    const r2 = Math.min(parsed.r2, sheet.rows)
    const c2 = Math.min(parsed.c2, sheet.cols)
    if (r1 < 1 || c1 < 1 || r1 > r2 || c1 > c2) {
      continue
    }
    if (r1 > sheet.rows || c1 > sheet.cols) {
      continue
    }
    merged.set(cellKey(r1, c1), {
      rowSpan: r2 - r1 + 1,
      colSpan: c2 - c1 + 1,
    })
    for (let row = r1; row <= r2; row += 1) {
      for (let col = c1; col <= c2; col += 1) {
        if (row !== r1 || col !== c1) {
          covered.add(cellKey(row, col))
        }
      }
    }
  }
  return { cells, comments, merged, covered }
}

/** Format a cell value for display; formulas are shown verbatim as text. */
export function formatCellValue(cell: SheetCell | undefined): string {
  if (!cell) {
    return ''
  }
  if (cell.formula) {
    return cell.formula
  }
  if (cell.value === null || cell.value === undefined) {
    return ''
  }
  if (typeof cell.value === 'boolean') {
    return cell.value ? 'TRUE' : 'FALSE'
  }
  if (typeof cell.value === 'number') {
    const format = cell.number_format ?? ''
    if (format.includes('%')) {
      const percent = cell.value * 100
      const rounded = Math.round(percent * 100) / 100
      return `${rounded}%`
    }
    return String(cell.value)
  }
  return String(cell.value)
}

export function formatComputedValue(value: string | number | boolean): string {
  if (typeof value === 'boolean') {
    return value ? 'TRUE' : 'FALSE'
  }
  return String(value)
}

function columnWidth(letter: string, widths: Record<string, number>): number {
  const width = widths[letter]
  if (!width || !Number.isFinite(width)) {
    return 96
  }
  return Math.min(420, Math.max(48, Math.round(width * 8 + 16)))
}

/**
 * Read-only spreadsheet viewer (Step 3.5.1 T1): sheet tabs, frozen column
 * letters / row numbers (A1 addresses), merged cells, formulas as text,
 * comment markers with tooltips, column widths and a truncation notice.
 * Server JSON is rendered through React only — no raw HTML injection.
 */
export function SheetViewer({ data }: { data: SheetViewerData }): JSX.Element {
  const { t } = useTranslation()
  const [active, setActive] = useState(0)
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([])

  useEffect(() => {
    setActive(0)
  }, [data])

  const sheets = data.sheets
  const index = active < sheets.length ? active : 0
  const sheet = sheets[index] ?? null
  const grid = useMemo(() => (sheet ? buildGrid(sheet) : null), [sheet])
  const truncated = Boolean(data.truncated || sheet?.truncated)

  const selectTab = (next: number): void => {
    if (!sheets.length) {
      return
    }
    const wrapped = (next + sheets.length) % sheets.length
    setActive(wrapped)
    tabRefs.current[wrapped]?.focus()
  }

  const rows = sheet && grid ? Array.from({ length: sheet.rows }, (_, i) => i + 1) : []
  const cols = sheet && grid ? Array.from({ length: sheet.cols }, (_, i) => i + 1) : []

  return (
    <div
      className="mx-auto flex max-h-[84vh] w-full max-w-[1240px] flex-col gap-2"
      data-testid="sheet-viewer"
    >
      {sheets.length > 0 ? (
        <div
          role="tablist"
          aria-label={t('attach.sheetTabs')}
          className="flex flex-wrap items-center gap-1"
        >
          {sheets.map((item, itemIndex) => {
            const selected = itemIndex === index
            return (
              <button
                key={`${item.name}-${itemIndex}`}
                ref={(node) => {
                  tabRefs.current[itemIndex] = node
                }}
                type="button"
                role="tab"
                id={`sheet-tab-${itemIndex}`}
                aria-selected={selected}
                aria-controls="sheet-tabpanel"
                tabIndex={selected ? 0 : -1}
                onClick={() => setActive(itemIndex)}
                onKeyDown={(event) => {
                  if (event.key === 'ArrowRight') {
                    event.preventDefault()
                    selectTab(itemIndex + 1)
                  } else if (event.key === 'ArrowLeft') {
                    event.preventDefault()
                    selectTab(itemIndex - 1)
                  } else if (event.key === 'Home') {
                    event.preventDefault()
                    selectTab(0)
                  } else if (event.key === 'End') {
                    event.preventDefault()
                    selectTab(sheets.length - 1)
                  }
                }}
                className={cn(
                  'max-w-[280px] truncate rounded-t-lg border border-b-0 px-3 py-1.5 text-xs font-medium transition-colors',
                  selected
                    ? 'border-line bg-surface text-content-strong'
                    : 'border-transparent bg-surface-muted/50 text-content-muted hover:bg-surface-muted hover:text-content',
                )}
              >
                {item.name}
              </button>
            )
          })}
        </div>
      ) : null}

      {truncated ? (
        <p
          role="status"
          className="rounded-md border border-warning/40 bg-warning/10 px-3 py-1.5 text-[11px] text-warning"
        >
          {t('attach.sheetTruncated')}
        </p>
      ) : null}

      <div
        id="sheet-tabpanel"
        role="tabpanel"
        aria-labelledby={sheets.length > 0 ? `sheet-tab-${index}` : undefined}
        className="min-h-0 flex-1 overflow-auto rounded-lg border border-line bg-surface shadow-2xl"
      >
        {!sheet || !grid || sheet.rows === 0 || sheet.cols === 0 ? (
          <p className="p-6 text-sm text-content-muted">{t('attach.sheetEmpty')}</p>
        ) : (
          <table
            role="grid"
            aria-label={t('attach.sheetGrid', { name: sheet.name })}
            className="border-separate border-spacing-0 text-[12.5px] leading-5 text-content"
          >
            <colgroup>
              <col style={{ width: 44 }} />
              {cols.map((col) => {
                const letter = columnName(col)
                return (
                  <col key={letter} style={{ width: columnWidth(letter, sheet.column_widths) }} />
                )
              })}
            </colgroup>
            <thead>
              <tr>
                <th
                  scope="col"
                  aria-label={t('attach.sheetCorner')}
                  className="sticky left-0 top-0 z-30 h-7 w-11 border-b border-r border-line bg-surface-muted text-[11px] font-semibold text-content-muted"
                />
                {cols.map((col) => {
                  const letter = columnName(col)
                  return (
                    <th
                      key={letter}
                      scope="col"
                      className="sticky top-0 z-20 h-7 min-w-[48px] border-b border-r border-line bg-surface-muted px-2 text-center text-[11px] font-semibold text-content-muted"
                    >
                      {letter}
                    </th>
                  )
                })}
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row}>
                  <th
                    scope="row"
                    className="sticky left-0 z-10 h-7 w-11 border-b border-r border-line bg-surface-muted px-1 text-center text-[11px] font-medium text-content-muted"
                  >
                    {row}
                  </th>
                  {cols.map((col) => {
                    const key = cellKey(row, col)
                    if (grid.covered.has(key)) {
                      return null
                    }
                    const cell = grid.cells.get(key)
                    const address = `${columnName(col)}${row}`
                    const merged = grid.merged.get(key)
                    const comment = grid.comments.get(address)
                    const text = formatCellValue(cell)
                    const isFormula = Boolean(cell?.formula)
                    const hasComputedValue =
                      isFormula &&
                      cell?.computed_status === 'ok' &&
                      cell.computed_value !== null &&
                      cell.computed_value !== undefined
                    const computedText =
                      hasComputedValue && cell?.computed_value !== undefined
                        ? `≈ ${formatComputedValue(cell.computed_value as string | number | boolean)}`
                        : null
                    const formulaUnknown =
                      isFormula &&
                      !hasComputedValue &&
                      (cell?.computed_status === 'unsupported' ||
                        cell?.computed_status === 'error')
                    const formulaHint = computedText
                      ? t('attach.sheetFormulaApprox')
                      : formulaUnknown
                        ? t('attach.sheetFormulaUnknown')
                        : null
                    return (
                      <td
                        key={col}
                        data-address={address}
                        rowSpan={merged?.rowSpan && merged.rowSpan > 1 ? merged.rowSpan : undefined}
                        colSpan={merged?.colSpan && merged.colSpan > 1 ? merged.colSpan : undefined}
                        title={
                          formulaHint ??
                          (cell?.number_format
                            ? t('attach.sheetNumberFormat', { format: cell.number_format })
                            : undefined)
                        }
                        className={cn(
                          'h-7 max-w-[420px] border-b border-r border-line px-2 py-0.5 align-middle',
                          cell?.bold && 'font-semibold',
                          cell?.italic && 'italic',
                          isFormula && 'bg-accent/5 font-mono text-accent-soft',
                        )}
                        style={{ textAlign: cell?.align ?? undefined }}
                      >
                        <span className="block truncate">{text}</span>
                        {computedText ? (
                          <span
                            className="block truncate text-[10px] leading-4 text-accent-soft/80"
                            title={t('attach.sheetFormulaApprox')}
                            aria-label={t('attach.sheetFormulaApprox')}
                          >
                            {computedText}
                          </span>
                        ) : null}
                        {comment ? (
                          <span
                            role="note"
                            title={comment}
                            aria-label={t('attach.sheetComment', { address, text: comment })}
                            className="ml-1 inline-block cursor-help align-super text-[10px] font-bold text-warning"
                          >
                            •
                          </span>
                        ) : null}
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}
