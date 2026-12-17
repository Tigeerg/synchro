import DOMPurify from 'dompurify'
import { deflateRaw, inflateRaw } from 'pako'
import * as XLSX from 'xlsx'

import type { SheetViewerData } from '../api/types'

/** What the in-window document tab can render for a file. */
export type DocumentPreview =
  | { kind: 'pdf'; url: string }
  | { kind: 'image'; url: string }
  | { kind: 'html'; html: string }
  | { kind: 'docx'; data: ArrayBuffer }
  | { kind: 'markdown'; text: string }
  | { kind: 'code'; text: string; language: string | null }
  | { kind: 'sheet'; data: SheetViewerData }
  | { kind: 'none' }

const IMAGE_EXT = new Set(['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg', 'bmp'])
const SHEET_EXT = new Set(['xlsx', 'xls', 'ods', 'csv'])
const DRAWIO_EXT = new Set(['drawio', 'dio'])
const MARKDOWN_EXT = new Set(['md', 'markdown'])
const PLAIN_EXT = new Set(['txt', 'log'])
const TEXT_EXT = new Set([
  'txt',
  'log',
  'json',
  'yaml',
  'yml',
  'xml',
  'html',
  'htm',
  'css',
  'js',
  'jsx',
  'ts',
  'tsx',
  'py',
  'rs',
  'go',
  'java',
  'c',
  'h',
  'cpp',
  'hpp',
  'sh',
  'bash',
  'sql',
  'ini',
  'cfg',
  'conf',
  'toml',
  'env',
])

/**
 * Source-code extensions → highlight.js grammar (BUG-045). Every entry here is
 * also treated as text, so the viewer opens it as a highlighted code sheet
 * instead of sending it down the document-extraction path.
 */
const CODE_LANGUAGE_BY_EXT: Record<string, string> = {
  py: 'python',
  pyw: 'python',
  ts: 'typescript',
  tsx: 'typescript',
  js: 'javascript',
  jsx: 'javascript',
  mjs: 'javascript',
  cjs: 'javascript',
  rs: 'rust',
  go: 'go',
  java: 'java',
  kt: 'kotlin',
  kts: 'kotlin',
  c: 'c',
  h: 'c',
  cpp: 'cpp',
  cxx: 'cpp',
  cc: 'cpp',
  hpp: 'cpp',
  hh: 'cpp',
  cs: 'csharp',
  rb: 'ruby',
  php: 'php',
  sh: 'bash',
  bash: 'bash',
  zsh: 'bash',
  ps1: 'powershell',
  psm1: 'powershell',
  bat: 'dos',
  cmd: 'dos',
  sql: 'sql',
  toml: 'ini',
  ini: 'ini',
  cfg: 'ini',
  conf: 'ini',
  env: 'ini',
  properties: 'ini',
  css: 'css',
  scss: 'scss',
  less: 'less',
  vue: 'xml',
  svelte: 'xml',
  html: 'xml',
  htm: 'xml',
  r: 'r',
  json: 'json',
  yaml: 'yaml',
  yml: 'yaml',
  xml: 'xml',
  md: 'markdown',
  markdown: 'markdown',
}

/** Extension-less files that are still plain text/code. */
const TEXT_BASENAMES = new Set([
  '.gitignore',
  '.gitattributes',
  '.dockerignore',
  '.editorconfig',
  '.prettierrc',
  '.eslintrc',
  '.npmrc',
  '.nvmrc',
  'dockerfile',
  'makefile',
  'license',
  'procfile',
])

const BASENAME_LANGUAGE: Record<string, string> = {
  dockerfile: 'dockerfile',
  makefile: 'makefile',
}

/** Upper bound for the raw-text fallback (characters rendered in the viewer). */
export const TEXT_PREVIEW_LIMIT = 400_000

/** highlight.js grammar for a file name, or null for plain text. */
export function codeLanguageFor(name: string): string | null {
  const base = (name.split('/').pop() ?? name).toLowerCase()
  if (base in BASENAME_LANGUAGE) {
    return BASENAME_LANGUAGE[base]
  }
  if (PLAIN_EXT.has(extension(base)) || base.startsWith('.')) {
    return null
  }
  return CODE_LANGUAGE_BY_EXT[extension(base)] ?? null
}

