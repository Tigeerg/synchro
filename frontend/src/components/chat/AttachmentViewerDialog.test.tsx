// @vitest-environment jsdom
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import type { ExtractedText, LineRange } from '../../api/types'
import { AttachmentViewerDialog, type ViewerDiagramActions } from './AttachmentViewerDialog'

function renderDialog(overrides: {
  canEditSource?: boolean
  canReplace?: boolean
  note?: string | null
  error?: string | null
}) {
  const diagram = {
    hasModel: true,
    canEditSource: overrides.canEditSource ?? true,
    canReplace: overrides.canReplace ?? true,
    busy: false,
    note: overrides.note ?? null,
    error: overrides.error ?? null,
  }
  const actions: ViewerDiagramActions = {
    openInDrawio: vi.fn(),
    uploadReplace: vi.fn(),
    downloadDrawio: vi.fn(),
    exportPng: vi.fn(),
    exportPdf: vi.fn(),
  }
  render(
    <AttachmentViewerDialog
      open
      file={{ name: 'flow.drawio', size_bytes: 120 }}
      text={null}
      loading={false}
      preview={{ kind: 'html', html: '<svg xmlns="http://www.w3.org/2000/svg"/>' }}
      previewLoading={false}
      error={null}
      onClose={() => {}}
      onDownload={() => {}}
      diagram={diagram}
      diagramActions={actions}
    />,
  )
  return { diagram, actions }
}

function getFileInput(): HTMLInputElement {
  const input = document.body.querySelector('input[type="file"]') as HTMLInputElement | null
  if (!input) {
    throw new Error('file input not found')
  }
  return input
}

function editFile(): File {
  return new File(['<mxfile/>'], 'edit.drawio', { type: 'application/vnd.jgraph.mxfile' })
}

describe('AttachmentViewerDialog diagram toolbar', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('renders the Edit/Export toolbar with a .drawio source', () => {
    renderDialog({})
    // The use-able .drawio source is offered: edit, upload and download.
    expect(() => getFileInput()).not.toThrow()
    expect(document.body.querySelectorAll('button').length).toBeGreaterThanOrEqual(3)
  })

  it('uploads an edited .drawio file through the hidden input when replace is enabled', async () => {
    const { actions } = renderDialog({ canReplace: true })

    await act(async () => {
      fireEvent.change(getFileInput(), { target: { files: [editFile()] } })
    })

    expect(actions.uploadReplace).toHaveBeenCalledTimes(1)
    expect(actions.uploadReplace).toHaveBeenCalledWith(expect.any(File))
  })

  it('does not call uploadReplace when the canonical model is missing', async () => {
    const { actions } = renderDialog({ canReplace: false })

    await act(async () => {
      fireEvent.change(getFileInput(), { target: { files: [editFile()] } })
    })

    expect(actions.uploadReplace).not.toHaveBeenCalled()
  })

  it('does not render the toolbar when no diagram props are passed', () => {
    render(
      <AttachmentViewerDialog
        open
        file={{ name: 'notes.txt', size_bytes: 4 }}
        text={null}
        loading={false}
        preview={{ kind: 'none' }}
        previewLoading={false}
        error={null}
        onClose={() => {}}
        onDownload={() => {}}
      />,
    )
    expect(document.body.querySelector('input[type="file"]')).toBeNull()
  })

  it('shows the round-trip success note', () => {
    renderDialog({ note: 'Edit saved', error: null })
    expect(document.body.textContent).toContain('Edit saved')
  })

  it('shows the diagram error label', () => {
    renderDialog({ note: null, error: 'Export failed' })
    expect(document.body.textContent).toContain('Export failed')
  })
})

