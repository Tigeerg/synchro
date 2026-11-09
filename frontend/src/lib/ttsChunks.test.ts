import { describe, expect, it } from 'vitest'
import {
  splitForSpeech,
  splitForSpeechChunks,
  DEFAULT_TTS_CHUNK,
} from './ttsChunks'

function allTokens(text: string): string[] {
  return text
    .split(/\s+/)
    .map((token) => token.replace(/[.!?;]+$/g, ''))
    .filter(Boolean)
}

describe('splitForSpeech', () => {
  it('returns an empty array for empty or whitespace input', () => {
    expect(splitForSpeech('')).toEqual([])
    expect(splitForSpeech('   \n  ')).toEqual([])
  })

  it('keeps short text as a single chunk', () => {
    expect(splitForSpeech('Привет, мир!')).toEqual(['Привет, мир!'])
    expect(splitForSpeech('Hello world.')).toEqual(['Hello world.'])
  })

  it('splits at sentence and line boundaries but stays under the limit', () => {
    const text = Array.from(
      { length: 20 },
      (_, i) => `Sentence number ${i} with enough words to fill space.`,
    ).join(' ')
    const chunks = splitForSpeech(text, 240)
    expect(chunks.length).toBeGreaterThan(1)
    expect(chunks.every((chunk) => chunk.length <= 240)).toBe(true)
  })

  it('breaks long sentences by words when they exceed the limit', () => {
    const word = 'a'.repeat(50)
    const text = `${word} ${word} ${word} ${word} ${word}` // 5 words * 50 + 4 spaces = 254 chars
    const chunks = splitForSpeech(text, 240)
    expect(chunks.length).toBeGreaterThan(1)
    expect(chunks.every((chunk) => chunk.length <= 240)).toBe(true)
  })

  it('hard-cuts a single token with no usable break', () => {
    const token = 'x'.repeat(500)
    const chunks = splitForSpeech(token, 240)
    expect(chunks.length).toBe(3)
    expect(chunks[0]).toBe('x'.repeat(240))
    expect(chunks[1]).toBe('x'.repeat(240))
    expect(chunks[2]).toBe('x'.repeat(20))
  })

  it('does not lose any text across chunks', () => {
    const text =
      'Этот длинный ответ содержит несколько предложений. Второе предложение ещё длиннее, чтобы наверняка превысить лимит и разбиться на чанки. И третье, короткое! Перенос строки тоже работает.\nА вот и продолжение текста после переноса — ещё одна мысль.'
    const chunks = splitForSpeech(text, 240)
    expect(chunks.length).toBeGreaterThan(1)

    const joined = allTokens(chunks.join(' '))
    const original = allTokens(text)
    expect(joined).toEqual(original)
    expect(chunks.every((chunk) => chunk.length <= 240)).toBe(true)
  })

  it('defaults to the standard chunk size', () => {
    expect(DEFAULT_TTS_CHUNK).toBeGreaterThan(0)
    const text = Array.from({ length: 10 }, (_, i) => `Sentence number ${i}.`).join(' ')
    const chunks = splitForSpeech(text)
    expect(chunks.every((chunk) => chunk.length <= DEFAULT_TTS_CHUNK)).toBe(true)
  })

  it('respects a small maxChars floor without infinite loops', () => {
    const text = 'ab ab ab ab'
    const chunks = splitForSpeech(text, 3)
    expect(chunks.every((chunk) => chunk.length <= 3)).toBe(true)
    expect(allTokens(chunks.join(' '))).toEqual(allTokens(text))
  })
})

describe('splitForSpeechChunks', () => {
  it('returns nothing for empty input', () => {
    expect(splitForSpeechChunks('')).toEqual([])
  })

  it('adds a sentence pause between chunks inside a paragraph', () => {
    const chunks = splitForSpeechChunks('Первое предложение. Второе предложение.', 20)
    expect(chunks.map((c) => c.text)).toEqual(['Первое предложение.', 'Второе предложение.'])
    expect(chunks[0].pauseMs).toBe(180)
    expect(chunks[1].pauseMs).toBe(0)
  })

  it('adds a longer pulse between paragraphs', () => {
    const chunks = splitForSpeechChunks('Первый абзац.\n\nВторой абзац.')
    expect(chunks).toHaveLength(2)
    expect(chunks[0].pauseMs).toBe(480)
    expect(chunks[1].pauseMs).toBe(0)
  })

  it('uses a short continuation pause when a long sentence is cut', () => {
    const text = 'aaaaaaaaaa bbbbbbbbbb cccccccccc dddddddddd'
    const chunks = splitForSpeechChunks(text, 25)
    expect(chunks.length).toBeGreaterThan(1)
    expect(chunks[0].pauseMs).toBe(40)
    expect(chunks.every((c) => c.text.length <= 25)).toBe(true)
  })

  it('does not lose text', () => {
    const text = 'Первое. Второе!\n\nТретий абзац с текстом.'
    const joined = allTokens(
      splitForSpeechChunks(text)
        .map((c) => c.text)
        .join(' '),
    )
    expect(joined).toEqual(allTokens(text))
  })
})