import { all, createLowlight } from 'lowlight'
import { DETECT_SUBSET } from './codeHighlight'

/**
 * Highlight fenced code blocks for `react-markdown`.
 *
 * `rehype-highlight` builds a fresh `lowlight` instance (and compiles every
 * grammar) on each render. Chat content changes on every streamed token, so
 * that cost repeats dozens of times per second. This plugin keeps one instance
 * for the lifetime of the module and only walks the tree.
 *
 * The subset list keeps auto-detection fast and predictable for untagged
 * blocks; explicit ` ```powershell ` blocks still use the full grammar set.
 */
const lowlight = createLowlight(all)

interface HastNode {
  type: string
  tagName?: string
  value?: string
  children?: HastNode[]
  properties?: Record<string, unknown>
}

function languageOf(node: HastNode): string | false | undefined {
  const list = node.properties?.className
  if (!Array.isArray(list)) {
    return undefined
  }
  let name: string | undefined
  for (const item of list) {
    const value = String(item)
    if (value === 'no-highlight' || value === 'nohighlight') {
      return false
    }
    if (!name && value.startsWith('lang-')) {
      name = value.slice(5)
    } else if (!name && value.startsWith('language-')) {
      name = value.slice(9)
    }
  }
  return name
}

function textOf(node: HastNode): string {
  if (node.type === 'text') {
    return node.value ?? ''
  }
  let text = ''
  for (const child of node.children ?? []) {
    text += textOf(child)
  }
  return text
}

function highlightTree(tree: HastNode, detect: boolean): void {
  const walk = (node: HastNode, parentTag?: string): void => {
    if (node.type === 'element' && node.tagName === 'code' && parentTag === 'pre') {
      const language = languageOf(node)
      if (language === false || (!language && !detect)) {
        return
      }
      const classes = Array.isArray(node.properties?.className)
        ? (node.properties?.className as unknown[])
        : []
      if (!classes.map(String).includes('hljs')) {
        classes.unshift('hljs')
      }
      node.properties = { ...node.properties, className: classes }
      try {
        const result = language
          ? lowlight.highlight(String(language), textOf(node))
          : lowlight.highlightAuto(textOf(node), { subset: [...DETECT_SUBSET] })
        if (!language && result.data?.language) {
          classes.push(`language-${result.data.language}`)
        }
        if (result.children.length > 0) {
          node.children = result.children as HastNode[]
        }
      } catch {
        // Unknown language: keep the escaped source text, as rehype-highlight did.
      }
      return
    }
    for (const child of node.children ?? []) {
      walk(child, node.tagName)
    }
  }
  walk(tree)
}

/** Plugin for tagged blocks only (chat markdown). */
export function rehypeSynchroHighlight(): (tree: HastNode) => void {
  return (tree) => highlightTree(tree, false)
}

/** Plugin that also detects the language of untagged blocks (documents). */
export function rehypeSynchroHighlightDetect(): (tree: HastNode) => void {
  return (tree) => highlightTree(tree, true)
}
