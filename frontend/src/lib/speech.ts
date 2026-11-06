import type { SupportedLanguage } from '../i18n/language'

export const TTS_MAX_CHARACTERS = 4000

const SPEECH_LOCALES: Record<SupportedLanguage, string> = {
  ru: 'ru-RU',
  en: 'en-US',
}

export function speechLocale(language: SupportedLanguage): string {
  return SPEECH_LOCALES[language]
}

/**
 * Speech synthesis should not read Markdown punctuation, code fences or link
 * targets aloud. Keep the readable text and collapse the rest to single spaces.
 */
export function stripMarkdownForSpeech(markdown: string): string {
  return markdown
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/~~~[\s\S]*?~~~/g, ' ')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/^\s{0,3}#{1,6}\s+/gm, '')
    .replace(/^\s*>\s?/gm, '')
    .replace(/^\s*[-*+]\s+/gm, '')
    .replace(/^\s*\d+[.)]\s+/gm, '')
    .replace(/(\*\*|__)(.*?)\1/g, '$2')
    .replace(/(\*|_)(.*?)\1/g, '$2')
    .replace(/~~(.*?)~~/g, '$1')
    .replace(/^[\s|:-]*-{3,}[\s|:-]*$/gm, ' ')
    .replace(/\|/g, ' ')
    .replace(/^\s*[-*_]{3,}\s*$/gm, ' ')
    .replace(/<[^>]+>/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

export function truncateForSpeech(text: string, limit = TTS_MAX_CHARACTERS): string {
  if (text.length <= limit) {
    return text
  }
  const slice = text.slice(0, limit)
  const breakAt = Math.max(
    slice.lastIndexOf('. '),
    slice.lastIndexOf('! '),
    slice.lastIndexOf('? '),
    slice.lastIndexOf('\n'),
  )
  const kept = breakAt > limit * 0.6 ? slice.slice(0, breakAt + 1) : slice
  return `${kept.trim()}…`
}

export function transcriptWithPrefix(prefix: string, transcript: string): string {
  if (!transcript) {
    return prefix
  }
  if (!prefix) {
    return transcript
  }
  const separator = /\s$/.test(prefix) || /^\s/.test(transcript) ? '' : ' '
  return `${prefix}${separator}${transcript}`
}
