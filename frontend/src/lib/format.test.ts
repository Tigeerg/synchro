import { describe, expect, it } from 'vitest'
import {
  formatNumber,
  formatRelativeDate,
  formatRub,
  initials,
  messagesLabel,
  pluralRu,
} from './format'

describe('pluralRu', () => {
  it('uses the singular form for 1, 21 and 101', () => {
    expect(pluralRu(1, ['чат', 'чата', 'чатов'])).toBe('чат')
    expect(pluralRu(21, ['чат', 'чата', 'чатов'])).toBe('чат')
    expect(pluralRu(101, ['чат', 'чата', 'чатов'])).toBe('чат')
  })

  it('uses the paucal form for 2-4', () => {
    expect(pluralRu(2, ['чат', 'чата', 'чатов'])).toBe('чата')
    expect(pluralRu(24, ['чат', 'чата', 'чатов'])).toBe('чата')
  })

  it('uses the plural form for 0 and 11-14', () => {
    expect(pluralRu(0, ['чат', 'чата', 'чатов'])).toBe('чатов')
    expect(pluralRu(11, ['чат', 'чата', 'чатов'])).toBe('чатов')
    expect(pluralRu(14, ['чат', 'чата', 'чатов'])).toBe('чатов')
  })
})

describe('locale-aware formatting', () => {
  it('formats numbers for the requested locale', () => {
    expect(formatNumber(1000, 'en')).toBe('1,000')
    expect(formatNumber(1000, 'ru').replace(/\s/g, ' ')).toBe('1 000')
  })

  it('formats RUB amounts for the requested locale', () => {
    expect(formatRub(1234.5, 'ru')).toContain('₽')
    expect(formatRub(1234.5, 'en')).toMatch(/RUB/)
  })

  it('translates yesterday in relative dates', () => {
    const now = new Date()
    const yesterday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1, 12)
    expect(formatRelativeDate(yesterday.toISOString(), 'ru')).toBe('Вчера')
    expect(formatRelativeDate(yesterday.toISOString(), 'en')).toBe('Yesterday')
  })

  it('pluralizes message counts through the active catalog', () => {
    expect(messagesLabel(1, 'ru')).toBe('1 сообщение')
    expect(messagesLabel(2, 'ru')).toBe('2 сообщения')
    expect(messagesLabel(5, 'ru')).toBe('5 сообщений')
    expect(messagesLabel(1000, 'en')).toBe('1,000 messages')
    expect(messagesLabel(1, 'en')).toBe('1 message')
  })
})

describe('initials', () => {
  it('builds one or two uppercase initials', () => {
    expect(initials('Алексей Петров')).toBe('АП')
    expect(initials('owner')).toBe('O')
    expect(initials('   ')).toBe('S')
  })
})
