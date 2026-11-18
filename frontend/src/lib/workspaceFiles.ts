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

export interface FolderItems<T> {
  name: string
  items: T[]
}

export interface FolderTree<T> {
  root: T[]
  folders: FolderItems<T>[]
}

/** Group any path-bearing items by their first path segment (single level). */
export function groupByFolder<T extends { path: string }>(items: T[]): FolderTree<T> {
  const root: T[] = []
  const byFolder = new Map<string, T[]>()
  for (const item of items) {
    const slash = item.path.indexOf('/')
    if (slash === -1) {
      root.push(item)
      continue
    }
    const folder = item.path.slice(0, slash)
    const bucket = byFolder.get(folder)
    if (bucket) {
      bucket.push(item)
    } else {
      byFolder.set(folder, [item])
    }
  }
  const folders: FolderItems<T>[] = [...byFolder.entries()]
    .map(([name, list]) => ({ name, items: list }))
    .sort((a, b) => a.name.localeCompare(b.name))
  return { root, folders }
}

export function groupWorkspaceFiles(files: WorkspaceFile[]): FileTree {
  const { root, folders } = groupByFolder(files)
  return { root, folders: folders.map((folder) => ({ name: folder.name, files: folder.items })) }
}