import type { CatalogModel } from '../api/types'

/** Round to at most two decimals, Russian decimal comma, strip trailing zeros. */
function formatPriceValue(value: number): string {
  const rounded = Math.round(value * 100) / 100
  return rounded.toFixed(2).replace('.', ',').replace(/,?0+$/, '')
}

/**
 * Render a catalog model's price as a short `from–to unit` label (Step 2.6.11).
 * A single bound shows just that bound; missing unit is omitted. Returns null
 * when the model carries no price so the caller can drop the suffix.
 */
export function formatCatalogModelPrice(model: CatalogModel): string | null {
  const { price_from, price_to, price_unit } = model
  const hasFrom = typeof price_from === 'number' && Number.isFinite(price_from)
  const hasTo = typeof price_to === 'number' && Number.isFinite(price_to)
  if (!hasFrom && !hasTo) {
    return null
  }
  const unit = price_unit ? ` ${price_unit}` : ''
  if (hasFrom && hasTo) {
    return `${formatPriceValue(price_from as number)}–${formatPriceValue(price_to as number)}${unit}`
  }
  const value = hasFrom ? (price_from as number) : (price_to as number)
  return `${formatPriceValue(value)}${unit}`
}
