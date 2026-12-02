import { describe, expect, it } from 'vitest'
import { highlightCode } from './codeHighlight'

describe('highlightCode (BUG-045)', () => {
  it('highlights a known language with token spans', () => {
    const html = highlightCode('def hello(name):\n    return name\n', 'python')
    expect(html).toContain('hljs-keyword')
    expect(html).toContain('hljs-title')
  })

  it('auto-detects the language when the file extension gives none', () => {
    const html = highlightCode('def hello(name):\n    return name\n', null)
    expect(html).toContain('hljs-')
  })

  it('escapes markup so file content cannot inject HTML', () => {
    const html = highlightCode('<script>alert(1)</script>', 'plaintext')
    expect(html).not.toContain('<script>')
    expect(html).toContain('&lt;script&gt;')
  })
})
