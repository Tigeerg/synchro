// @vitest-environment jsdom
import { render, screen, waitFor } from '@testing-library/react'
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import * as XLSX from 'xlsx'
import i18n from '../../i18n'
import type { SheetViewerData } from '../../api/types'
import { clearPreviewCache } from '../../lib/previewCache'
import { FilePreviewController } from './FilePreviewController'

function textBytes(value: string): ArrayBuffer {
  return new TextEncoder().encode(value).buffer as ArrayBuffer
}

beforeAll(() => {
  if (typeof Blob.prototype.arrayBuffer !== 'function') {
    Blob.prototype.arrayBuffer = function arrayBuffer(this: Blob): Promise<ArrayBuffer> {
      return new Promise((resolve, reject) => {
        const reader = new FileReader()
        reader.onload = () => resolve(reader.result as ArrayBuffer)
        reader.onerror = () => reject(reader.error)
        reader.readAsArrayBuffer(this)
      })
    }
  }
  if (typeof Blob.prototype.text !== 'function') {
    Blob.prototype.text = function text(this: Blob): Promise<string> {
      return new Promise((resolve, reject) => {
        const reader = new FileReader()
        reader.onload = () => resolve(reader.result as string)
        reader.onerror = () => reject(reader.error)
        reader.readAsText(this)
      })
    }
  }
})

const emptyText = vi.fn().mockResolvedValue({
  status: 'ready',
  text: '',
  redactions: 0,
  policy: 'secrets',
  meta: {},
  error: null,
})

describe('FilePreviewController raw-text fallback (BUG-036)', () => {
  beforeEach(async () => {
    clearPreviewCache()
    await i18n.changeLanguage('en')
  })

  it('shows the raw file text when extraction failed, with a status note', async () => {
    const loadText = vi.fn().mockResolvedValue({
      status: 'failed',
      text: null,
      redactions: 0,
      policy: 'secrets',
      meta: {},
      error: 'boom',
    })
    render(
      <FilePreviewController
        file={{
          id: 'f1',
          name: 'notes.txt',
          mime: 'text/plain',
          size_bytes: 20,
          extractStatus: 'failed',
        }}
        cacheKey="ws:test:raw-failed"
        loadBytes={() => Promise.resolve(textBytes('сырой текст файла'))}
        loadText={loadText}
        onClose={vi.fn()}
        onDownload={vi.fn()}
      />,
    )

    await waitFor(() => expect(screen.getByText(/Showing the raw file text/)).toBeTruthy())
    expect(screen.getByText(/сырой текст файла/)).toBeTruthy()
    // The anonymized-text API is not needed when we already know extraction failed.
    expect(loadText).not.toHaveBeenCalled()
  })

  it('falls back to raw text when the text endpoint reports "unsupported"', async () => {
    render(
      <FilePreviewController
        file={{
          id: 'f2',
          name: 'data.json',
          mime: 'application/json',
          size_bytes: 12,
          extractStatus: 'unsupported',
        }}
        cacheKey="ws:test:raw-unsupported"
        loadBytes={() => Promise.resolve(textBytes('{"ok": true}'))}
        loadText={vi.fn()}
        onClose={vi.fn()}
        onDownload={vi.fn()}
      />,
    )

    await waitFor(() => expect(screen.getByText(/Showing the raw file text/)).toBeTruthy())
    // JSON is highlighted into token spans, so compare the visible text as a whole.
    const sheet = document.body.querySelector('.synchro-code code')
    expect(sheet?.textContent ?? '').toContain('{"ok": true}')
  })
})

