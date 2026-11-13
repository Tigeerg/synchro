import { cn } from '../../lib/cn'
import { fileKind, fileKindColor } from '../../lib/fileType'
import { FileIcon, ImageIcon } from './Icons'

interface FileTypeIconProps {
  name: string
  mime?: string | null
  className?: string
}

/** Small glyph hinting what a file is (image, pdf, doc, sheet, code, …). */
export function FileTypeIcon({ name, mime, className }: FileTypeIconProps): JSX.Element {
  const kind = fileKind(name, mime)
  const common = cn('h-4 w-4 shrink-0', fileKindColor(kind), className)
  if (kind === 'image') {
    return <ImageIcon className={common} />
  }
  return <FileIcon className={common} />
}