/** True for formats we can show as plain text without document extraction. */
export function isTextLikeFile(name: string, mime?: string | null): boolean {
  const base = (name.split('/').pop() ?? name).toLowerCase()
  if (TEXT_BASENAMES.has(base) || base === '.env' || base.startsWith('.env.')) {
    return true
  }
  const ext = extension(base)
  if (TEXT_EXT.has(ext) || ext in CODE_LANGUAGE_BY_EXT || MARKDOWN_EXT.has(ext)) {
    return true
  }
  const type = (mime ?? '').toLowerCase()
  return type.startsWith('text/') || type === 'application/json'
}

/**
 * Read a Blob as an ArrayBuffer in every environment.
 * jsdom's Blob has no `arrayBuffer()`; FileReader covers it.
 */
async function blobToArrayBuffer(blob: Blob): Promise<ArrayBuffer> {
  if (typeof blob.arrayBuffer === 'function') {
    return await blob.arrayBuffer()
  }
  return await new Promise<ArrayBuffer>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result as ArrayBuffer)
    reader.onerror = () => reject(reader.error ?? new Error('blob-read-failed'))
    reader.readAsArrayBuffer(blob)
  })
}

/**
 * Decode raw bytes as UTF-8 for the viewer fallback (BUG-036: a file with a
 * failed extraction can still be read). Returns null for binary data so the
 * dialog keeps its "preview unavailable" state instead of showing garbage.
 */
export function decodeTextPreview(
  bytes: ArrayBuffer,
  limit: number = TEXT_PREVIEW_LIMIT,
): string | null {
  if (bytes.byteLength === 0) {
    return ''
  }
  const text = new TextDecoder('utf-8', { fatal: false }).decode(bytes)
  let suspicious = 0
  const sample = Math.min(text.length, 4096)
  for (let index = 0; index < sample; index += 1) {
    const code = text.charCodeAt(index)
    if (code === 9 || code === 10 || code === 13) {
      continue
    }
    if (code < 32 || code === 0xfffd) {
      suspicious += 1
    }
  }
  if (sample > 0 && suspicious / sample > 0.02) {
    return null
  }
  const trimmed = text.length > limit ? text.slice(0, limit) : text
  // A capped read can cut a multi-byte character: drop the replacement char.
  return trimmed.endsWith('\ufffd') ? trimmed.slice(0, -1) : trimmed
}

const IMAGE_MIME: Record<string, string> = {
  png: 'image/png',
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  gif: 'image/gif',
  webp: 'image/webp',
  svg: 'image/svg+xml',
  bmp: 'image/bmp',
}

/** Correct MIME for an image file name (blob URLs need it to render). */
export function imageMimeFor(name: string): string | null {
  return IMAGE_MIME[extension(name)] ?? null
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
  /** "rhombus" (decision) or "ellipse" when the mxGraph style says so. */
  shape: 'rect' | 'rhombus' | 'ellipse'
  /** True for full-pill terminators (arcSize≈50 or the pastel blue terminator fill). */
  pill: boolean
}

/** Transition angle for an orthogonal edge between two node rects. */
interface OrthoResult {
  d: string
  labelX: number
  labelY: number
}

/**
 * Build a right-angle (orthogonal) polyline from node `a` to node `b`, matching
 * the direction of travel: horizontal-then-vertical when the nodes sit mostly
 * side by side, vertical-then-horizontal when they sit mostly above each other.
 * The label lands on the straight middle segment at its midpoint.
 */
