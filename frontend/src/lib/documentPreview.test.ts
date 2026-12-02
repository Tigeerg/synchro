// @vitest-environment jsdom
import { deflateRawSync } from 'node:zlib'
import { beforeAll, describe, expect, it, vi } from 'vitest'
import { inflateRaw } from 'pako'
import * as XLSX from 'xlsx'
import {
  buildDocumentPreview,
  canvasToPngBlob,
  compressDrawioCloud,
  drawioFileToSvg,
  drawioToSvg,
  isTextLikeFile,
  normalizeSvgSize,
  revokePreview,
} from './documentPreview'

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
    // Edges render as orthogonal polylines, not a bare center-to-center line.
    expect(svg).not.toContain('<line')
    expect(svg).toContain('<path d="M')
    expect(svg).toContain('marker-end="url(#synchro-arrow)')
  })

  it('renders an orthogonal edge path with a midpoint label halo', () => {
    const xml = `<mxfile><diagram id="d" name="D"><mxGraphModel><root>
      <mxCell id="0"/><mxCell id="1" parent="0"/>
      <mxCell id="n0" value="A" vertex="1" parent="1"><mxGeometry x="20" y="50" width="100" height="40" as="geometry"/></mxCell>
      <mxCell id="n1" value="B" vertex="1" parent="1"><mxGeometry x="300" y="50" width="100" height="40" as="geometry"/></mxCell>
      <mxCell id="e0" value="да" edge="1" parent="1" source="n0" target="n1"><mxGeometry relative="1" as="geometry"/></mxCell>
    </root></mxGraphModel></diagram></mxfile>`
    const svg = drawioToSvg(xml)!
    // Side-by-side nodes route horizontally: exit the right side of A, enter the
    // left side of B, so the vertical segment sits at the middle gap (x=220).
    expect(svg).toContain('M120,70 L210,70 L210,70 L300,70')
    expect(svg).toContain('>да<')
    expect(svg).toContain('paint-order="stroke"')
    // The label sits on the straight middle segment with a white halo for clarity.
    expect(svg).toContain('x="210" y="70" text-anchor="middle"')
  })

  it('renders an orthogonal edge going downward between stacked nodes', () => {
    const xml = `<mxfile><diagram id="d" name="D"><mxGraphModel><root>
      <mxCell id="0"/><mxCell id="1" parent="0"/>
      <mxCell id="n0" value="A" vertex="1" parent="1"><mxGeometry x="40" y="20" width="100" height="40" as="geometry"/></mxCell>
      <mxCell id="n1" value="B" vertex="1" parent="1"><mxGeometry x="40" y="200" width="100" height="40" as="geometry"/></mxCell>
      <mxCell id="e0" value="дальше" edge="1" parent="1" source="n0" target="n1"><mxGeometry relative="1" as="geometry"/></mxCell>
    </root></mxGraphModel></diagram></mxfile>`
    const svg = drawioToSvg(xml)!
    // Stacked nodes route vertically: exit the bottom of A (y=60), enter the top
    // of B (y=200), with a horizontal segment across the middle gap (y=130).
    expect(svg).toContain('M90,60 L90,130 L90,130 L90,200')
    expect(svg).toContain('paint-order="stroke"')
  })

  it('applies node fill from style and rounds a terminator pill', () => {
    const xml = `<mxfile><diagram id="d" name="D"><mxGraphModel><root>
      <mxCell id="0"/><mxCell id="1" parent="0"/>
      <mxCell id="n0" value="Начало" style="rounded=1;fillColor=#d1e9ff;" vertex="1" parent="1"><mxGeometry x="20" y="20" width="140" height="60" as="geometry"/></mxCell>
      <mxCell id="n1" value="Шаг" style="rounded=1;fillColor=#cbf1d8;" vertex="1" parent="1"><mxGeometry x="240" y="20" width="140" height="60" as="geometry"/></mxCell>
    </root></mxGraphModel></diagram></mxfile>`
    const svg = drawioToSvg(xml)!
    // Terminator uses a full pill: rx = min(140,60)/2 = 30.
    expect(svg).toContain('fill="#d1e9ff"')
    expect(svg).toContain('rx="30"')
    // Ordinary rounded step keeps the 12px radius.
    expect(svg).toContain('fill="#cbf1d8"')
    expect(svg).toContain('rx="12"')
  })

  it('adds a single drop-shadow filter to node rects', () => {
    const xml = `<mxfile><diagram id="d" name="D"><mxGraphModel><root>
      <mxCell id="0"/><mxCell id="1" parent="0"/>
      <mxCell id="n0" value="A" vertex="1" parent="1"><mxGeometry x="20" y="20" width="120" height="50" as="geometry"/></mxCell>
    </root></mxGraphModel></diagram></mxfile>`
    const svg = drawioToSvg(xml)!
    expect(svg).toContain('<feDropShadow')
    expect(svg).toContain('filter="url(#synchro-shadow)"')
  })

  it('returns raw data for docx (rendered by docx-preview)', async () => {
    const preview = await buildDocumentPreview(new Blob(['x']), 'doc.docx')
    expect(preview.kind).toBe('docx')
  })

  it('renders a csv file as an HTML table', async () => {
    const preview = await buildDocumentPreview(new Blob(['Товар,Сумма\nХлеб,100\n']), 'table.csv')
    expect(preview.kind).toBe('html')
    if (preview.kind === 'html') {
      expect(preview.html).toContain('<table>')
      expect(preview.html).toContain('Хлеб')
    }
  })

  it('renders a .drawio file to svg through buildDocumentPreview', async () => {
    const xml = `<mxfile><diagram id="d" name="D"><mxGraphModel><root>
      <mxCell id="0"/><mxCell id="1" parent="0"/>
      <mxCell id="n0" value="Старт" style="rounded=1;" vertex="1" parent="1"><mxGeometry x="20" y="20" width="120" height="50" as="geometry"/></mxCell>
    </root></mxGraphModel></diagram></mxfile>`
    const preview = await buildDocumentPreview(new Blob([xml]), 'flow.drawio')
    expect(preview.kind).toBe('html')
    if (preview.kind === 'html') {
      expect(preview.html).toContain('<svg')
      expect(preview.html).toContain('Старт')
    }
  })

  it('decodes a compressed draw.io diagram and renders nodes and edges', async () => {
    const inner = `<mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>
      <mxCell id="n0" value="Сжатая" style="rounded=1;fillColor=#d1e9ff;" vertex="1" parent="1"><mxGeometry x="20" y="20" width="120" height="50" as="geometry"/></mxCell>
      <mxCell id="n1" value="Шаг" style="rounded=1;" vertex="1" parent="1"><mxGeometry x="260" y="20" width="120" height="50" as="geometry"/></mxCell>
      <mxCell id="e0" value="далее" edge="1" parent="1" source="n0" target="n1"><mxGeometry relative="1" as="geometry"/></mxCell>
      </root></mxGraphModel>`
    const encoded = encodeURIComponent(inner)
    const compressed = deflateRawSync(Buffer.from(encoded, 'utf-8')).toString('base64')
    const xml = `<mxfile><diagram id="d">${compressed}</diagram></mxfile>`
    const svg = await drawioFileToSvg(xml)
    expect(svg).not.toBeNull()
    expect(svg).toContain('<svg')
    expect(svg).toContain('Сжатая')
    expect(svg).toContain('Шаг')
    expect(svg).toContain('<path d="M')
  })

  it('still renders a plain (uncompressed) diagram', () => {
    const xml = `<mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>
      <mxCell id="n0" value="Плоско" vertex="1" parent="1"><mxGeometry x="20" y="20" width="120" height="50" as="geometry"/></mxCell>
      </root></mxGraphModel>`
    const svg = drawioToSvg(xml)
    expect(svg).not.toBeNull()
    expect(svg).toContain('Плоско')
    expect(svg).toContain('<feDropShadow')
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

  it('compressDrawioCloud builds a #create URL whose payload decodes back to the XML', () => {
    const xml = `<mxfile><diagram id="d" name="Схема"><mxGraphModel><root>
      <mxCell id="0"/><mxCell id="1" parent="0"/>
      <mxCell id="n0" value="Старт" vertex="1" parent="1"><mxGeometry x="20" y="20" width="120" height="50" as="geometry"/></mxCell>
    </root></mxGraphModel></diagram></mxfile>`

    const url = compressDrawioCloud(xml, { layout: 'verticalFlow' })

    expect(url.startsWith('https://app.diagrams.net/?pv=0&grid=0#create=')).toBe(true)

    const fragment = url.split('#create=')[1]
    const payload = JSON.parse(decodeURIComponent(fragment)) as {
      type: string
      compressed: boolean
      data: string
      layout?: string
    }
    expect(payload.type).toBe('xml')
    expect(payload.compressed).toBe(true)
    expect(payload.layout).toBe('verticalFlow')

    // Exactly the reverse pipeline we used to build it: base64 → deflateRaw →
    // decodeURIComponent must reproduce the source XML byte-for-byte.
    const binary = atob(payload.data)
    const bytes = new Uint8Array(binary.length)
    for (let index = 0; index < binary.length; index += 1) {
      bytes[index] = binary.charCodeAt(index)
    }
    const unwrapped = new TextDecoder().decode(inflateRaw(bytes))
    expect(decodeURIComponent(unwrapped)).toBe(xml)
  })

  it('canvasToPngBlob emits a Blob with image/png mime (mock canvas)', async () => {
    const canvas = document.createElement('canvas')
    canvas.width = 10
    canvas.height = 10
    canvas.toBlob = ((callback: BlobCallback) => {
      callback(new Blob(['png-bytes'], { type: 'image/png' }))
    }) as HTMLCanvasElement['toBlob']

    const blob = await canvasToPngBlob(canvas)

    expect(blob).toBeInstanceOf(Blob)
    expect(blob.type).toBe('image/png')
  })
})