describe('AttachmentViewerDialog code sheet (BUG-045)', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('renders a code file with the dark sheet and highlighted tokens', () => {
    render(
      <AttachmentViewerDialog
        open
        file={{ name: 'app.py', size_bytes: 40 }}
        text={null}
        loading={false}
        preview={{ kind: 'code', text: 'def hello():\n    return 1\n', language: 'python' }}
        previewLoading={false}
        error={null}
        onClose={() => {}}
        onDownload={() => {}}
      />,
    )

    const sheet = document.body.querySelector('.synchro-code')
    expect(sheet).not.toBeNull()
    expect(sheet?.querySelector('.hljs-keyword')?.textContent).toBe('def')
    expect(sheet?.textContent).toContain('return 1')
  })
})

describe('AttachmentViewerDialog image sheet', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('puts a white sheet behind a transparent SVG', () => {
    render(
      <AttachmentViewerDialog
        open
        file={{ name: 'scheme.svg', mime: 'image/svg+xml', size_bytes: 120 }}
        text={null}
        loading={false}
        preview={{ kind: 'image', url: 'blob:test-svg' }}
        previewLoading={false}
        error={null}
        onClose={() => {}}
        onDownload={() => {}}
      />,
    )
    const image = screen.getByAltText('scheme.svg')
    expect(image.parentElement?.className ?? '').toContain('bg-white')
  })

  it('keeps a plain <img> for raster images (no extra sheet)', () => {
    render(
      <AttachmentViewerDialog
        open
        file={{ name: 'photo.png', mime: 'image/png', size_bytes: 120 }}
        text={null}
        loading={false}
        preview={{ kind: 'image', url: 'blob:test-png' }}
        previewLoading={false}
        error={null}
        onClose={() => {}}
        onDownload={() => {}}
      />,
    )
    const image = screen.getByAltText('photo.png')
    expect(image.parentElement?.className ?? '').not.toContain('bg-white')
  })
})

describe('AttachmentViewerDialog sheet viewer (T1)', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('renders the spreadsheet viewer for preview kind "sheet" and keeps download', () => {
    const onDownload = vi.fn()
    render(
      <AttachmentViewerDialog
        open
        file={{ name: 'report.xlsx', size_bytes: 120 }}
        text={null}
        loading={false}
        preview={{
          kind: 'sheet',
          data: {
            filename: 'report.xlsx',
            format: 'xlsx',
            truncated: false,
            sheets: [
              {
                name: 'Данные',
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
                    value: 'Итог',
                    formula: null,
                    type: 'string',
                    bold: true,
                    italic: false,
                    align: null,
                    number_format: null,
                  },
                ],
              },
            ],
          },
        }}
        previewLoading={false}
        error={null}
        onClose={() => {}}
        onDownload={onDownload}
      />,
    )
    expect(screen.getByTestId('sheet-viewer')).toBeTruthy()
    expect(screen.getByText('Итог')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Download original' }))
    expect(onDownload).toHaveBeenCalledTimes(1)
  })
})

function extractedText(value: string): ExtractedText {
  return {
    status: 'ready',
    text: value,
    redactions: 0,
    policy: 'secrets',
    meta: {},
    error: null,
  }
}

const citedLines = (start: number, end: number): LineRange => ({ start, end })

function numberedLines(count: number): string {
  return Array.from({ length: count }, (_, index) => `line ${index + 1}`).join('\n')
}

function installScrollMock(): ReturnType<typeof vi.fn> {
  const spy = vi.fn()
  Object.defineProperty(Element.prototype, 'scrollIntoView', {
    configurable: true,
    writable: true,
    value: spy,
  })
  return spy
}

function htmlDialog(options: {
  text?: ExtractedText | null
  preview?: { kind: 'markdown'; text: string } | { kind: 'none' } | { kind: 'image'; url: string }
  initialLines?: LineRange
  file?: { name: string; mime?: string; size_bytes: number }
  hasMore?: boolean
  loadingMore?: boolean
  onRequestText?: () => void
  onLoadMore?: () => void
}) {
  const { text = null, preview = { kind: 'markdown', text: '# Заголовок' }, ...rest } = options
  return (
    <AttachmentViewerDialog
      open
      file={rest.file ?? { name: 'report.md', mime: 'text/markdown', size_bytes: 100 }}
      initialLines={rest.initialLines}
      text={text}
      loading={false}
      preview={preview}
      previewLoading={false}
      error={null}
      hasMore={rest.hasMore}
      loadingMore={rest.loadingMore}
      onRequestText={rest.onRequestText}
      onLoadMore={rest.onLoadMore}
      onClose={() => {}}
      onDownload={() => {}}
    />
  )
}