function orthogonalPath(a: DrawioNode, b: DrawioNode): OrthoResult {
  const { w: aw, h: ah } = a
  const { w: bw, h: bh } = b
  const cx1 = a.x + aw / 2
  const cy1 = a.y + ah / 2
  const cx2 = b.x + bw / 2
  const cy2 = b.y + bh / 2
  const dx = cx2 - cx1
  const dy = cy2 - cy1

  let p0x: number
  let p0y: number
  let p3x: number
  let p3y: number

  if (Math.abs(dx) >= Math.abs(dy)) {
    // Horizontal dogleg: exit the right/left side of `a`, enter the left/right
    // side of `b`, with a vertical segment crossing the middle gap.
    if (dx >= 0) {
      p0x = a.x + aw
      p3x = b.x
    } else {
      p0x = a.x
      p3x = b.x + bw
    }
    p0y = cy1
    p3y = cy2
    const midX = (p0x + p3x) / 2
    const d = `M${p0x},${p0y} L${midX},${p0y} L${midX},${p3y} L${p3x},${p3y}`
    return { d, labelX: midX, labelY: (p0y + p3y) / 2 }
  } else {
    // Vertical dogleg: exit the bottom/top of `a`, enter the top/bottom of `b`.
    if (dy >= 0) {
      p0y = a.y + ah
      p3y = b.y
    } else {
      p0y = a.y
      p3y = b.y + bh
    }
    p0x = cx1
    p3x = cx2
    const midY = (p0y + p3y) / 2
    const d = `M${p0x},${p0y} L${p0x},${midY} L${p3x},${midY} L${p3x},${p3y}`
    return { d, labelX: (p0x + p3x) / 2, labelY: midY }
  }
}

/**
 * Corner radius for a node, honouring `rounded` and the pill terminator.
 */
function cornerRadius(n: DrawioNode): number {
  if (n.pill) return Math.min(n.w, n.h) / 2
  return n.rounded ? 12 : 4
}

/**
 * Render a draw.io / mxGraph XML document to an inline SVG. Handles the subset
 * our `create_drawio` skill produces plus generic vertices/edges: rectangles,
 * labels and orthogonal arrows with drop shadows, matching the house style.
 * Returns null when there is nothing to draw.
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
      const rawStyle = cell.getAttribute('style') ?? ''
      const style = parseStyle(rawStyle)
      const shape: DrawioNode['shape'] = /\brhombus\b/.test(rawStyle)
        ? 'rhombus'
        : /\bellipse\b/.test(rawStyle)
          ? 'ellipse'
          : 'rect'
      const fill = style.fillColor ?? '#e0f2fe'
      const arcSize = Number(style.arcSize ?? '0') || 0
      nodes.set(id, {
        x: Number(geo.getAttribute('x') ?? 0) || 0,
        y: Number(geo.getAttribute('y') ?? 0) || 0,
        w: Number(geo.getAttribute('width') ?? 120) || 120,
        h: Number(geo.getAttribute('height') ?? 60) || 60,
        label: value,
        fill,
        stroke: style.strokeColor ?? '#0e7490',
        fontColor: style.fontColor ?? '#0f172a',
        fontSize: Number(style.fontSize ?? 12) || 12,
        rounded: style.rounded === '1',
        shape,
        pill: fill.trim().toLowerCase() === '#d1e9ff' || arcSize >= 40,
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
      `width="${width}" height="${height}" preserveAspectRatio="xMidYMid meet" ` +
      `font-family="ui-sans-serif, system-ui, sans-serif">`,
  )
  parts.push(
    '<defs>' +
      '<marker id="synchro-arrow" markerWidth="10" markerHeight="10" refX="8" refY="3" ' +
      'orient="auto" markerUnits="strokeWidth"><path d="M0,0 L8,3 L0,6 Z" fill="#64748b"/></marker>' +
      '<filter id="synchro-shadow" x="-30%" y="-30%" width="160%" height="160%">' +
      '<feDropShadow dx="0" dy="2" stdDeviation="3" flood-color="#0f172a" flood-opacity="0.15"/>' +
      '</filter>' +
      '</defs>',
  )

  for (const edge of edges) {
    const a = nodes.get(edge.from)
    const b = nodes.get(edge.to)
    if (!a || !b) continue
    const { d, labelX, labelY } = orthogonalPath(a, b)
    parts.push(
      `<path d="${d}" fill="none" stroke="#64748b" stroke-width="1.5" ` +
        'marker-end="url(#synchro-arrow)"/>',
    )
    if (edge.label) {
      parts.push(
        `<text x="${labelX}" y="${labelY}" text-anchor="middle" dominant-baseline="middle" ` +
          `font-size="11" fill="#475569" paint-order="stroke" stroke="#ffffff" ` +
          `stroke-width="4" stroke-linejoin="round">${esc(edge.label)}</text>`,
      )
    }
  }

  for (const n of nodes.values()) {
    if (n.shape === 'rhombus') {
      const cx = n.x + n.w / 2
      const cy = n.y + n.h / 2
      parts.push(
        `<polygon points="${cx},${n.y} ${n.x + n.w},${cy} ${cx},${n.y + n.h} ${n.x},${cy}" ` +
          `fill="${esc(n.fill)}" stroke="${esc(n.stroke)}" stroke-width="1.5" ` +
          'filter="url(#synchro-shadow)"/>',
      )
    } else if (n.shape === 'ellipse') {
      parts.push(
        `<ellipse cx="${n.x + n.w / 2}" cy="${n.y + n.h / 2}" rx="${n.w / 2}" ry="${n.h / 2}" ` +
          `fill="${esc(n.fill)}" stroke="${esc(n.stroke)}" stroke-width="1.5" ` +
          'filter="url(#synchro-shadow)"/>',
      )
    } else {
      parts.push(
        `<rect x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" rx="${cornerRadius(n)}" ` +
          `fill="${esc(n.fill)}" stroke="${esc(n.stroke)}" stroke-width="1.5" ` +
          'filter="url(#synchro-shadow)"/>',
      )
    }
    const maxChars = Math.max(6, Math.floor((n.w - 16) / (n.fontSize * 0.55)))
    const lines = wrapLabel(n.label, n.shape === 'rect' ? maxChars : Math.floor(maxChars * 0.7))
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
 * - Markdown renders as formatted text (no extraction needed);
 * - DOCX is rendered faithfully with docx-preview (its own styles);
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
  if (MARKDOWN_EXT.has(ext)) {
    const text = decodeTextPreview(await blobToArrayBuffer(blob))
    return text === null ? { kind: 'none' } : { kind: 'markdown', text }
  }
  if (isTextLikeFile(name)) {
    // Source code and configs: show the file itself on a dark, highlighted
    // sheet instead of the extracted (anonymised) plain text (BUG-045).
    const text = decodeTextPreview(await blobToArrayBuffer(blob))
    return text === null ? { kind: 'none' } : { kind: 'code', text, language: codeLanguageFor(name) }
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

export interface DrawioCloudOptions {
  /** Layout applied when draw.io opens the diagram, e.g. `verticalFlow`. */
  layout?: string
}

