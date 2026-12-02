import { memo, useCallback, useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import ReactMarkdown, { defaultUrlTransform, type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { rehypeSynchroHighlight, rehypeSynchroHighlightDetect } from '../../lib/rehypeHighlight'

type RehypePlugins = Parameters<typeof ReactMarkdown>[0]['rehypePlugins']

// Markdown-level highlighting uses one shared grammar registry (all 190
// languages, so ` ```powershell `/` ```dockerfile ` get tokens too). A plugin
// instance is a plain function; the expensive `lowlight` setup happens once.
const REHYPE_PLUGINS = [rehypeSynchroHighlight] as unknown as RehypePlugins
const REHYPE_PLUGINS_DETECT = [rehypeSynchroHighlightDetect] as unknown as RehypePlugins

/** A file name to turn into an in-app link that opens the attachment viewer. */
export interface FileMention {
  name: string
  onOpen: () => void
}

interface MarkdownProps {
  content: string
  /** File names mentioned in the text that should become clickable (open viewer). */
  fileMentions?: FileMention[]
  /** Resolve a relative image path to a displayable URL (project files). */
  resolveImage?: (raw: string) => Promise<string | null>
  /** Highlight code blocks that carry no language (auto-detect). */
  detectCode?: boolean
  /**
   * Called for a relative link before the browser navigates. The host opens
   * the referenced project file and returns true when it handled the click.
   */
  openLink?: (href: string) => boolean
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

/** Absolute URLs, protocol-relative URLs and in-page anchors are not ours. */
const EXTERNAL_HREF = /^(?:[a-z][a-z0-9+.-]*:|\/\/|#)/i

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
 * instead of a broken thumbnail. A relative `src` (e.g. `../assets/x.svg` inside
 * a README) is resolved by the host through `resolve`, which returns a usable
 * URL (blob: from the project's file storage) or null.
 */
function MarkdownImage({
  src,
  alt,
  resolve,
}: {
  src?: string
  alt?: string
  resolve?: (raw: string) => Promise<string | null>
}): JSX.Element {
  const { t } = useTranslation()
  const [resolved, setResolved] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    setResolved(null)
    setFailed(false)
    if (!resolve || !src) {
      return undefined
    }
    let alive = true
    resolve(src)
      .then((url) => {
        if (!alive) {
          return
        }
        if (url) {
          setResolved(url)
        } else {
          setFailed(true)
        }
      })
      .catch(() => {
        if (alive) {
          setFailed(true)
        }
      })
    return () => {
      alive = false
    }
  }, [resolve, src])

  // With a resolver the raw path is not a browser URL (e.g. `../assets/x.svg`),
  // so it must not be rendered first: the failing request would flash the
  // fallback link before the real blob URL arrives.
  const shown = resolve ? resolved : src

  if (failed || (!shown && !resolve)) {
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

  if (!shown) {
    return <span aria-hidden="true" />
  }

  return <img src={shown} alt={alt ?? ''} onError={() => setFailed(true)} />
}

export const Markdown = memo(function Markdown({
  content,
  fileMentions = [],
  resolveImage,
  detectCode = false,
  openLink,
}: MarkdownProps): JSX.Element {
  const names = useMemo(() => fileMentions.map((m) => m.name), [fileMentions])
  const remarkPlugins = useMemo(
    () => [remarkGfm, remarkFileMentions(names)],
    [names],
  )
  // `detect` highlights fenced blocks that carry no language, which is why
  // some code looked plain next to highlighted neighbours (BUG-042).
  const rehypePlugins = detectCode ? REHYPE_PLUGINS_DETECT : REHYPE_PLUGINS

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
        return (
          <a
            {...props}
            href={href}
            target="_blank"
            rel="noreferrer noopener"
            onClick={(event) => {
              // A link to another file in the same project opens in the viewer
              // instead of navigating the browser to a non-existent URL.
              if (href && openLink && !EXTERNAL_HREF.test(href) && openLink(href)) {
                event.preventDefault()
              }
            }}
          >
            {children}
          </a>
        )
      },
      img({ node, ...props }) {
        void node
        return <MarkdownImage src={props.src} alt={props.alt} resolve={resolveImage} />
      },
    }),
    [fileMentions, resolveImage, openLink],
  )

  return (
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={remarkPlugins}
        rehypePlugins={rehypePlugins}
        urlTransform={urlTransform}
        components={components}
      >
        {content}
      </ReactMarkdown>
    </div>
  )
})
