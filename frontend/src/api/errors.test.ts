import { describe, expect, it } from 'vitest'
import { localizeServerMessage, statusMessage, toUserMessage } from './errors'

describe('localizeServerMessage', () => {
  it('keeps Russian messages from the backend', () => {
    expect(localizeServerMessage('Чат не найден', 'fallback')).toBe('Чат не найден')
  })

  it('translates known English API errors', () => {
    expect(localizeServerMessage('Invalid credentials', 'fallback')).toBe(
      'Неверный email или пароль.',
    )
    expect(localizeServerMessage('Registration is closed', 'fallback')).toBe(
      'Регистрация закрыта: владелец уже создан.',
    )
  })

  it('never leaks an unknown English detail to the user', () => {
    expect(localizeServerMessage('Traceback at line 42', 'Понятный текст')).toBe('Понятный текст')
  })

  it('returns a Russian fallback for unknown errors', () => {
    expect(toUserMessage(new Error('boom'))).toBe(
      'Не удалось выполнить действие. Попробуйте ещё раз.',
    )
  })
})

describe('statusMessage', () => {
  it('has a friendly message for common HTTP statuses', () => {
    expect(statusMessage(401)).toContain('Сессия')
    expect(statusMessage(422)).toContain('полей')
    expect(statusMessage(599)).toContain('Не удалось')
  })
})