/**
 * Build the official draw.io web-editor URL for a `.drawio` source using the
 * compressed `#create=` fragment: `deflateRaw(encodeURIComponent(xml))` then
 * base64, wrapped in a `{type:'xml',compressed:true,data}` payload. The reverse
 * of the decoding in `decodeDiagramText`. Used to open a diagram in a new tab.
 */
export function compressDrawioCloud(xml: string, options: DrawioCloudOptions = {}): string {
  const encoded = encodeURIComponent(xml)
  let binary = ''
  for (const byte of deflateRaw(encoded)) {
    binary += String.fromCharCode(byte)
  }
  const payload: Record<string, string | boolean> = {
    type: 'xml',
    compressed: true,
    data: btoa(binary),
  }
  if (options.layout) {
    payload.layout = options.layout
  }
  // pv=0 hides the quick-style panel, grid=0 disables the grid so the loaded
  // diagram reads cleanly; the `#create` fragment carries the compressed XML.
  return `https://app.diagrams.net/?pv=0&grid=0#create=${encodeURIComponent(JSON.stringify(payload))}`
}

function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new Image()
    image.onload = () => resolve(image)
    image.onerror = () => reject(new Error('image-load-failed'))
    image.src = src
  })
}

/**
 * Ensure the root `<svg>` has integer `width`/`height` so rasterization gets a
 * non-zero intrinsic size. Model-authored SVGs often carry only `viewBox`, which
 * makes `naturalWidth` 0 in some browsers (export would fail or crop). We derive
 * the size from `viewBox` (fallback 1024x768) and inject it when missing.
 */
