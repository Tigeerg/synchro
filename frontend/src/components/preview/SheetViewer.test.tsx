// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import i18n from '../../i18n'
import type { SheetViewerData } from '../../api/types'
import { SheetViewer } from './SheetViewer'

const DATA: SheetViewerData = {
  filename: 'report.xlsx',
  format: 'xlsx',
  truncated: true,
  sheets: [
    {
      name: 'Данные',
      rows: 3,
      cols: 3,
      column_widths: { A: 24 },
      merged_ranges: ['A3:B3'],
      comments: [{ address: 'A2', text: 'Заметка к ячейке' }],
      truncated: true,
      cells: [
        {
          address: 'A1',
          row: 1,
          col: 1,
          value: 'Имя',
          formula: null,
          type: 'string',
          bold: true,
          italic: false,
          align: null,
          number_format: null,
        },
        {
          address: 'B2',
          row: 2,
          col: 2,
          value: null,
          formula: '=SUM(B1:B2)',
          type: 'formula',
          bold: false,
          italic: false,
          align: 'right',
          number_format: null,
        },
        {
          address: 'A3',
          row: 3,
          col: 1,
          value: 'Итого',
          formula: null,
          type: 'string',
          bold: false,
          italic: false,
          align: null,
          number_format: null,
        },
      ],
    },
    {
      name: 'Сводка',
      rows: 1,
      cols: 1,
      column_widths: {},
      merged_ranges: [],
      comments: [],
      truncated: false,
      cells: [
        {
          address: 'A1',
          row: 1,
          col: 1,
          value: 42,
          formula: null,
          type: 'number',
          bold: false,
          italic: false,
          align: null,
          number_format: null,
        },
      ],
    },
  ],
}

describe('SheetViewer', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('renders sheet tabs, A1 headers, formulas, merges, comments and truncation', () => {
    render(<SheetViewer data={DATA} />)
    const tabs = screen.getAllByRole('tab')
    expect(tabs.map((tab) => tab.textContent)).toEqual(['Данные', 'Сводка'])
    expect(tabs[0].getAttribute('aria-selected')).toBe('true')

    // Column letters and row numbers (A1 addressing).
    expect(screen.getByRole('columnheader', { name: 'A' })).toBeTruthy()
    expect(screen.getByRole('columnheader', { name: 'C' })).toBeTruthy()
    expect(screen.getByRole('rowheader', { name: '1' })).toBeTruthy()

    expect(screen.getByText('Имя')).toBeTruthy()
    expect(screen.getByText('=SUM(B1:B2)')).toBeTruthy()
    const merged = document.querySelector('td[data-address="A3"]') as HTMLTableCellElement | null
    expect(merged?.getAttribute('colspan')).toBe('2')
    expect(document.querySelector('td[data-address="B3"]')).toBeNull()

    // Comment marker carries a tooltip (title) and accessible label.
    const marker = document.querySelector('[role="note"]') as HTMLElement | null
    expect(marker?.getAttribute('title')).toBe('Заметка к ячейке')

    expect(screen.getByRole('status').textContent).toContain('Showing part of the spreadsheet')

    // Column width from the server becomes a <col> width in pixels.
    const cols = document.body.querySelectorAll('colgroup col')
    expect((cols[1] as HTMLElement).style.width).toBe('208px')
  })

  it('switches sheets on click and keyboard arrows', () => {
    render(<SheetViewer data={DATA} />)
    const tabs = screen.getAllByRole('tab')
    fireEvent.click(tabs[1])
    expect(screen.getByText('42')).toBeTruthy()
    expect(tabs[1].getAttribute('aria-selected')).toBe('true')

    fireEvent.keyDown(tabs[1], { key: 'ArrowLeft' })
    expect(screen.getByText('Имя')).toBeTruthy()
    expect(tabs[0].getAttribute('aria-selected')).toBe('true')
  })

  it('shows an empty state when the sheet has no rows', () => {
    render(
      <SheetViewer
        data={{
          filename: 'empty.csv',
          format: 'csv',
          truncated: false,
          sheets: [
            {
              name: 'empty',
              rows: 0,
              cols: 0,
              column_widths: {},
              merged_ranges: [],
              comments: [],
              cells: [],
              truncated: false,
            },
          ],
        }}
      />,
    )
    expect(screen.getByText('This sheet has no data.')).toBeTruthy()
  })
})
