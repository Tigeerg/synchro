import { describe, expect, it } from 'vitest'
import { splitMarkdownBlocks, streamContentMode } from './streaming'

describe('streamContentMode', () => {
  it('always renders final markdown for the live stream (no plain-text jump)', () => {
    expect(streamContentMode(true, 'hello **world**')).toBe('markdown')
    expect(streamContentMode(false, 'hello **world**')).toBe('markdown')
    expect(streamContentMode(false, 'partial reply')).toBe('markdown')
    expect(streamContentMode(true, '')).toBe('markdown')
  })
})

describe('splitMarkdownBlocks', () => {
  it('splits paragraphs on blank lines', () => {
    expect(splitMarkdownBlocks('first\n\nsecond')).toEqual(['first', 'second'])
  })

  it('keeps fenced code blocks with blank lines together', () => {
    const content = 'before\n\n```ts\nconst a = 1\n\nconst b = 2\n```\n\nafter'
    expect(splitMarkdownBlocks(content)).toEqual([
      'before',
      '```ts\nconst a = 1\n\nconst b = 2\n```',
      'after',
    ])
  })

  it('keeps tables and loose lists intact', () => {
    const table = '| a | b |\n| - | - |\n| 1 | 2 |'
    expect(splitMarkdownBlocks(`${table}\n\nafter`)).toEqual([table, 'after'])
    const list = '- one\n\n- two'
    expect(splitMarkdownBlocks(list)).toEqual([list])
  })

  it('keeps a deterministic prefix while the last block grows', () => {
    const before = splitMarkdownBlocks('first\n\nsec')
    const after = splitMarkdownBlocks('first\n\nsecond')
    expect(before[0]).toBe(after[0])
    expect(after[1]).toBe('second')
  })
})
