import DOMPurify from 'dompurify'
import { inflateRaw } from 'pako'
import * as XLSX from 'xlsx'

/** What the in-window document tab can render for a file. */
export type DocumentPreview =
  | { kind: 'pdf'; url: string }
  | { kind: 'image'; url: string }
  | { kind: 'html'; html: string }
  | { kind: 'docx'; data: ArrayBuffer }
  | { kind: 'none' }

const IMAGE_EXT = new Set(['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg', 'bmp'])
const SHEET_EXT = new Set(['xlsx', 'xls', 'ods', 'csv'])
const DRAWIO_EXT = new Set(['drawio', 'dio'])

const IMAGE_MIME: Record<string, string> = {
  png: 'image/png',
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  gif: 'image/gif',
  webp: 'image/webp',
  svg: 'image/svg+xml',
  bmp: 'image/bmp',
}

function extension(name: string): string {
  const dot = name.lastIndexOf('.')
  return dot >= 0 ? name.slice(dot + 1).toLowerCase() : ''
}

function esc(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

/** Strip HTML tags / decode entities from a draw.io cell label. */
function plainLabel(value: string): string {
  if (!value) return ''
  const withoutTags = value.replace(/<br\s*\/?>/gi, ' ').replace(/<[^>]*>/g, '')
  const el = document.createElement('textarea')
  el.innerHTML = withoutTags
  return el.value.trim()
}

function parseStyle(style: string): Record<string, string> {
  const out: Record<string, string> = {}
  for (const part of style.split(';')) {
    const eq = part.indexOf('=')
    if (eq > 0) out[part.slice(0, eq).trim()] = part.slice(eq + 1).trim()
  }
  return out
}

function wrapLabel(label: string, maxChars: number): string[] {
  const words = label.split(/\s+/).filter(Boolean)
  if (!words.length) return ['']
  const lines: string[] = []
  let current = ''
  for (const word of words) {
    if (!current) {
      current = word
    } else if ((current + ' ' + word).length <= maxChars) {
      current += ' ' + word
    } else {
      lines.push(current)
      current = word
    }
  }
  if (current) lines.push(current)
  return lines
}

interface DrawioNode {
  x: number
  y: number
  w: number
  h: number
  label: string
  fill: string
  stroke: string
  fontColor: string
  fontSize: number
  rounded: boolean
}

/**
 * Render a draw.io / mxGraph XML document to an inline SVG. Handles the subset
 * our `create_drawio` skill produces plus generic vertices/edges: rectangles,
 * labels and arrows. Returns null when there is nothing to draw.
 */
export function drawioToSvg(xml: string): string | null {
  const doc = new DOMParser().parseFromString(xml, 'application/xml')
  if (doc.getElementsByTagName('parsererror').length) return null

  const nodes = new Map<string, DrawioNode>()
  const edges: Array<{ from: string; to: string; label: string }> = []

  for (const cell of Array.from(doc.getElementsByTagName('mxCell'))) {
    const id = cell.getAttribute('id') ?? ''
    const value = plainLabel(cell.getAttribute('value') ?? '')
    if (cell.getAttribute('vertex') === '1') {
      const geo = cell.getElementsByTagName('mxGeometry')[0]
      if (!geo) continue
      const style = parseStyle(cell.getAttribute('style') ?? '')
      nodes.set(id, {
        x: Number(geo.getAttribute('x') ?? 0) || 0,
        y: Number(geo.getAttribute('y') ?? 0) || 0,
        w: Number(geo.getAttribute('width') ?? 120) || 120,
        h: Number(geo.getAttribute('height') ?? 60) || 60,
        label: value,
        fill: style.fillColor ?? '#e0f2fe',
        stroke: style.strokeColor ?? '#0e7490',
        fontColor: style.fontColor ?? '#0f172a',
        fontSize: Number(style.fontSize ?? 12) || 12,
        rounded: style.rounded === '1',
      })
    } else if (cell.getAttribute('edge') === '1') {
      const source = cell.getAttribute('source')
      const target = cell.getAttribute('target')
      if (source && target) edges.push({ from: source, to: target, label: value })
    }
  }

  if (!nodes.size) return null

  let minX = Infinity
  let minY = Infinity
  let maxX = -Infinity
  let maxY = -Infinity
  for (const n of nodes.values()) {
    minX = Math.min(minX, n.x)
    minY = Math.min(minY, n.y)
    maxX = Math.max(maxX, n.x + n.w)
    maxY = Math.max(maxY, n.y + n.h)
  }
  const pad = 24
  const width = maxX - minX + pad * 2
  const height = maxY - minY + pad * 2
  const parts: string[] = []
  parts.push(
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${minX - pad} ${minY - pad} ${width} ${height}" ` +
      `width="${width}" height="${height}" font-family="ui-sans-serif, system-ui, sans-serif">`,
  )
  parts.push(
    '<defs><marker id="synchro-arrow" markerWidth="10" markerHeight="10" refX="8" refY="3" ' +
      'orient="auto" markerUnits="strokeWidth"><path d="M0,0 L8,3 L0,6 Z" fill="#64748b"/></marker></defs>',
  )

  for (const edge of edges) {
    const a = nodes.get(edge.from)
    const b = nodes.get(edge.to)
    if (!a || !b) continue
    const ax = a.x + a.w / 2
    const ay = a.y + a.h / 2
    const bx = b.x + b.w / 2
    const by = b.y + b.h / 2
    parts.push(
      `<line x1="${ax}" y1="${ay}" x2="${bx}" y2="${by}" stroke="#64748b" ` +
        'stroke-width="1.5" marker-end="url(#synchro-arrow)"/>',
    )
    if (edge.label) {
      parts.push(
        `<text x="${(ax + bx) / 2}" y="${(ay + by) / 2 - 4}" text-anchor="middle" ` +
          `font-size="11" fill="#475569">${esc(edge.label)}</text>`,
      )
    }
  }

  for (const n of nodes.values()) {
    parts.push(
      `<rect x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" rx="${n.rounded ? 12 : 6}" ` +
        `fill="${esc(n.fill)}" stroke="${esc(n.stroke)}" stroke-width="1.5"/>`,
    )
    const maxChars = Math.max(6, Math.floor((n.w - 16) / (n.fontSize * 0.55)))
    const lines = wrapLabel(n.label, maxChars)
    const lineHeight = n.fontSize * 1.25
    const startY = n.y + n.h / 2 - ((lines.length - 1) * lineHeight) / 2
    lines.forEach((line, index) => {
      parts.push(
        `<text x="${n.x + n.w / 2}" y="${startY + index * lineHeight}" text-anchor="middle" ` +
          `dominant-baseline="middle" font-size="${n.fontSize}" fill="${esc(n.fontColor)}">${esc(line)}</text>`,
      )
    })
  }

  parts.push('</svg>')
  return parts.join('')
}

/**
 * draw.io stores each page's graph either as plain XML or as
 * `base64(deflateRaw(encodeURIComponent(xml)))` inside `<diagram>` (the common
 * compressed form). Decode both to raw mxGraphModel XML.
 */
function decodeDiagramText(text: string): string {
  const trimmed = text.trim()
  if (trimmed.startsWith('<')) {
    return trimmed
  }
  const binary = atob(trimmed.replace(/\s+/g, ''))
  const bytes = new Uint8Array(binary.length)
  for (let index = 0; index < binary.length; index += 1) {
    bytes[index] = binary.charCodeAt(index)
  }
  const decoded = new TextDecoder('utf-8').decode(inflateRaw(bytes))
  try {
    return decodeURIComponent(decoded)
  } catch {
    return decoded
  }
}

/**
 * Render a full `.drawio`/`.dio` file to inline SVG. Handles the `<mxfile>`
 * wrapper with one or more `<diagram>` pages, both uncompressed and the
 * compressed base64+deflate form that the draw.io app saves by default.
 * Returns stacked SVG pages, or null when nothing can be drawn.
 */
export async function drawioFileToSvg(xml: string): Promise<string | null> {
  const doc = new DOMParser().parseFromString(xml, 'application/xml')
  if (doc.getElementsByTagName('parsererror').length) {
    return null
  }
  const diagrams = Array.from(doc.getElementsByTagName('diagram'))
  const pages: string[] = []
  if (diagrams.length > 0) {
    for (const diagram of diagrams) {
      const model = diagram.getElementsByTagName('mxGraphModel')[0]
      if (model) {
        const svg = drawioToSvg(new XMLSerializer().serializeToString(model))
        if (svg) pages.push(svg)
        continue
      }
      const text = diagram.textContent ?? ''
      if (!text.trim()) continue
      try {
        const svg = drawioToSvg(decodeDiagramText(text))
        if (svg) pages.push(svg)
      } catch {
        // Skip a page we cannot decode; other pages may still render.
      }
    }
  } else {
    const svg = drawioToSvg(xml)
    if (svg) pages.push(svg)
  }
  return pages.length > 0 ? pages.join('\n') : null
}

/** Render a spreadsheet (xlsx/xls/ods) as one or more HTML tables. */
function spreadsheetToHtml(workbook: XLSX.WorkBook): string {
  const sections = workbook.SheetNames.map((name) => {
    const sheet = workbook.Sheets[name]
    const rows = XLSX.utils.sheet_to_json<unknown[]>(sheet, {
      header: 1,
      raw: false,
      defval: '',
    })
    if (!rows.length) {
      return `<section><h2>${esc(name)}</h2><p class="doc-empty">—</p></section>`
    }
    const body = rows
      .map((row, rowIndex) => {
        const tag = rowIndex === 0 ? 'th' : 'td'
        const cells = row
          .map((cell) => `<${tag}>${esc(String(cell ?? ''))}</${tag}>`)
          .join('')
        return `<tr>${cells}</tr>`
      })
      .join('')
    return `<section><h2>${esc(name)}</h2><table>${body}</table></section>`
  })
  return sections.join('')
}

/**
 * Build a rendered preview for a file:
 * - PDF and images use the browser's native rendering (object URL);
 * - DOCX is converted to sanitized HTML with mammoth;
 * - XLSX/XLS/ODS become sanitized HTML tables (one per sheet);
 * - draw.io / mxGraph XML becomes an inline SVG;
 * - anything else reports `none` (the user can still download the original).
 *
 * Object URLs returned here are owned by the caller and must be revoked.
 */
export async function buildDocumentPreview(blob: Blob, name: string): Promise<DocumentPreview> {
  const ext = extension(name)
  if (ext === 'pdf') {
    return { kind: 'pdf', url: URL.createObjectURL(blob) }
  }
  if (IMAGE_EXT.has(ext)) {
    // Blob must carry the real mime: a type-less blob URL does not render as an
    // <img> (SVG especially), which is why the viewer showed a blank/broken file.
    const mime = IMAGE_MIME[ext] ?? 'application/octet-stream'
    const typed = blob.type === mime ? blob : new Blob([blob], { type: mime })
    return { kind: 'image', url: URL.createObjectURL(typed) }
  }
  if (ext === 'docx') {
    try {
      // Rendered faithfully by docx-preview in the dialog (its own styles).
      return { kind: 'docx', data: await blob.arrayBuffer() }
    } catch {
      return { kind: 'none' }
    }
  }
  if (SHEET_EXT.has(ext)) {
    try {
      const workbook =
        ext === 'csv'
          ? XLSX.read(await blob.text(), { type: 'string' })
          : XLSX.read(new Uint8Array(await blob.arrayBuffer()), { type: 'array' })
      return { kind: 'html', html: DOMPurify.sanitize(spreadsheetToHtml(workbook)) }
    } catch {
      return { kind: 'none' }
    }
  }
  if (DRAWIO_EXT.has(ext)) {
    try {
      const svg = await drawioFileToSvg(await blob.text())
      return svg ? { kind: 'html', html: svg } : { kind: 'none' }
    } catch {
      return { kind: 'none' }
    }
  }
  return { kind: 'none' }
}

export function revokePreview(preview: DocumentPreview | null): void {
  if (preview && (preview.kind === 'pdf' || preview.kind === 'image')) {
    URL.revokeObjectURL(preview.url)
  }
}