describe('AttachmentViewerDialog cited lines (5.5c)', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('opens on the Text tab, highlights the range and scrolls to the first cited line', async () => {
    const scrollSpy = installScrollMock()
    render(
      htmlDialog({
        text: extractedText(numberedLines(20)),
        initialLines: citedLines(12, 18),
      }),
    )
    await waitFor(() => {
      expect(document.body.querySelector('[data-line="12"]')).not.toBeNull()
    })
    const line12 = document.body.querySelector('[data-line="12"]') as HTMLElement
    const line18 = document.body.querySelector('[data-line="18"]') as HTMLElement
    const line11 = document.body.querySelector('[data-line="11"]') as HTMLElement
    const line19 = document.body.querySelector('[data-line="19"]') as HTMLElement
    expect(line12.getAttribute('data-cited')).toBe('true')
    expect(line12.getAttribute('aria-current')).toBe('true')
    expect(line12.className).toContain('bg-amber-100')
    expect(line18.getAttribute('data-cited')).toBe('true')
    expect(line11.getAttribute('data-cited')).toBeNull()
    expect(line19.getAttribute('data-cited')).toBeNull()
    expect(screen.getByText('Cited lines: 12–18')).toBeTruthy()
    await waitFor(() => expect(scrollSpy).toHaveBeenCalledWith({ block: 'center' }))
  })

  it('requests text when a citation needs the lazy text tab', async () => {
    const onRequestText = vi.fn()
    render(
      htmlDialog({
        text: null,
        initialLines: citedLines(2, 3),
        onRequestText,
      }),
    )
    await waitFor(() => expect(onRequestText).toHaveBeenCalledTimes(1))
  })

  it('keeps the document tab and plain pre without a citation', async () => {
    installScrollMock()
    render(htmlDialog({ text: extractedText(numberedLines(5)) }))
    expect(screen.getByText('Заголовок')).toBeTruthy()
    expect(document.body.querySelector('[data-line]')).toBeNull()
    expect(document.body.querySelector('[data-cited-lines]')).toBeNull()
  })

  it('highlights the main text for preview.kind === "none"', async () => {
    const scrollSpy = installScrollMock()
    render(
      htmlDialog({
        preview: { kind: 'none' },
        text: extractedText(numberedLines(6)),
        initialLines: citedLines(2, 3),
      }),
    )
    await waitFor(() => {
      expect(document.body.querySelector('[data-line="2"]')).not.toBeNull()
    })
    expect(
      (document.body.querySelector('[data-line="2"]') as HTMLElement).getAttribute('data-cited'),
    ).toBe('true')
    expect(
      (document.body.querySelector('[data-line="3"]') as HTMLElement).getAttribute('data-cited'),
    ).toBe('true')
    expect(
      (document.body.querySelector('[data-line="1"]') as HTMLElement).getAttribute('data-cited'),
    ).toBeNull()
    expect(scrollSpy).toHaveBeenCalledWith({ block: 'center' })
  })

  it('ignores initialLines for images', async () => {
    const onRequestText = vi.fn()
    render(
      htmlDialog({
        file: { name: 'photo.png', mime: 'image/png', size_bytes: 100 },
        preview: { kind: 'image', url: 'blob:test' },
        text: extractedText(numberedLines(3)),
        initialLines: citedLines(1, 2),
        onRequestText,
      }),
    )
    expect(screen.getByAltText('photo.png')).toBeTruthy()
    expect(document.body.querySelector('[data-line]')).toBeNull()
    expect(onRequestText).not.toHaveBeenCalled()
  })

  it('resets the tab and highlight when switching to a file without a citation', async () => {
    const scrollSpy = installScrollMock()
    const { rerender } = render(
      htmlDialog({
        file: { name: 'first.md', mime: 'text/markdown', size_bytes: 100 },
        text: extractedText(numberedLines(5)),
        initialLines: citedLines(1, 2),
      }),
    )
    await waitFor(() => {
      expect(document.body.querySelector('[data-line="1"]')).not.toBeNull()
    })
    rerender(
      htmlDialog({
        file: { name: 'second.md', mime: 'text/markdown', size_bytes: 100 },
        text: extractedText(numberedLines(5)),
      }),
    )
    await waitFor(() => {
      expect(document.body.querySelector('[data-line]')).toBeNull()
    })
    expect(document.body.querySelector('[data-cited-lines]')).toBeNull()
    expect(screen.getByText('Заголовок')).toBeTruthy()
    expect(scrollSpy).toHaveBeenCalledTimes(1)
  })

  it('loads following text pages until the cited range appears', async () => {
    const scrollSpy = installScrollMock()
    const firstPage = extractedText(numberedLines(2))
    const loaded = [...Array.from({ length: 2 }, (_, i) => `line ${i + 1}`), ...Array.from({ length: 4 }, (_, i) => `line ${i + 3}`)].join('\n')
    const onLoadMore = vi.fn()
    const { rerender } = render(
      htmlDialog({
        text: firstPage,
        initialLines: citedLines(4, 5),
        hasMore: true,
        onLoadMore,
      }),
    )
    await waitFor(() => expect(onLoadMore).toHaveBeenCalledTimes(1))
    rerender(
      htmlDialog({
        text: extractedText(loaded),
        initialLines: citedLines(4, 5),
        hasMore: false,
        onLoadMore,
      }),
    )
    await waitFor(() => {
      expect(
        (document.body.querySelector('[data-line="4"]') as HTMLElement)?.getAttribute('data-cited'),
      ).toBe('true')
    })
    expect(
      (document.body.querySelector('[data-line="5"]') as HTMLElement).getAttribute('data-cited'),
    ).toBe('true')
    expect(scrollSpy).toHaveBeenCalledWith({ block: 'center' })
  })

  it('caps automatic page loads of a missing cited range', async () => {
    const onLoadMore = vi.fn()
    const firstPage = extractedText(numberedLines(2))
    const { rerender } = render(
      htmlDialog({
        text: firstPage,
        initialLines: citedLines(10, 12),
        hasMore: true,
        loadingMore: false,
        onLoadMore,
      }),
    )
    await waitFor(() => expect(onLoadMore).toHaveBeenCalledTimes(1))
    for (let attempt = 2; attempt <= 7; attempt += 1) {
      rerender(
        htmlDialog({
          text: firstPage,
          initialLines: citedLines(10, 12),
          hasMore: true,
          loadingMore: true,
          onLoadMore,
        }),
      )
      rerender(
        htmlDialog({
          text: firstPage,
          initialLines: citedLines(10, 12),
          hasMore: true,
          loadingMore: false,
          onLoadMore,
        }),
      )
    }
    expect(onLoadMore.mock.calls.length).toBeLessThanOrEqual(5)
  })
})

describe('AttachmentViewerDialog markdown (BUG-036)', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('renders a markdown preview as formatted content', () => {
    render(
      <AttachmentViewerDialog
        open
        file={{ name: 'README.md', mime: 'text/markdown', size_bytes: 32 }}
        text={null}
        loading={false}
        preview={{ kind: 'markdown', text: '# Заголовок\n\n- пункт списка\n' }}
        previewLoading={false}
        error={null}
        onClose={() => {}}
        onDownload={() => {}}
      />,
    )

    expect(screen.getByRole('heading', { level: 1, name: 'Заголовок' })).toBeTruthy()
    expect(screen.getByText('пункт списка')).toBeTruthy()
    // The raw markdown source is not shown verbatim.
    expect(document.body.textContent).not.toContain('# Заголовок')
  })
})