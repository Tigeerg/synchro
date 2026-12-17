// @vitest-environment jsdom
import { act, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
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