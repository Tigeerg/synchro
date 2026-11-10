import { describe, expect, it } from 'vitest'
import {
  finalizeStopAndSend,
  observeDraft,
  startStopAndSend,
} from './voiceSend'

describe('startStopAndSend', () => {
  it('opens a pending session with no content for an empty draft', () => {
    const session = startStopAndSend('')
    expect(session.pending).toBe(true)
    expect(session.hasContent).toBe(false)
    expect(session.lastDraft).toBe('')
  })

  it('keeps already-typed content sendable', () => {
    const session = startStopAndSend('hi there')
    expect(session.pending).toBe(true)
    expect(session.hasContent).toBe(true)
  })
})

describe('observeDraft', () => {
  it('records a transcript landing in an empty draft', () => {
    let session = startStopAndSend('')
    session = observeDraft(session, 'hello world')
    expect(session.hasContent).toBe(true)
    expect(session.lastDraft).toBe('hello world')
  })

  it('appends to typed text and keeps content flag', () => {
    let session = startStopAndSend('draft')
    session = observeDraft(session, 'draft and spoken')
    expect(session.hasContent).toBe(true)
    expect(session.lastDraft).toBe('draft and spoken')
  })

  it('ignores an unchanged draft', () => {
    const session = observeDraft(startStopAndSend('same'), 'same')
    expect(session.lastDraft).toBe('same')
  })

  it('does not flag whitespace-only text as content', () => {
    let session = startStopAndSend('')
    session = observeDraft(session, '   ')
    expect(session.hasContent).toBe(false)
  })
})

describe('finalizeStopAndSend', () => {
  it('sends the transcript once content has landed', () => {
    let session = startStopAndSend('')
    session = observeDraft(session, 'spoken answer')
    const result = finalizeStopAndSend(session, 'spoken answer')
    expect(result.sent).toBe(true)
    expect(result.content).toBe('spoken answer')
  })

  it('does not send an empty draft when nothing was transcribed', () => {
    const session = startStopAndSend('')
    const result = finalizeStopAndSend(session, '')
    expect(result.sent).toBe(false)
    expect(result.content).toBe('')
  })

  it('does not send whitespace-only output', () => {
    const session = observeDraft(startStopAndSend(''), '   ')
    const result = finalizeStopAndSend(session, '   ')
    expect(result.sent).toBe(false)
  })

  it('returns no send for an already-closed session', () => {
    const started = startStopAndSend('hi')
    const closed = finalizeStopAndSend(started, 'hi')
    expect(closed.sent).toBe(true)
    const again = finalizeStopAndSend({ ...started, pending: false }, 'hi')
    expect(again.sent).toBe(false)
  })
})
