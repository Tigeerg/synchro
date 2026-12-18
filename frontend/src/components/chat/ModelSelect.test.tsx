// @vitest-environment jsdom
import { fireEvent, render } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Model } from '../../api/types'
import i18n from '../../i18n'
import { ModelSelect } from './ModelSelect'

const models: Model[] = [
  { id: 'cheap-model', name: 'Cheap Model', provider: 'mock' },
  { id: 'strong-model', name: 'Strong Model', provider: 'mock' },
]

describe('ModelSelect auto routing option', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('shows the auto option first and hints when auto routing is enabled', () => {
    const { getByLabelText, getByText } = render(
      <ModelSelect
        models={models}
        value="cheap-model"
        autoRouting
        loading={false}
        onChange={() => {}}
      />,
    )
    const select = getByLabelText(i18n.t('chat.modelAria')) as HTMLSelectElement
    const options = Array.from(select.options)
    expect(options[0]?.value).toBe('auto')
    expect(options[0]?.textContent).toBe(i18n.t('chat.modelAuto'))
    expect(options[0]?.title).toBe(i18n.t('chat.modelAutoHint'))
    expect(options.map((option) => option.value)).toEqual([
      'auto',
      'cheap-model',
      'strong-model',
    ])
    expect(getByText(i18n.t('chat.modelLabel'))).toBeDefined()
  })

  it('hides the auto option when auto routing is disabled', () => {
    const { getByLabelText } = render(
      <ModelSelect
        models={models}
        value="cheap-model"
        autoRouting={false}
        loading={false}
        onChange={() => {}}
      />,
    )
    const select = getByLabelText(i18n.t('chat.modelAria')) as HTMLSelectElement
    const values = Array.from(select.options).map((option) => option.value)
    expect(values).not.toContain('auto')
    expect(values).toEqual(['cheap-model', 'strong-model'])
  })

  it('shows an auto conversation with the auto option, not a legacy row', () => {
    const withLegacy: Model[] = [
      { id: 'auto', name: 'auto', provider: '' },
      ...models,
    ]
    const { getByLabelText } = render(
      <ModelSelect
        models={withLegacy}
        value="auto"
        autoRouting
        loading={false}
        onChange={() => {}}
      />,
    )
    const select = getByLabelText(i18n.t('chat.modelAria')) as HTMLSelectElement
    expect(select.value).toBe('auto')
    const options = Array.from(select.options)
    expect(options.map((option) => option.value)).toEqual([
      'auto',
      'cheap-model',
      'strong-model',
    ])
    expect(options[0]?.textContent).toBe(i18n.t('chat.modelAuto'))
  })

  it('sends the literal auto value when selected', () => {
    const onChange = vi.fn()
    const { getByLabelText } = render(
      <ModelSelect
        models={models}
        value="cheap-model"
        autoRouting
        loading={false}
        onChange={onChange}
      />,
    )
    fireEvent.change(getByLabelText(i18n.t('chat.modelAria')), {
      target: { value: 'auto' },
    })
    expect(onChange).toHaveBeenCalledWith('auto')
  })
})