const SHEET_DATA: SheetViewerData = {
  filename: 'data.csv',
  format: 'csv',
  truncated: false,
  sheets: [
    {
      name: 'data',
      rows: 1,
      cols: 2,
      column_widths: {},
      merged_ranges: [],
      comments: [],
      truncated: false,
      cells: [
        {
          address: 'A1',
          row: 1,
          col: 1,
          value: 'server-cell',
          formula: null,
          type: 'string',
          bold: false,
          italic: false,
          align: null,
          number_format: null,
        },
        {
          address: 'B1',
          row: 1,
          col: 2,
          value: 7,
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

describe('FilePreviewController server spreadsheet view (T1)', () => {
  beforeEach(async () => {
    clearPreviewCache()
    await i18n.changeLanguage('en')
  })

  it('renders the server /sheet payload for XLSX/CSV without downloading bytes', async () => {
    const loadBytes = vi.fn(() => Promise.resolve(textBytes('a,b\n1,2\n')))
    const loadSheet = vi.fn().mockResolvedValue(SHEET_DATA)
    render(
      <FilePreviewController
        file={{ id: 's1', name: 'data.csv', size_bytes: 8, extractStatus: 'ready' }}
        cacheKey="ws:test:sheet-server"
        loadBytes={loadBytes}
        loadText={emptyText}
        loadSheet={loadSheet}
        onClose={vi.fn()}
        onDownload={vi.fn()}
      />,
    )
    await waitFor(() => expect(screen.getByTestId('sheet-viewer')).toBeTruthy())
    expect(screen.getByText('server-cell')).toBeTruthy()
    expect(loadSheet).toHaveBeenCalledTimes(1)
    expect(loadBytes).not.toHaveBeenCalled()
  })

  it('falls back to the client preview when the /sheet API fails', async () => {
    const loadSheet = vi.fn().mockRejectedValue(new Error('422'))
    render(
      <FilePreviewController
        file={{ id: 's2', name: 'data.csv', size_bytes: 8, extractStatus: 'ready' }}
        cacheKey="ws:test:sheet-fallback"
        loadBytes={() => Promise.resolve(textBytes('first,second\n1,2\n'))}
        loadText={emptyText}
        loadSheet={loadSheet}
        onClose={vi.fn()}
        onDownload={vi.fn()}
      />,
    )
    await waitFor(() => expect(loadSheet).toHaveBeenCalled())
    await waitFor(() => expect(document.body.textContent).toContain('first'))
    expect(screen.queryByTestId('sheet-viewer')).toBeNull()
  })

  it('keeps ODS on the existing client preview without requesting /sheet', async () => {
    const workbook = XLSX.utils.book_new()
    const sheet = XLSX.utils.aoa_to_sheet([['odscell', 7]])
    XLSX.utils.book_append_sheet(workbook, sheet, 'Лист1')
    const bytes = XLSX.write(workbook, { type: 'array', bookType: 'xlsx' }) as ArrayBuffer
    const loadSheet = vi.fn()
    render(
      <FilePreviewController
        file={{ id: 's4', name: 'data.ods', size_bytes: 8, extractStatus: 'ready' }}
        cacheKey="ws:test:sheet-ods"
        loadBytes={() => Promise.resolve(bytes)}
        loadText={emptyText}
        loadSheet={loadSheet}
        onClose={vi.fn()}
        onDownload={vi.fn()}
      />,
    )
    await waitFor(() => expect(document.body.textContent).toContain('odscell'))
    expect(loadSheet).not.toHaveBeenCalled()
    expect(screen.queryByTestId('sheet-viewer')).toBeNull()
  })

  it('caches the sheet payload between opens', async () => {
    const loadSheet = vi.fn().mockResolvedValue(SHEET_DATA)
    render(
      <FilePreviewController
        file={{ id: 's3', name: 'data.csv', size_bytes: 8, extractStatus: 'ready' }}
        cacheKey="ws:test:sheet-cached"
        loadBytes={() => Promise.resolve(textBytes('x,y\n3,4\n'))}
        loadText={emptyText}
        loadSheet={loadSheet}
        onClose={vi.fn()}
        onDownload={vi.fn()}
      />,
    )
    await waitFor(() => expect(screen.getByTestId('sheet-viewer')).toBeTruthy())
    // Re-opening the same file uses the cached sheet payload (no second call).
    render(
      <FilePreviewController
        file={{ id: 's3', name: 'data.csv', size_bytes: 8, extractStatus: 'ready' }}
        cacheKey="ws:test:sheet-cached"
        loadBytes={() => Promise.resolve(textBytes('x,y\n3,4\n'))}
        loadText={emptyText}
        loadSheet={loadSheet}
        onClose={vi.fn()}
        onDownload={vi.fn()}
      />,
    )
    await waitFor(() => expect(screen.getAllByTestId('sheet-viewer')).toHaveLength(2))
    expect(loadSheet).toHaveBeenCalledTimes(1)
  })
})

describe('FilePreviewController initial citation lines', () => {
  beforeEach(async () => {
    clearPreviewCache()
    await i18n.changeLanguage('en')
  })

  it('forwards initialLines to the viewer dialog', async () => {
    render(
      <FilePreviewController
        file={{ id: 'f-lines', name: 'notes.txt', size_bytes: 10, extractStatus: 'ready' }}
        cacheKey="ws:test:initial-lines"
        initialLines={{ start: 2, end: 5 }}
        loadBytes={() => Promise.resolve(textBytes('line one\nline two\n'))}
        loadText={emptyText}
        onClose={vi.fn()}
        onDownload={vi.fn()}
      />,
    )
    await waitFor(() =>
      expect(document.body.querySelector('[data-initial-lines="2-5"]')).not.toBeNull(),
    )
  })
})