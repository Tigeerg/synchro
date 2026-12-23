import { useMemo } from 'react'
import type { MessagePart, StreamToolEvent } from '../../api/types'
import { Markdown, type FileMention } from './Markdown'
import { StepsProgress } from './StepsProgress'

interface MessagePartsProps {
  parts: MessagePart[]
  /** Stable prefix for unique StepsProgress ids. */
  idPrefix: string
  fileMentions?: FileMention[]
  /** Whether the stream is still producing output (running step indicator). */
  running?: boolean
}

/**
 * Renders ordered assistant parts (text blocks + tool steps) exactly the same
 * way live and after reload: text → steps → text in chronological order.
 * Consecutive tool parts are grouped into one expandable StepsProgress.
 */
export function MessageParts({
  parts,
  idPrefix,
  fileMentions,
  running = false,
}: MessagePartsProps): JSX.Element | null {
  const blocks = useMemo(() => {
    const list: Array<
      { type: 'text'; text: string } | { type: 'tools'; tools: StreamToolEvent[] }
    > = []
    for (const part of parts) {
      if (part.type === 'text') {
        const text = (part.text ?? '').trim()
        if (!text) {
          continue
        }
        const last = list[list.length - 1]
        if (last?.type === 'text') {
          last.text = `${last.text}\n\n${text}`
        } else {
          list.push({ type: 'text', text })
        }
        continue
      }
      if (!part.skill) {
        continue
      }
      const event: StreamToolEvent = {
        phase: 'done',
        skill: part.skill,
        status: part.status ?? 'ok',
        ...(part.tool_run_id ? { callId: part.tool_run_id } : {}),
        ...(part.summary ? { summary: part.summary } : {}),
        ...(part.detail ? { detail: part.detail } : {}),
      }
      const last = list[list.length - 1]
      if (last?.type === 'tools') {
        last.tools.push(event)
      } else {
        list.push({ type: 'tools', tools: [event] })
      }
    }
    return list
  }, [parts])

  if (blocks.length === 0) {
    return null
  }
  return (
    <div className="space-y-1.5">
      {blocks.map((block, index) =>
        block.type === 'text' ? (
          <div key={`${idPrefix}-text-${index}`} className="px-0.5">
            <Markdown content={block.text} fileMentions={fileMentions} />
          </div>
        ) : (
          <div key={`${idPrefix}-tool-${index}`} className="px-0.5">
            <StepsProgress
              tools={block.tools}
              running={running && block.tools.some((tool) => tool.status === 'running')}
              id={`${idPrefix}-steps-${index}`}
            />
          </div>
        ),
      )}
    </div>
  )
}
