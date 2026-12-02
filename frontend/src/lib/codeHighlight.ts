import hljs from 'highlight.js/lib/core'
import bash from 'highlight.js/lib/languages/bash'
import c from 'highlight.js/lib/languages/c'
import cpp from 'highlight.js/lib/languages/cpp'
import csharp from 'highlight.js/lib/languages/csharp'
import css from 'highlight.js/lib/languages/css'
import dockerfile from 'highlight.js/lib/languages/dockerfile'
import dos from 'highlight.js/lib/languages/dos'
import go from 'highlight.js/lib/languages/go'
import ini from 'highlight.js/lib/languages/ini'
import java from 'highlight.js/lib/languages/java'
import javascript from 'highlight.js/lib/languages/javascript'
import json from 'highlight.js/lib/languages/json'
import kotlin from 'highlight.js/lib/languages/kotlin'
import less from 'highlight.js/lib/languages/less'
import makefile from 'highlight.js/lib/languages/makefile'
import markdown from 'highlight.js/lib/languages/markdown'
import php from 'highlight.js/lib/languages/php'
import plaintext from 'highlight.js/lib/languages/plaintext'
import powershell from 'highlight.js/lib/languages/powershell'
import python from 'highlight.js/lib/languages/python'
import r from 'highlight.js/lib/languages/r'
import ruby from 'highlight.js/lib/languages/ruby'
import rust from 'highlight.js/lib/languages/rust'
import scss from 'highlight.js/lib/languages/scss'
import sql from 'highlight.js/lib/languages/sql'
import typescript from 'highlight.js/lib/languages/typescript'
import xml from 'highlight.js/lib/languages/xml'
import yaml from 'highlight.js/lib/languages/yaml'

const LANGUAGES = {
  bash,
  c,
  cpp,
  csharp,
  css,
  dockerfile,
  dos,
  go,
  ini,
  java,
  javascript,
  json,
  kotlin,
  less,
  makefile,
  markdown,
  php,
  plaintext,
  powershell,
  python,
  r,
  ruby,
  rust,
  scss,
  sql,
  typescript,
  xml,
  yaml,
}

for (const [name, grammar] of Object.entries(LANGUAGES)) {
  hljs.registerLanguage(name, grammar)
}

/**
 * Languages tried by `highlightAuto`. A curated list keeps detection fast and
 * avoids the odd guesses a 190-language search produces for short snippets.
 */
export const DETECT_SUBSET = [
  'bash',
  'c',
  'cpp',
  'csharp',
  'css',
  'dockerfile',
  'go',
  'ini',
  'java',
  'javascript',
  'json',
  'kotlin',
  'makefile',
  'php',
  'powershell',
  'python',
  'ruby',
  'rust',
  'scss',
  'sql',
  'typescript',
  'xml',
  'yaml',
] as const

/** Highlight at most this many characters in one go (keeps the tab responsive). */
const HIGHLIGHT_LIMIT = 100_000
/** Detection reads only a sample; the chosen grammar then handles the rest. */
const DETECT_SAMPLE = 20_000

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

/**
 * Turn a source file into highlight.js markup. The language comes from the
 * file name; without one the grammar is guessed from the content. Everything
 * past `HIGHLIGHT_LIMIT` is appended as escaped plain text.
 */
export function highlightCode(code: string, language: string | null): string {
  // Do not split a surrogate pair at the cut-off point.
  let cut = Math.min(code.length, HIGHLIGHT_LIMIT)
  const last = code.charCodeAt(cut - 1)
  if (cut > 0 && last >= 0xd800 && last <= 0xdbff) {
    cut -= 1
  }
  const head = code.slice(0, cut)
  const tail = code.slice(cut)
  let html: string
  try {
    let resolved = language && hljs.getLanguage(language) ? language : null
    if (!resolved && head.trim()) {
      const sample = hljs.highlightAuto(head.slice(0, DETECT_SAMPLE), [...DETECT_SUBSET])
      resolved = sample.language ?? null
    }
    html = resolved
      ? hljs.highlight(head, { language: resolved, ignoreIllegals: true }).value
      : escapeHtml(head)
  } catch {
    html = escapeHtml(head)
  }
  return tail ? `${html}${escapeHtml(tail)}` : html
}
