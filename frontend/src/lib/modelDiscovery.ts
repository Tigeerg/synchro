import type { DiscoveredModel } from '../api/types'

/** How the discovered model list is ordered in the picker. */
export type ModelSortMode = 'name' | 'cheap' | 'expensive'

export const MODEL_SORT_MODES: ModelSortMode[] = ['name', 'cheap', 'expensive']

const SORT_LABEL_KEYS: Record<ModelSortMode, string> = {
  name: 'providers.form.discoverSortName',
  cheap: 'providers.form.discoverSortCheap',
  expensive: 'providers.form.discoverSortExpensive',
}

export function modelSortLabelKey(mode: ModelSortMode): string {
  return SORT_LABEL_KEYS[mode]
}

/** A row can be picked only when the backend marks it selectable. */
export function isSelectableModel(item: DiscoveredModel): boolean {
  return item.selectable !== false
}

/**
 * Translation key of the category badge. Chat models carry no badge; unknown
 * categories fall back to the raw value in the component.
 */
export function modelCategoryKey(item: DiscoveredModel): string | null {
  const category = item.category?.trim()
  if (!category || category === 'chat') {
    return null
  }
  return `providers.form.categories.${category}`
}

/**
 * Single numeric cost used for sorting: the first available of
 * `price_from`, `input_price`, then `output_price`. `null` means no price.
 */
export function modelPriceValue(item: DiscoveredModel): number | null {
  for (const value of [item.price_from, item.input_price]) {
    if (typeof value === 'number' && Number.isFinite(value)) {
      return value
    }
  }
  if (typeof item.output_price === 'number' && Number.isFinite(item.output_price)) {
    return item.output_price
  }
  return null
}

function compareName(left: DiscoveredModel, right: DiscoveredModel): number {
  return left.id < right.id ? -1 : left.id > right.id ? 1 : 0
}

/** Sort a copy of the list; unpriced models always go last, ties by name. */
export function sortDiscoveredModels(
  items: DiscoveredModel[],
  mode: ModelSortMode,
): DiscoveredModel[] {
  if (mode === 'name') {
    return [...items].sort(compareName)
  }
  return [...items].sort((left, right) => {
    const leftPrice = modelPriceValue(left)
    const rightPrice = modelPriceValue(right)
    if (leftPrice === null && rightPrice === null) {
      return compareName(left, right)
    }
    if (leftPrice === null) {
      return 1
    }
    if (rightPrice === null) {
      return -1
    }
    if (leftPrice !== rightPrice) {
      return mode === 'cheap' ? leftPrice - rightPrice : rightPrice - leftPrice
    }
    return compareName(left, right)
  })
}

/** In the default mode only chat-selectable models are visible. */
export function filterDiscoveredModels(
  items: DiscoveredModel[],
  showAll: boolean,
): DiscoveredModel[] {
  return showAll ? items : items.filter(isSelectableModel)
}

/** Round to at most two decimals and strip trailing zeros. */
function formatPriceValue(value: number): string {
  const rounded = Math.round(value * 100) / 100
  return rounded.toFixed(2).replace(/\.?0+$/, '')
}

/**
 * Render a profile model price as `input/output ₽` for the chat model
 * picker. A missing side is shown as an em dash; when neither price is
 * present the function returns null so the caller adds no suffix.
 */
export function formatModelPrice(
  input?: number | null,
  output?: number | null,
): string | null {
  const hasInput = typeof input === 'number' && Number.isFinite(input)
  const hasOutput = typeof output === 'number' && Number.isFinite(output)
  if (!hasInput && !hasOutput) {
    return null
  }
  const left = hasInput ? formatPriceValue(input as number) : '—'
  const right = hasOutput ? formatPriceValue(output as number) : '—'
  return `${left}/${right} ₽`
}
