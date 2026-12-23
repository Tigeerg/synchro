/**
 * Streaming reply rendering helpers.
 *
 * The live stream is rendered with the same `Markdown` component as the saved
 * message (no plain-text → Markdown style jump when the answer completes).
 * To keep that cheap, markdown is split into top-level blocks: during streaming
 * only the last (growing) block is re-parsed, while already finished blocks are
 * memoised and left untouched.
 */
export type StreamContentMode = 'plain' | 'markdown'

export function streamContentMode(_streaming: boolean, _text: string): StreamContentMode {
  // Kept for backward compatibility: the live stream now always uses the final
  // Markdown presentation so the text/style never changes mid-read.
  return 'markdown'
}

const LIST_ITEM = /^\s*(?:[-*+]|\d+[.)])\s+/
const FENCE = /^\s*(```|~~~)/

/**
 * Split markdown into blocks that can be rendered independently without
 * changing how the message looks. Splits on blank lines outside fenced code,
 * except when the blank line is inside a loose list or before an indented
 * continuation paragraph.
 */
export function splitMarkdownBlocks(content: string): string[] {
  if (!content) {
    return []
  }
  const lines = content.split('\n')
  const blocks: string[] = []
  let current: string[] = []
  let fence: string | null = null

  const flush = (): void => {
    if (current.length > 0 && current.some((line) => line.trim() !== '')) {
      blocks.push(current.join('\n'))
    }
    current = []
  }

  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index]
    if (fence) {
      current.push(line)
      if (line.trimStart().startsWith(fence)) {
        fence = null
      }
      continue
    }
    const fenceMatch = line.match(FENCE)
    if (fenceMatch) {
      fence = fenceMatch[1]
      current.push(line)
      continue
    }
    if (line.trim() === '') {
      let nextIndex = index + 1
      while (nextIndex < lines.length && lines[nextIndex].trim() === '') {
        nextIndex += 1
      }
      if (nextIndex >= lines.length) {
        current.push(line)
        continue
      }
      const next = lines[nextIndex]
      const previous = current.length > 0 ? current[current.length - 1] : ''
      const nextIndented = /^\s/.test(next)
      const listContinuation = LIST_ITEM.test(previous) && LIST_ITEM.test(next)
      const tableRow = previous.trimStart().startsWith('|') && next.trimStart().startsWith('|')
      if (current.length > 0 && !nextIndented && !listContinuation && !tableRow) {
        flush()
        continue
      }
      current.push(line)
      continue
    }
    current.push(line)
  }
  flush()
  return blocks
}