describe('drawio shapes and export normalization', () => {
  it('renders rhombus as a polygon and arcSize>=40 as a pill', () => {
    const xml =
      '<mxfile><diagram name="d"><mxGraphModel><root>' +
      '<mxCell id="0"/><mxCell id="1" parent="0"/>' +
      '<mxCell id="a" value="start" style="rounded=1;arcSize=50;fillColor=#d1e9ff;strokeColor=#9fc6e8;" vertex="1" parent="1"><mxGeometry x="0" y="0" width="200" height="60" as="geometry"/></mxCell>' +
      '<mxCell id="b" value="cond?" style="rhombus;fillColor=#fbeea3;strokeColor=#e3d27a;" vertex="1" parent="1"><mxGeometry x="0" y="100" width="200" height="80" as="geometry"/></mxCell>' +
      '<mxCell id="c" value="old" style="rounded=1;arcSize=50;fillColor=#eef2f7;strokeColor=#cbd5e1;" vertex="1" parent="1"><mxGeometry x="0" y="220" width="200" height="60" as="geometry"/></mxCell>' +
      '</root></mxGraphModel></diagram></mxfile>'
    const svg = drawioToSvg(xml)
    expect(svg).toBeTruthy()
    // decision -> polygon (diamond)
    expect(svg!).toContain('<polygon points=')
    // all three nodes are pills (start by fill, old by arcSize) -> rx = h/2 (30)
    expect((svg!.match(/rx="30"/g) ?? []).length).toBe(2)
    // explicit intrinsic size (not width="100%")
    expect(svg!).toMatch(/width="\d+"/)
    expect(svg!).not.toContain('width="100%"')
  })

  it('normalizeSvgSize injects width/height from viewBox', () => {
    const raw = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300"><rect/></svg>'
    const out = normalizeSvgSize(raw)
    expect(out).toContain('width="400"')
    expect(out).toContain('height="300"')
    // idempotent: an SVG that already has sizes is unchanged
    const sized = '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="20" viewBox="0 0 10 20"></svg>'
    expect(normalizeSvgSize(sized)).toBe(sized)
  })
})

