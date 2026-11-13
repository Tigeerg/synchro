/**
 * File-type classification for the file tree: maps a file name / MIME to a
 * coarse kind used to pick an icon and an accent colour. Kept pure so the
 * mapping is unit-testable and shared by the chat files panel and the project
 * workspace tree.
 */

export type FileKind =
  | 'image'
  | 'pdf'
  | 'doc'
  | 'sheet'
  | 'slide'
  | 'text'
  | 'code'
  | 'archive'
  | 'audio'
  | 'video'
  | 'other'

const BY_EXT: Record<string, FileKind> = {
  png: 'image',
  jpg: 'image',
  jpeg: 'image',
  gif: 'image',
  webp: 'image',
  svg: 'image',
  bmp: 'image',
  heic: 'image',
  pdf: 'pdf',
  doc: 'doc',
  docx: 'doc',
  odt: 'doc',
  rtf: 'doc',
  xls: 'sheet',
  xlsx: 'sheet',
  ods: 'sheet',
  csv: 'sheet',
  ppt: 'slide',
  pptx: 'slide',
  odp: 'slide',
  txt: 'text',
  md: 'text',
  markdown: 'text',
  log: 'text',
  epub: 'text',
  html: 'code',
  htm: 'code',
  json: 'code',
  yaml: 'code',
  yml: 'code',
  xml: 'code',
  js: 'code',
  ts: 'code',
  tsx: 'code',
  jsx: 'code',
  py: 'code',
  rs: 'code',
  go: 'code',
  css: 'code',
  sh: 'code',
  zip: 'archive',
  rar: 'archive',
  '7z': 'archive',
  tar: 'archive',
  gz: 'archive',
  mp3: 'audio',
  wav: 'audio',
  ogg: 'audio',
  flac: 'audio',
  m4a: 'audio',
  mp4: 'video',
  mov: 'video',
  webm: 'video',
  mkv: 'video',
}

const BY_MIME: Record<string, FileKind> = {
  'image/': 'image',
  'application/pdf': 'pdf',
  'audio/': 'audio',
  'video/': 'video',
  'application/zip': 'archive',
  'application/x-zip-compressed': 'archive',
}

/** Lower-case extension without the dot, or '' when there is none. */
export function fileExtension(name: string): string {
  const dot = name.lastIndexOf('.')
  if (dot <= 0 || dot === name.length - 1) {
    return ''
  }
  return name.slice(dot + 1).toLowerCase()
}

/** Classify a file by extension first, then by MIME prefix as a fallback. */
export function fileKind(name: string, mime?: string | null): FileKind {
  const ext = fileExtension(name)
  if (ext && BY_EXT[ext]) {
    return BY_EXT[ext]
  }
  if (mime) {
    for (const prefix of Object.keys(BY_MIME)) {
      if (mime === prefix || mime.startsWith(prefix)) {
        return BY_MIME[prefix]
      }
    }
  }
  return 'other'
}

/** Token-based accent class per kind (muted, works in both themes). */
export function fileKindColor(kind: FileKind): string {
  switch (kind) {
    case 'image':
      return 'text-violet-400'
    case 'pdf':
      return 'text-red-400'
    case 'doc':
      return 'text-blue-400'
    case 'sheet':
      return 'text-emerald-400'
    case 'slide':
      return 'text-orange-400'
    case 'code':
      return 'text-cyan-400'
    case 'archive':
      return 'text-amber-400'
    case 'audio':
    case 'video':
      return 'text-pink-400'
    case 'text':
      return 'text-content-muted'
    default:
      return 'text-content-muted'
  }
}
