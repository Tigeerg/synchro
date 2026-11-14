import { memo, useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import ReactMarkdown, { defaultUrlTransform, type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import rehypeHighlight from 'rehype-highlight'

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

// Minimal mdast node types (avoid pulling @types/mdast into the bundle deps).
interface TextNode {
  type: 'text'
  value: string
}
interface LinkNode {
  type: 'link'
  url: string
  children: TextNode[]
  title: null
}
interface ParentNode {
  type: string
  children: Array<TextNode | LinkNode | ParentNode | { type: string }>
}
type AnyNode = ParentNode | TextNode | { type: string; [key: string]: unknown }

const SCHEME = 'synchro-file://'

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

/**
 * Remark plugin: split text nodes and wrap occurrences of file names into link
 * nodes with an internal scheme (`synchro-file://<name>`). Doing this on the AST
 * (not via string injection) is robust: it works inside bold, lists, tables, etc.
 * and never breaks markdown when a name contains punctuation.
 */
function remarkFileMentions(names: string[]) {
  const cleaned = [...names].map((name) => name.trim()).filter((name) => name.length >= 3)
  const ordered = cleaned.sort((a, b) => b.length - a.length)

  return () => (tree: AnyNode) => {
    if (ordered.length === 0) {
      return
    }
    const pattern = new RegExp(`(${ordered.map(escapeRegExp).join('|')})`, 'g')

    const walk = (node: AnyNode): void => {
      const children = (node as ParentNode).children
      if (!Array.isArray(children)) {
        return
      }
      const next: Array<TextNode | LinkNode | AnyNode> = []
      for (const child of children) {
        const childType = (child as { type: string }).type
        if (childType === 'inlineCode' || childType === 'code') {
          const raw = String((child as { value?: string }).value ?? '').trim()
          const match = ordered.find((name) => name === raw)
          if (match) {
            next.push({
              type: 'link',
              url: `${SCHEME}${match}`,
              title: null,
              children: [{ type: 'text', value: match }],
            })
            continue
          }
          next.push(child)
          continue
        }
        if ((child as TextNode).type === 'text') {
          const text = (child as TextNode).value
          let lastIndex = 0
          let match: RegExpExecArray | null
          pattern.lastIndex = 0
          let matched = false
          while ((match = pattern.exec(text)) !== null) {
            matched = true
            if (match.index > lastIndex) {
              next.push({ type: 'text', value: text.slice(lastIndex, match.index) })
            }
            next.push({
              type: 'link',
              url: `${SCHEME}${match[0]}`,
              title: null,
              children: [{ type: 'text', value: match[0] }],
            })
            lastIndex = match.index + match[0].length
          }
          if (!matched) {
            next.push(child)
          } else if (lastIndex < text.length) {
            next.push({ type: 'text', value: text.slice(lastIndex) })
          }
        } else {
          walk(child as AnyNode)
          next.push(child)
        }
      }
      ;(node as ParentNode).children = next as ParentNode['children']
    }

    walk(tree)
  }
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
  const names = useMemo(() => fileMentions.map((m) => m.name), [fileMentions])
  const remarkPlugins = useMemo(
    () => [remarkGfm, remarkFileMentions(names)],
    [names],
  )

  // Only our internal scheme passes the default URL sanitizer unchanged.
  const urlTransform = useCallback(
    (url: string) => (url.startsWith(SCHEME) ? url : defaultUrlTransform(url)),
    [],
  )

  const components: Components = useMemo(
    () => ({
      a({ node, href, children, ...props }) {
        void node
        if (href && href.startsWith(SCHEME)) {
          const name = decodeURIComponent(href.slice(SCHEME.length))
          const mention = fileMentions.find((item) => item.name === name)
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
        remarkPlugins={remarkPlugins}
        rehypePlugins={REHYPE_PLUGINS}
        urlTransform={urlTransform}
        components={components}
      >
        {content}
      </ReactMarkdown>
    </div>
  )
})