describe('documentPreview markdown (BUG-036)', () => {
  it('renders .md as markdown text, not as raw bytes', async () => {
    const preview = await buildDocumentPreview(
      new Blob(['# Заголовок\n\n- пункт\n'], { type: 'text/markdown' }),
      'README.md',
    )
    expect(preview.kind).toBe('markdown')
    if (preview.kind === 'markdown') {
      expect(preview.text).toContain('# Заголовок')
    }
  })

  it('treats .markdown as markdown too', async () => {
    const preview = await buildDocumentPreview(new Blob(['text']), 'notes.markdown')
    expect(preview.kind).toBe('markdown')
  })
})

describe('documentPreview source code (BUG-045)', () => {
  it('renders a .py file as highlighted code, not as plain text', async () => {
    const preview = await buildDocumentPreview(
      new Blob(['def hello(name):\n    return f"hi {name}"\n']),
      'app.py',
    )
    expect(preview.kind).toBe('code')
    if (preview.kind === 'code') {
      expect(preview.language).toBe('python')
      expect(preview.text).toContain('def hello(name):')
    }
  })

  it('maps common repository extensions to highlight.js languages', async () => {
    const cases: Array<[string, string]> = [
      ['view.tsx', 'typescript'],
      ['main.rs', 'rust'],
      ['Dockerfile', 'dockerfile'],
      ['styles.scss', 'scss'],
      ['schema.sql', 'sql'],
    ]
    for (const [name, language] of cases) {
      const preview = await buildDocumentPreview(new Blob(['x']), name)
      expect(preview.kind, name).toBe('code')
      if (preview.kind === 'code') {
        expect(preview.language, name).toBe(language)
      }
    }
  })

  it('treats extension-less dotfiles as code', async () => {
    const preview = await buildDocumentPreview(new Blob(['node_modules/\n']), '.gitignore')
    expect(preview.kind).toBe('code')
    if (preview.kind === 'code') {
      expect(preview.language).toBeNull()
      expect(preview.text).toContain('node_modules/')
    }
  })
})

describe('isTextLikeFile (BUG-036)', () => {
  it('accepts plain text formats and text/* mime types', () => {
    expect(isTextLikeFile('notes.txt')).toBe(true)
    expect(isTextLikeFile('data.json', 'application/json')).toBe(true)
    expect(isTextLikeFile('config.yaml')).toBe(true)
    expect(isTextLikeFile('script.py')).toBe(true)
    expect(isTextLikeFile('unknown', 'text/plain')).toBe(true)
  })

  it('rejects images and binary containers', () => {
    expect(isTextLikeFile('photo.png', 'image/png')).toBe(false)
    expect(isTextLikeFile('archive.zip', 'application/zip')).toBe(false)
    expect(isTextLikeFile('report.pdf', 'application/pdf')).toBe(false)
  })
})
