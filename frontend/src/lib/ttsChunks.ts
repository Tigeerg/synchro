/**
 * Chunking helpers for server-side TTS.
 *
 * The server (Piper) synthesizes the whole piece of text at once, so a long
 * answer takes tens of seconds of silence before the voice starts. Playback is
 * much snappier when we synthesize in small chunks and start the first one as
 * soon as it is ready, pre-fetching the next while the current one plays.
 */

/** Default chunk budget. Safe under the server's 2000-char TTS limit. */
export const DEFAULT_TTS_CHUNK = 240

/** Silence after a sentence-ending chunk before the next chunk (ms). */
const SENTENCE_PAUSE_MS = 180
/** Longer silence between paragraphs (ms). */
const PARAGRAPH_PAUSE_MS = 480
/** Minimal gap when a long sentence had to be cut mid-phrase (ms). */
const CONTINUATION_PAUSE_MS = 40

const SENTENCE_END = /[.!?…]["'»)\]]?$/

/** A chunk of text plus the silence to insert after it before the next one. */
export interface SpeechChunk {
  text: string
  pauseMs: number
}

/**
 * Like {@link splitForSpeech} but keeps paragraph breaks and attaches a pause to
 * each chunk so playback has natural gaps (instead of merging everything into
 * one stream and pausing at arbitrary mid-phrase cut points).
 */
export function splitForSpeechChunks(
  text: string,
  maxChars = DEFAULT_TTS_CHUNK,
): SpeechChunk[] {
  const limit = Math.max(1, Math.floor(maxChars))
  const normalized = text.trim()
  if (!normalized) {
    return []
  }
  const paragraphs = normalized
    .split(/\n\s*\n/)
    .map((paragraph) => paragraph.trim())
    .filter(Boolean)

  const out: SpeechChunk[] = []
  for (const paragraph of paragraphs) {
    const units = paragraph
      .split(/\r?\n+/)
      .flatMap((line) => splitSentences(line))
      .map((part) => part.trim())
      .filter(Boolean)

    const paraChunks: { text: string; endsSentence: boolean }[] = []
    let current = ''
    const flush = (endsSentence: boolean): void => {
      if (current) {
        paraChunks.push({ text: current, endsSentence })
        current = ''
      }
    }

    for (const unit of units) {
      const candidate = current ? `${current} ${unit}` : unit
      if (candidate.length <= limit) {
        current = candidate
        continue
      }
      flush(SENTENCE_END.test(current))
      if (unit.length <= limit) {
        current = unit
        continue
      }
      const pieces = splitLong(unit, limit)
      pieces.forEach((piece, index) => {
        if (index === pieces.length - 1) {
          current = piece
        } else {
          paraChunks.push({ text: piece, endsSentence: false })
        }
      })
    }
    flush(SENTENCE_END.test(current))

    paraChunks.forEach((chunk, index) => {
      const isLast = index === paraChunks.length - 1
      const pause = isLast
        ? PARAGRAPH_PAUSE_MS
        : chunk.endsSentence
          ? SENTENCE_PAUSE_MS
          : CONTINUATION_PAUSE_MS
      out.push({ text: chunk.text, pauseMs: pause })
    })
  }

  if (out.length > 0) {
    out[out.length - 1].pauseMs = 0
  }
  return out
}

/**
 * Split `text` into pieces of at most `maxChars` characters, breaking at
 * sentence boundaries (`.`, `!`, `?`, `;`) and line breaks, and falling back to
 * word boundaries (then hard character cuts) for very long sentences.
 *
 * Punctuation is kept on the sentence chunk so it is spoken naturally and no
 * words are lost. Empty/whitespace-only input yields an empty array.
 */
export function splitForSpeech(text: string, maxChars = DEFAULT_TTS_CHUNK): string[] {
  const limit = Math.max(1, Math.floor(maxChars))
  const normalized = text.trim()
  if (!normalized) {
    return []
  }

  // Split into sentence units, keeping the trailing delimiter on each unit.
  const units = normalized
    .split(/\r?\n+/)
    .flatMap((line) => splitSentences(line))
    .map((part) => part.trim())
    .filter(Boolean)

  const chunks: string[] = []
  let current = ''

  const flush = (): void => {
    if (current) {
      chunks.push(current)
      current = ''
    }
  }

  for (const unit of units) {
    const candidate = current ? `${current} ${unit}` : unit
    if (candidate.length <= limit) {
      current = candidate
      continue
    }
    // Current accumulator is already at capacity — flush it.
    flush()
    if (unit.length <= limit) {
      current = unit
      continue
    }
    // A single sentence exceeds the limit: split by words/characters.
    for (const piece of splitLong(unit, limit)) {
      chunks.push(piece)
    }
  }

  flush()
  return chunks
}

function splitSentences(line: string): string[] {
  // Split on punctuation but keep the delimiter attached to the preceding word.
  const parts = line.split(/([.!?;]+)/)
  const sentences: string[] = []
  let current = ''
  for (let i = 0; i < parts.length; i += 1) {
    const part = parts[i]
    if (part === undefined) {
      continue
    }
    current += part
    // A delimiter part ends a sentence (odd indices in the split array).
    if (i % 2 === 1) {
      if (current.trim()) {
        sentences.push(current)
      }
      current = ''
    }
  }
  if (current.trim()) {
    sentences.push(current)
  }
  return sentences
}

function splitLong(piece: string, limit: number): string[] {
  const result: string[] = []
  let buf = ''
  for (const word of piece.split(/\s+/)) {
    if (!word) {
      continue
    }
    const candidate = buf ? `${buf} ${word}` : word
    if (candidate.length <= limit) {
      buf = candidate
      continue
    }
    if (buf) {
      result.push(buf)
      buf = ''
    }
    if (word.length > limit) {
      // Extremely long token with no usable break: hard character cut.
      for (let i = 0; i < word.length; i += limit) {
        result.push(word.slice(i, i + limit))
      }
    } else {
      buf = word
    }
  }
  if (buf) {
    result.push(buf)
  }
  return result
}