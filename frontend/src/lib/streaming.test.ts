import { describe, expect, it } from 'vitest'
import { streamContentMode } from './streaming'

describe('streamContentMode', () => {
  it('renders plain text while the model is actively streaming', () => {
    expect(streamContentMode(true, 'hello **world**')).toBe('plain')
  })

  it('renders markdown once the reply completes', () => {
    expect(streamContentMode(false, 'hello **world**')).toBe('markdown')
  })

  it('renders markdown for a halted/stopped stream that keeps its buffer', () => {
    expect(streamContentMode(false, 'partial reply')).toBe('markdown')
  })

  it('treats an empty live buffer as markdown (nothing rendered plain)', () => {
    expect(streamContentMode(true, '')).toBe('markdown')
  })
})
