import type { WorkspaceFile } from '../api/types'

const SIZE_UNITS = ['B', 'KB', 'MB', 'GB', 'TB'] as const

export function formatFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) {
    return `0 ${SIZE_UNITS[0]}`
  }
  let value = bytes
  let unit = 0
  while (value >= 1024 && unit < SIZE_UNITS.length - 1) {
    value /= 1024
    unit += 1
  }
  const rounded = value >= 10 || unit === 0 ? Math.round(value) : Math.round(value * 10) / 10
  return `${rounded} ${SIZE_UNITS[unit]}`
}

// Normalizes a folder input to a relative path. Returns '' for an invalid or empty
// value so the caller can reject it ('' with a non-empty input means invalid).
export function normalizeFolder(input: string): string {
  const cleaned = input.replace(/\\/g, '/').trim().replace(/^\/+|\/+$/g, '')
  if (!cleaned) {
    return ''
  }
  const segments = cleaned.split('/').filter((segment) => segment !== '' && segment !== '.')
  if (segments.length === 0 || segments.some((segment) => segment === '..')) {
    return ''
  }
  return segments.join('/')
}

export type UploadValidationResult = 'ready' | 'no-file' | 'empty-file' | 'invalid-folder'

export function validateUploadInput(
  file: { size: number } | null,
  folderInput: string,
): UploadValidationResult {
  if (!file) {
    return 'no-file'
  }
  if (file.size === 0) {
    return 'empty-file'
  }
  if (folderInput.trim() !== '' && normalizeFolder(folderInput) === '') {
    return 'invalid-folder'
  }
  return 'ready'
}

export interface FileFolderGroup {
  name: string
  files: WorkspaceFile[]
}

export interface FileTree {
  root: WorkspaceFile[]
  folders: FileFolderGroup[]
}

export function groupWorkspaceFiles(files: WorkspaceFile[]): FileTree {
  const root: WorkspaceFile[] = []
  const byFolder = new Map<string, WorkspaceFile[]>()
  for (const file of files) {
    const slash = file.path.indexOf('/')
    if (slash === -1) {
      root.push(file)
    } else {
      const folder = file.path.slice(0, slash)
      const bucket = byFolder.get(folder)
      if (bucket) {
        bucket.push(file)
      } else {
        byFolder.set(folder, [file])
      }
    }
  }
  const folders: FileFolderGroup[] = [...byFolder.entries()]
    .map(([name, list]) => ({ name, files: list }))
    .sort((a, b) => a.name.localeCompare(b.name))
  return { root, folders }
}