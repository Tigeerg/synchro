import { memo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import rehypeHighlight from 'rehype-highlight'

const REMARK_PLUGINS = [remarkGfm]
const REHYPE_PLUGINS = [rehypeHighlight]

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

const components: Components = {
  a({ node, ...props }) {
    void node
    return <a {...props} target="_blank" rel="noreferrer noopener" />
  },
  img({ node, ...props }) {
    void node
    return <MarkdownImage src={props.src} alt={props.alt} />
  },
}

export const Markdown = memo(function Markdown({ content }: { content: string }): JSX.Element {
  return (
    <div className="markdown">
      <ReactMarkdown remarkPlugins={REMARK_PLUGINS} rehypePlugins={REHYPE_PLUGINS} components={components}>
        {content}
      </ReactMarkdown>
    </div>
  )
})
