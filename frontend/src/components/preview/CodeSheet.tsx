import { useMemo } from 'react'
import { highlightCode } from '../../lib/codeHighlight'

/** Language label shown in the sheet header ("python", "text", …). */
function languageLabel(language: string | null): string {
  return language ?? 'text'
}

/**
 * Source file on a dark code sheet (BUG-045). The grammar comes from the file
 * extension; without one it is guessed from the content. Output of highlight.js
 * is already escaped, so it is safe to inject (no user markup survives).
 */
export function CodeSheet({
  text,
  language,
  name,
}: {
  text: string
  language: string | null
  name: string
}): JSX.Element {
  const html = useMemo(() => highlightCode(text, language), [text, language])
  return (
    <div className="synchro-code mx-auto w-full max-w-[1100px] overflow-hidden rounded-lg border border-[#30363d] shadow-2xl">
      <div className="flex items-center justify-between gap-3 border-b border-[#30363d] px-4 py-2 text-[11px] text-[#8b949e]">
        <span className="min-w-0 truncate">{name}</span>
        <span className="shrink-0 uppercase tracking-wide">{languageLabel(language)}</span>
      </div>
      <pre className="max-h-[80vh] overflow-auto p-4 text-[12.5px] leading-6">
        <code className="hljs" dangerouslySetInnerHTML={{ __html: html }} />
      </pre>
    </div>
  )
}
