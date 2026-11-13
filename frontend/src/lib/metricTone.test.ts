import { describe, expect, it } from 'vitest'
import {
  metricTone,
  toneBorderClass,
  toneLabelKey,
  toneTextClass,
} from './metricTone'

describe('metricTone cpu', () => {
  it('is ok below 60', () => {
    expect(metricTone(0, 'cpu')).toBe('ok')
    expect(metricTone(59.9, 'cpu')).toBe('ok')
  })

  it('is warn from 60 through 85', () => {
    expect(metricTone(60, 'cpu')).toBe('warn')
    expect(metricTone(85, 'cpu')).toBe('warn')
  })

  it('is danger above 85', () => {
    expect(metricTone(86, 'cpu')).toBe('danger')
    expect(metricTone(100, 'cpu')).toBe('danger')
  })
})

describe('metricTone memory and disk', () => {
  it('is ok below 70', () => {
    expect(metricTone(0, 'memory')).toBe('ok')
    expect(metricTone(69.9, 'memory')).toBe('ok')
    expect(metricTone(0, 'disk')).toBe('ok')
  })

  it('is warn from 70 through 90', () => {
    expect(metricTone(70, 'memory')).toBe('warn')
    expect(metricTone(90, 'memory')).toBe('warn')
    expect(metricTone(70, 'disk')).toBe('warn')
    expect(metricTone(90, 'disk')).toBe('warn')
  })

  it('is danger above 90', () => {
    expect(metricTone(91, 'memory')).toBe('danger')
    expect(metricTone(100, 'disk')).toBe('danger')
  })
})

describe('metricTone neutral', () => {
  it('treats non-finite values as neutral', () => {
    expect(metricTone(Number.NaN, 'cpu')).toBe('neutral')
    expect(metricTone(Number.NaN, 'memory')).toBe('neutral')
    expect(metricTone(Number.NaN, 'disk')).toBe('neutral')
    expect(metricTone(Number.POSITIVE_INFINITY, 'disk')).toBe('neutral')
  })
})

describe('tone presentation helpers', () => {
  it('maps tones to i18n keys', () => {
    expect(toneLabelKey('ok')).toBe('diagnostics.toneOk')
    expect(toneLabelKey('warn')).toBe('diagnostics.toneWarn')
    expect(toneLabelKey('danger')).toBe('diagnostics.toneDanger')
    expect(toneLabelKey('neutral')).toBe('diagnostics.toneNeutral')
  })

  it('assigns distinct readable colors to the three tones', () => {
    const classes = [toneTextClass('ok'), toneTextClass('warn'), toneTextClass('danger')]
    expect(new Set(classes).size).toBe(3)
    expect(toneBorderClass('ok')).toContain('mint')
    expect(toneBorderClass('warn')).toContain('warning')
    expect(toneBorderClass('danger')).toContain('danger')
    expect(toneBorderClass('neutral')).toContain('line')
  })
})
