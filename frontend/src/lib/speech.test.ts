import { describe, expect, it } from 'vitest'
import {
  speechLocale,
  stripMarkdownForSpeech,
  transcriptWithPrefix,
  truncateForSpeech,
} from './speech'

describe('speechLocale', () => {
  it('maps supported languages to browser speech locales', () => {
    expect(speechLocale('ru')).toBe('ru-RU')
    expect(speechLocale('en')).toBe('en-US')
  })
})

describe('stripMarkdownForSpeech', () => {
  it('removes emphasis, heading and list markers', () => {
    expect(stripMarkdownForSpeech('# Title\n\n**bold** and *italic*\n- one\n- two')).toBe(
      'Title bold and italic one two',
    )
  })

  it('keeps link labels and drops link targets', () => {
    expect(stripMarkdownForSpeech('See [the docs](https://example.com) now')).toBe(
      'See the docs now',
    )
  })

  it('removes code blocks and inline code backticks', () => {
    expect(stripMarkdownForSpeech('```js\nconst x = 1\n```\nUse `npm test` next')).toBe(
      'Use npm test next',
    )
  })

  it('collapses table separators and extra whitespace', () => {
    expect(stripMarkdownForSpeech('| A | B |\n| --- | --- |\n| 1 | 2 |')).toBe(
      'A B 1 2',
    )
  })

  it('returns an empty string for blank content', () => {
    expect(stripMarkdownForSpeech('   \n\n  ')).toBe('')
  })
})

describe('truncateForSpeech', () => {
  it('leaves short text untouched', () => {
    expect(truncateForSpeech('short text', 100)).toBe('short text')
  })

  it('cuts long text and marks the truncation', () => {
    expect(truncateForSpeech('abcdefghijklmnop', 10)).toBe('abcdefghij…')
  })

  it('prefers a sentence boundary near the limit', () => {
    expect(truncateForSpeech('First sentence. Second sentence is cut', 20)).toBe(
      'First sentence.…',
    )
  })
})

describe('transcriptWithPrefix', () => {
  it('joins draft and transcript with one space', () => {
    expect(transcriptWithPrefix('Hello', 'world')).toBe('Hello world')
  })

  it('does not duplicate existing whitespace', () => {
    expect(transcriptWithPrefix('Hello ', 'world')).toBe('Hello world')
    expect(transcriptWithPrefix('Hello', ' world')).toBe('Hello world')
  })

  it('keeps the prefix when the transcript is empty', () => {
    expect(transcriptWithPrefix('Hello', '')).toBe('Hello')
  })
})
