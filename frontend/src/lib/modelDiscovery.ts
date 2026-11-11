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
 * One consistent 5-category model for discovered models. Every row shows
 * exactly one of these; the picker filter and the checkbox routing use the
 * same mapping.
 * - `text`       — chat without image input;
 * - `multimodal` — chat that accepts image input (vision);
 * - `images`     — image generation;
 * - `videos`     — video generation;
 * - `audio`      — transcription / speech synthesis (STT/TTS);
 * - `other`      — anything else (embeddings, rerank, …).
 */
export type DiscoveryCategory5 = 'text' | 'images' | 'videos' | 'multimodal' | 'audio' | 'other'

/** Picker/filter order of the 5 togglable categories. */
export const DISCOVERY_CATEGORY5_ORDER: DiscoveryCategory5[] = [
  'text',
  'images',
  'videos',
  'multimodal',
  'audio',
]

export function discoveryCategory5(item: DiscoveredModel): DiscoveryCategory5 {
  const category = item.category?.trim().toLowerCase() ?? ''
  if (category === 'images' || category === 'image') {
    return 'images'
  }
  if (category === 'videos' || category === 'video') {
    return 'videos'
  }
  if (
    category === 'transcriptions' ||
    category === 'speech' ||
    category === 'stt' ||
    category === 'tts' ||
    category === 'audio'
  ) {
    return 'audio'
  }
  if (category && category !== 'chat' && category !== 'text') {
    return 'other'
  }
  // Chat / text / unknown category: multimodal when it accepts image input.
  const inputs = defaultList(item.inputs, ['text'])
  return inputs.includes('image') ? 'multimodal' : 'text'
}

/** Translation key of a 5-category label. */
export function discoveryCategory5Key(cat: DiscoveryCategory5): string {
  switch (cat) {
    case 'text':
      return 'providers.form.categoryText'
    case 'images':
      return 'providers.form.categoryImages'
    case 'videos':
      return 'providers.form.categoryVideos'
    case 'multimodal':
      return 'providers.form.categoryMultimodal'
    case 'audio':
      return 'providers.form.categorySpeech'
    default:
      return 'providers.form.categoryOther'
  }
}

/**
 * Where a discovered model's checkbox is routed. Text and multimodal models go
 * to the chat (text) pool, `images`/`videos`/`audio` to their category pools.
 * `null` means the row is not togglable in the profile editor.
 */
export type DiscoveryPool = 'text' | 'images' | 'videos' | 'audio'

export function discoveryPool(cat: DiscoveryCategory5): DiscoveryPool | null {
  switch (cat) {
    case 'text':
    case 'multimodal':
      return 'text'
    case 'images':
      return 'images'
    case 'videos':
      return 'videos'
    case 'audio':
      return 'audio'
    default:
      return null
  }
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

function defaultList(value: string[] | undefined, fallback: string[]): string[] {
  return value && value.length > 0 ? value : fallback
}

/**
 * Round to at most two decimals and strip trailing zeros. */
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
