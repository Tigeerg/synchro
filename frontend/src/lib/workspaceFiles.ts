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
  const folders: FolderItems<T>[] = [...byFolder.entries()].map(([name, list]) => ({
    name,
    items: list,
  }))
  return { root, folders }
}

export function groupWorkspaceFiles(files: WorkspaceFile[]): FileTree {
  const { root, folders } = groupByFolder(files)
  return { root, folders: folders.map((folder) => ({ name: folder.name, files: folder.items })) }
}

/** Parent folder of a file path ("" for the root). */
export function parentFolder(path: string): string {
  const slash = path.lastIndexOf('/')
  return slash === -1 ? '' : path.slice(0, slash)
}

/** Base name of a folder path ("a/b" → "b"). */
export function folderBaseName(path: string): string {
  const slash = path.lastIndexOf('/')
  return slash === -1 ? path : path.slice(slash + 1)
}

/** True when `child` is `parent` itself or lies inside it. */
export function isWithinFolder(child: string, parent: string): boolean {
  return child === parent || child.startsWith(`${parent}/`)
}

/**
 * Every folder path present in the project: the ones the server reported
 * (empty folders included) plus all ancestors of file paths. Sorted so parents
 * come before their children.
 */
export function collectFolderPaths(files: WorkspaceFile[], reported: string[] = []): string[] {
  const set = new Set<string>()
  for (const folder of reported) {
    if (folder) {
      set.add(folder)
    }
  }
  for (const file of files) {
    const parts = parentFolder(file.path).split('/').filter(Boolean)
    for (let index = 1; index <= parts.length; index += 1) {
      set.add(parts.slice(0, index).join('/'))
    }
  }
  return [...set].sort((a, b) => a.localeCompare(b))
}

/** Files whose parent folder is exactly `folder` ("" = root). */
export function filesInFolder(files: WorkspaceFile[], folder: string): WorkspaceFile[] {
  return files.filter((file) => parentFolder(file.path) === folder)
}

/** Direct child folders of `folder` ("" = root). */
export function childFolders(folders: string[], folder: string): string[] {
  const prefix = folder ? `${folder}/` : ''
  return folders.filter((path) => {
    if (!path.startsWith(prefix) || path === folder) {
      return false
    }
    const rest = path.slice(prefix.length)
    return rest !== '' && !rest.includes('/')
  })
}

/** Case-insensitive search by file name (falls back to the full path). */
export function filterWorkspaceFiles(files: WorkspaceFile[], query: string): WorkspaceFile[] {
  const needle = query.trim().toLowerCase()
  if (!needle) {
    return files
  }
  return files.filter(
    (file) =>
      file.name.toLowerCase().includes(needle) || file.path.toLowerCase().includes(needle),
  )
}

/** Files at or below a folder, used to warn before deleting it. */
export function filesUnderFolder(files: WorkspaceFile[], folder: string): WorkspaceFile[] {
  return files.filter((file) => parentFolder(file.path) === folder || file.path.startsWith(`${folder}/`))
}

/** Join `base` with a relative path, resolving "." and ".." (null if it escapes the root). */
function joinRelative(base: string, raw: string): string | null {
  const parts = base.split('/').filter(Boolean)
  for (const segment of raw.split('/')) {
    if (!segment || segment === '.') {
      continue
    }
    if (segment === '..') {
      if (parts.length === 0) {
        return null
      }
      parts.pop()
      continue
    }
    parts.push(segment)
  }
  return parts.join('/')
}

/**
 * Resolve an image path from a Markdown file to a project file (BUG-041).
 * Handles `./`, `../`, root-relative `/path`, URL-encoded names and a
 * case-insensitive match; falls back to a unique file name match.
 */
export function resolveRelativeFile(
  fromPath: string,
  rawSrc: string,
  files: WorkspaceFile[],
): WorkspaceFile | null {
  const raw = rawSrc.split('#')[0].split('?')[0]
  if (!raw) {
    return null
  }
  let decoded = raw
  try {
    decoded = decodeURIComponent(raw)
  } catch {
    // Malformed escapes: keep the raw string.
  }
  const target = decoded.startsWith('/')
    ? joinRelative('', decoded)
    : joinRelative(parentFolder(fromPath), decoded)
  if (target === null) {
    return null
  }
  const exact =
    files.find((file) => file.path === target) ??
    files.find((file) => file.path.toLowerCase() === target.toLowerCase())
  if (exact) {
    return exact
  }
  const name = target.split('/').pop()
  if (!name) {
    return null
  }
  // A bare name is a last resort: only when exactly one file has it, so a
  // duplicated `README.md` elsewhere cannot silently open the wrong document.
  const byName = files.filter((file) => file.name === name)
  return byName.length === 1 ? byName[0] : null
}