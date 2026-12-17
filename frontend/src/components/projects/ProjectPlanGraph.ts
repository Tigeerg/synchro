/** Keep unresolved/cyclic records visible without suggesting a valid execution order. */
export function dependencyLayers<T extends { id: string; dependencies: string[] }>(
  items: T[],
): { layers: T[][]; unresolved: T[] } {
  const layers: T[][] = []
  const placed = new Set<string>()
  let remaining = [...items]
  while (remaining.length > 0) {
    const layer = remaining.filter((item) => item.dependencies.every((id) => placed.has(id)))
    if (layer.length === 0) break
    layers.push(layer)
    layer.forEach((item) => placed.add(item.id))
    remaining = remaining.filter((item) => !placed.has(item.id))
  }
  return { layers, unresolved: remaining }
}
