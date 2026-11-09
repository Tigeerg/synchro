import DOMPurify from 'dompurify'
import * as mammoth from 'mammoth/mammoth.browser'

/** What the in-window document tab can render for a file. */
export type DocumentPreview =
  | { kind: 'pdf'; url: string }
  | { kind: 'image'; url: string }
  | { kind: 'html'; html: string }
  | { kind: 'none' }

const IMAGE_EXT = new Set(['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg', 'bmp'])

function extension(name: string): string {
  const dot = name.lastIndexOf('.')
  return dot >= 0 ? name.slice(dot + 1).toLowerCase() : ''
}

/**
 * Build a rendered preview for a file:
 * - PDF and images use the browser's native rendering (object URL);
 * - DOCX is converted to sanitized HTML with mammoth;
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
    return { kind: 'image', url: URL.createObjectURL(blob) }
  }
  if (ext === 'docx') {
    try {
      const arrayBuffer = await blob.arrayBuffer()
      const result = await mammoth.convertToHtml({ arrayBuffer })
      // mammoth output is local, but sanitize defensively before injecting HTML.
      return { kind: 'html', html: DOMPurify.sanitize(result.value) }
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