import { memo, useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import ReactMarkdown, { defaultUrlTransform, type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import rehypeHighlight from 'rehype-highlight'

const REMARK_PLUGINS = [remarkGfm]
const REHYPE_PLUGINS = [rehypeHighlight]

/** A file name to turn into an in-app link that opens the attachment viewer. */
export interface FileMention {
  name: string
  onOpen: () => void
}

interface MarkdownProps {
  content: string
  /** File names mentioned in the text that should become clickable (open viewer). */
  fileMentions?: FileMention[]
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

/**
 * Turn plain file-name mentions into markdown links with an internal scheme
 * (`synchro-file://<index>`), longest names first so a shorter name never
 * truncates a longer one. Existing links/code are left untouched because the
 * custom scheme is resolved in the `a` renderer, not by the browser.
 */
function linkifyFiles(content: string, mentions: FileMention[]): string {
  if (mentions.length === 0) {
    return content
  }
  const ordered = [...mentions].sort((a, b) => b.name.length - a.name.length)
  let result = content
  ordered.forEach((mention, index) => {
    const name = mention.name.trim()
    if (name.length < 3) {
      return
    }
    const pattern = new RegExp(escapeRegExp(name), 'g')
    result = result.replace(pattern, `[${name}](synchro-file://${index}:${encodeURIComponent(name)})`)
  })
  return result
}

/**
 * Renders a markdown image with a graceful fallback: if the image fails to
 * load (broken URL, blocked by CSP, offline), show a compact "open image" link
 * instead of a broken thumbnail.
 */
function MarkdownImage({ src, alt }: { src?: string; alt?: string }): JSX.Element {
  const { t } = useTranslation()
  const [failed, setFailed] = useState(false)

  if (failed || !src) {
    return (
      <a
        href={src}
        target="_blank"
        rel="noreferrer noopener"
        className="inline-flex max-w-full items-center gap-1 rounded-md border border-line bg-surface/70 px-1.5 py-0.5 text-[11px] leading-4 text-accent underline"
      >
        {t('attach.imageOpenFallback')}
      </a>
    )
  }

  return <img src={src} alt={alt ?? ''} onError={() => setFailed(true)} />
}

export const Markdown = memo(function Markdown({
  content,
  fileMentions = [],
}: MarkdownProps): JSX.Element {
  const linkified = useMemo(() => linkifyFiles(content, fileMentions), [content, fileMentions])

  // react-markdown strips unknown URL schemes by default; allow only our internal
  // scheme through, everything else still goes through the safe default.
  const urlTransform = useCallback(
    (url: string) => (url.startsWith('synchro-file://') ? url : defaultUrlTransform(url)),
    [],
  )

  const components: Components = useMemo(
    () => ({
      a({ node, href, children, ...props }) {
        void node
        if (href && href.startsWith('synchro-file://')) {
          const index = Number(href.slice('synchro-file://'.length).split(':')[0])
          const mention = fileMentions[index]
          if (mention) {
            return (
              <button
                type="button"
                onClick={mention.onOpen}
                className="inline rounded-sm text-accent underline decoration-dotted underline-offset-2 hover:text-accent-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                {children}
              </button>
            )
          }
        }
        return <a {...props} href={href} target="_blank" rel="noreferrer noopener" />
      },
      img({ node, ...props }) {
        void node
        return <MarkdownImage src={props.src} alt={props.alt} />
      },
    }),
    [fileMentions],
  )

  return (
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={REMARK_PLUGINS}
        rehypePlugins={REHYPE_PLUGINS}
        urlTransform={urlTransform}
        components={components}
      >
        {linkified}
      </ReactMarkdown>
    </div>
  )
})
