import type { ImageModel } from '../api/types'

/**
 * Catalog ordering for the chat image-model picker: cheapest first, unpriced
 * (price_rub === null) last, ties broken by name. The backend already sorts the
 * list, but sorting again here keeps the UI correct if the ordering ever drifts.
 */
export function sortImageModelsByPrice<T extends Pick<ImageModel, 'id' | 'name' | 'price_rub'>>(
  items: T[],
): T[] {
  return [...items].sort((left, right) => {
    if (left.price_rub === null && right.price_rub === null) {
      return compareByName(left.name, right.name)
    }
    if (left.price_rub === null) {
      return 1
    }
    if (right.price_rub === null) {
      return -1
    }
    if (left.price_rub !== right.price_rub) {
      return left.price_rub - right.price_rub
    }
    return compareByName(left.name, right.name)
  })
}

function compareByName(left: string, right: string): number {
  return left.localeCompare(right)
}

/**
 * Render the per-image RUB price for a picker row, e.g. `0,40 ₽/img`.
 * Returns null when there is no price so the caller simply omits the suffix.
 */
export function formatImageModelPrice(price: number | null): string | null {
  if (typeof price !== 'number' || !Number.isFinite(price)) {
    return null
  }
  const rounded = Math.round(price * 100) / 100
  // Russian decimal comma, fixed to two places to match the catalog display.
  return `${rounded.toFixed(2).replace('.', ',')} ₽/img`
}
