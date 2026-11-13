// @vitest-environment jsdom
import { beforeAll, describe, expect, it, vi } from 'vitest'
import * as XLSX from 'xlsx'
import { buildDocumentPreview, drawioToSvg, revokePreview } from './documentPreview'

beforeAll(() => {
  if (typeof URL.createObjectURL !== 'function') {
    URL.createObjectURL = vi.fn(() => 'blob:test')
  }
  if (typeof URL.revokeObjectURL !== 'function') {
    URL.revokeObjectURL = vi.fn()
  }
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
})

describe('documentPreview', () => {
  it('renders an xlsx sheet as an HTML table', async () => {
    const workbook = XLSX.utils.book_new()
    const sheet = XLSX.utils.aoa_to_sheet([
      ['Товар', 'Сумма'],
      ['Хлеб', 100],
    ])
    XLSX.utils.book_append_sheet(workbook, sheet, 'Лист1')
    const bytes = XLSX.write(workbook, { type: 'array', bookType: 'xlsx' }) as ArrayBuffer

    const preview = await buildDocumentPreview(new Blob([bytes]), 'report.xlsx')

    expect(preview.kind).toBe('html')
    if (preview.kind === 'html') {
      expect(preview.html).toContain('<table>')
      expect(preview.html).toContain('Товар')
      expect(preview.html).toContain('Хлеб')
      expect(preview.html).toContain('Лист1')
    }
  })

  it('renders a draw.io diagram as inline SVG', () => {
    const xml = `<mxfile><diagram id="d" name="D"><mxGraphModel><root>
      <mxCell id="0"/><mxCell id="1" parent="0"/>
      <mxCell id="n0" value="Начало" style="rounded=1;fillColor=#e0f2fe;strokeColor=#0e7490;" vertex="1" parent="1"><mxGeometry x="40" y="40" width="140" height="60" as="geometry"/></mxCell>
      <mxCell id="n1" value="Конец" style="rounded=1;" vertex="1" parent="1"><mxGeometry x="260" y="40" width="140" height="60" as="geometry"/></mxCell>
      <mxCell id="e0" value="да" style="edgeStyle=orthogonalEdgeStyle;" edge="1" parent="1" source="n0" target="n1"><mxGeometry relative="1" as="geometry"/></mxCell>
    </root></mxGraphModel></diagram></mxfile>`

    const svg = drawioToSvg(xml)

    expect(svg).not.toBeNull()
    expect(svg).toContain('<svg')
    expect(svg).toContain('Начало')
    expect(svg).toContain('Конец')
    expect(svg).toContain('<line')
  })

  it('returns raw data for docx (rendered by docx-preview)', async () => {
    const preview = await buildDocumentPreview(new Blob(['x']), 'doc.docx')
    expect(preview.kind).toBe('docx')
  })

  it('returns a pdf object URL and revokes it', async () => {
    const preview = await buildDocumentPreview(
      new Blob(['%PDF-1.4'], { type: 'application/pdf' }),
      'doc.pdf',
    )
    expect(preview.kind).toBe('pdf')
    if (preview.kind === 'pdf') {
      expect(preview.url.startsWith('blob:')).toBe(true)
    }
    revokePreview(preview)
  })

  it('reports none for unsupported files', async () => {
    const preview = await buildDocumentPreview(new Blob(['x']), 'file.bin')
    expect(preview.kind).toBe('none')
  })
})
