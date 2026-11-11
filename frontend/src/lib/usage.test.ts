import { describe, expect, it } from 'vitest'
import type { ConversationUsage } from '../api/types'
import {
  usageCompactLabel,
  usageDetailLabel,
  imageUsageCompactLabel,
  imageUsageDetailLabel,
} from './usage'

const sample: ConversationUsage = {
  input_tokens: 1200,
  output_tokens: 300,
  cost_rub: 3.456,
  messages: 8,
}

describe('usageCompactLabel', () => {
  it('renders a compact tokens + cost line for the chosen language', () => {
    const ruLabel = usageCompactLabel(
      { ...sample, input_tokens: 0, output_tokens: 0, cost_rub: 0 },
      'ru',
    )
    expect(ruLabel.replace(/\s/g, ' ')).toBe('0 ток. · 0 ₽')
    expect(usageCompactLabel({ ...sample, cost_rub: 3.46 }, 'en')).toMatch(
      /1\.?5K tok\. ·/,
    )
  })

  it('uses ~1.5K for the summed tokens', () => {
    expect(usageCompactLabel(sample, 'ru')).toContain('ток.')
    expect(usageCompactLabel(sample, 'en')).toContain('tok.')
  })
})

describe('usageDetailLabel', () => {
  it('renders the input/output/cost breakdown', () => {
    expect(usageDetailLabel(sample, 'ru')).toContain('вход')
    expect(usageDetailLabel(sample, 'ru')).toContain('выход')
    expect(usageDetailLabel(sample, 'en')).toContain('in')
    expect(usageDetailLabel(sample, 'en')).toContain('out')
  })

  it('falls back to zero tokens and cost when values are missing or negative', () => {
    expect(usageDetailLabel({ ...sample, input_tokens: -5, output_tokens: -2, cost_rub: -1 }, 'en'))
      .toContain('0 in')
  })
})

describe('imageUsageCompactLabel', () => {
  it('returns null when there is no image generation', () => {
    expect(imageUsageCompactLabel(sample, 'ru')).toBeNull()
    expect(imageUsageCompactLabel({ ...sample, image_count: 0, image_cost_rub: 0 }, 'ru')).toBeNull()
    expect(imageUsageCompactLabel({ ...sample, image_count: -3 }, 'ru')).toBeNull()
  })

  it('formats count · cost for the chosen language', () => {
    const withImages: ConversationUsage = { ...sample, image_count: 3, image_cost_rub: 2.7 }
    expect(imageUsageCompactLabel(withImages, 'ru')?.replace(/\s/g, ' ')).toBe('3 · 2,7 ₽')
    const enLabel = imageUsageCompactLabel(withImages, 'en')
    expect(enLabel).toContain('3')
    expect(enLabel).toContain('2.7')
  })
})

describe('imageUsageDetailLabel', () => {
  it('returns null when there is no image generation', () => {
    expect(imageUsageDetailLabel(sample, 'en')).toBeNull()
  })

  it('formats the detail for the chosen language', () => {
    const withImages: ConversationUsage = { ...sample, image_count: 3, image_cost_rub: 2.7 }
    expect(imageUsageDetailLabel(withImages, 'ru')?.replace(/\s/g, ' ')).toBe(
      'Генерация изображений: 3 шт · 2,7 ₽',
    )
    expect(imageUsageDetailLabel(withImages, 'en')).toContain('Image generation')
    expect(imageUsageDetailLabel(withImages, 'en')).toContain('3')
  })
})