export function normalizeSvgSize(svg: string): string {
  const open = svg.match(/<svg\b[^>]*>/i)
  if (!open) {
    return svg
  }
  const tag = open[0]
  const hasW = /\bwidth\s*=\s*["'][\d.]/i.test(tag)
  const hasH = /\bheight\s*=\s*["'][\d.]/i.test(tag)
  if (hasW && hasH) {
    return svg
  }
  let w = 1024
  let h = 768
  const vb = svg.match(/viewBox\s*=\s*["']([^"']+)["']/i)
  if (vb) {
    const parts = vb[1]
      .trim()
      .split(/[\s,]+/)
      .map(Number)
    if (parts.length === 4 && parts[2] > 0 && parts[3] > 0) {
      w = Math.round(parts[2])
      h = Math.round(parts[3])
    }
  }
  const rebuilt = tag
    .replace(/\bwidth\s*=\s*["'][^"']*["']/i, '')
    .replace(/\bheight\s*=\s*["'][^"']*["']/i, '')
    .replace(/^<svg\b/i, `<svg width="${w}" height="${h}"`)
  return svg.replace(open[0], rebuilt)
}

/**
 * Rasterize an inline SVG string onto an offscreen 2D canvas at `scale`.
 * The SVG produced by `drawioToSvg` is self-contained (no external resources),
 * so drawing it needs no network beyond the blob URL we make here.
 */
export async function renderSvgToCanvas(svg: string, scale = 2): Promise<HTMLCanvasElement> {
  const normalized = normalizeSvgSize(svg)
  const url = URL.createObjectURL(new Blob([normalized], { type: 'image/svg+xml' }))
  try {
    const image = await loadImage(url)
    let width = image.naturalWidth || 0
    let height = image.naturalHeight || 0
    if (!width || !height) {
      // Last-resort: read the injected size back from the string.
      const m = normalized.match(/<svg\b[^>]*width="(\d+)"[^>]*height="(\d+)"/i)
      if (m) {
        width = Number(m[1])
        height = Number(m[2])
      }
    }
    if (!width || !height) {
      throw new Error('svg-no-dimensions')
    }
    const canvas = document.createElement('canvas')
    canvas.width = Math.round(width * scale)
    canvas.height = Math.round(height * scale)
    const ctx = canvas.getContext('2d')
    if (!ctx) {
      throw new Error('canvas-2d-unavailable')
    }
    ctx.scale(scale, scale)
    ctx.drawImage(image, 0, 0)
    return canvas
  } finally {
    URL.revokeObjectURL(url)
  }
}

/** Serialize an offscreen canvas to an `image/png` Blob at 2x density already applied. */
export function canvasToPngBlob(canvas: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error('canvas-toBlob-failed'))), 'image/png')
  })
}

/** Rasterize an inline SVG to a PNG Blob (browser-native, no new deps). */
export async function serializeSvgToPng(svg: string, scale = 2): Promise<Blob> {
  return canvasToPngBlob(await renderSvgToCanvas(svg, scale))
}

function blobToDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result))
    reader.onerror = () => reject(reader.error ?? new Error('file-read-failed'))
    reader.readAsDataURL(blob)
  })
}

/**
 * Export an inline SVG as a real PDF blob (A4 page, `jspdf`): rasterize the
 * diagram to PNG at 2x, fit it centered onto the page, keep the aspect ratio.
 * Returns a ready-to-download Blob (`application/pdf`).
 */
export async function svgToPdfBlob(svg: string, scale = 2): Promise<Blob> {
  const png = await serializeSvgToPng(svg, scale)
  const dataUrl = await blobToDataUrl(png)
  const image = await loadImage(dataUrl)
  const { jsPDF } = await import('jspdf')
  const orientation: 'portrait' | 'landscape' =
    image.naturalHeight >= image.naturalWidth ? 'portrait' : 'landscape'
  const doc = new jsPDF({ orientation, unit: 'mm', format: 'a4' })
  const pageWidth = doc.internal.pageSize.getWidth()
  const pageHeight = doc.internal.pageSize.getHeight()
  const ratio = Math.min(pageWidth / image.naturalWidth, pageHeight / image.naturalHeight)
  const width = image.naturalWidth * ratio
  const height = image.naturalHeight * ratio
  doc.addImage(dataUrl, 'PNG', (pageWidth - width) / 2, (pageHeight - height) / 2, width, height)
  return doc.output('blob')
}

/** Trigger a browser download for a Blob without a page reload. */
export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
}
