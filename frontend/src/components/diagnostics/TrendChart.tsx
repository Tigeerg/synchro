import { useMemo, useRef, useState } from 'react'
import type { PointerEvent as ReactPointerEvent } from 'react'
import type { DiagnosticsSample } from '../../api/types'
import { cn } from '../../lib/cn'
import {
  buildPolyline,
  chartX,
  chartY,
  formatChartAxisTime,
  formatTooltipTime,
  formatValueLabel,
  nearestIndexFromFraction,
  resolveDomain,
  selectTickIndices,
  targetTicksForHours,
  type ChartDomain,
} from '../../lib/diagnosticsChart'

/** One drawn line of a trend chart. */
export interface TrendLine {
  key: string
  color: string
  getValue: (s: DiagnosticsSample) => number
}

interface TrendChartProps {
  samples: readonly DiagnosticsSample[]
  lines: readonly TrendLine[]
  domain: ChartDomain
  /** Optional vertical maximum; when omitted the domain is derived from the data. */
  domainMax?: number
  /** History period in hours, used to pick the axis/tooltip time format. */
  periodHours: number
  ariaLabel: string
}

const VIEW_W = 100
const VIEW_H = 100

/** A controls-free SVG trend chart with hover/touch crosshair and sparse axis ticks. */
export function TrendChart({
  samples,
  lines,
  domain,
  domainMax,
  periodHours,
  ariaLabel,
}: TrendChartProps): JSX.Element {
  const [activeIndex, setActiveIndex] = useState<number | null>(null)
  const svgRef = useRef<SVGSVGElement>(null)

  const count = samples.length
  const maxVal = domainMax ?? resolveDomain(lines, samples, domain)
  const yMaxLabel = formatValueLabel(maxVal, domain)
  const tickIndices = useMemo(
    () => (count > 0 ? selectTickIndices(count, targetTicksForHours(periodHours)) : []),
    [count, periodHours],
  )
  const hundredLineTop =
    domain === 'percent' ? (1 - 100 / maxVal) * 100 : null

  function indexFromEvent(event: ReactPointerEvent): number | null {
    const node = svgRef.current
    if (!node || count === 0) {
      return null
    }
    const rect = node.getBoundingClientRect()
    if (rect.width <= 0) {
      return null
    }
    return nearestIndexFromFraction((event.clientX - rect.left) / rect.width, count)
  }

  function handleMove(event: ReactPointerEvent<SVGSVGElement>): void {
    setActiveIndex(indexFromEvent(event))
  }

  function handleClear(): void {
    setActiveIndex(null)
  }

  const activeSample = activeIndex != null ? samples[activeIndex] : null
  const activeLeftPct = activeIndex != null && count > 1 ? (activeIndex / (count - 1)) * 100 : 0
  const activeX = activeIndex != null ? chartX(activeIndex, count, VIEW_W) : 0
  const tooltipTime = activeSample ? formatTooltipTime(activeSample.t, periodHours) : ''

  return (
    <div role="img" aria-label={ariaLabel}>
      <div className="flex gap-2">
        <div
          aria-hidden="true"
          className="flex w-9 shrink-0 flex-col items-end justify-between pb-1 pt-0.5 text-[10px] leading-none text-slate-500"
        >
          <span>{yMaxLabel}</span>
          <span>0</span>
        </div>

        <div className="relative min-w-0 flex-1">
          <svg
            ref={svgRef}
            viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
            preserveAspectRatio="none"
            className="block h-28 w-full cursor-crosshair touch-none"
            onPointerMove={handleMove}
            onPointerDown={handleMove}
            onPointerUp={handleClear}
            onPointerLeave={handleClear}
            onPointerCancel={handleClear}
          >
            <title>{ariaLabel}</title>
            {[0.5, 1].map((fraction) => (
              <line
                key={fraction}
                x1={0}
                y1={VIEW_H * fraction}
                x2={VIEW_W}
                y2={VIEW_H * fraction}
                stroke="rgba(255,255,255,0.08)"
                strokeWidth={1}
                vectorEffect="non-scaling-stroke"
              />
            ))}

            {domain === 'percent' && (
              <g>
                <line
                  x1={0}
                  y1={chartY(100, maxVal, VIEW_H)}
                  x2={VIEW_W}
                  y2={chartY(100, maxVal, VIEW_H)}
                  stroke="rgba(255,255,255,0.35)"
                  strokeWidth={1}
                  strokeDasharray="3 3"
                  vectorEffect="non-scaling-stroke"
                />
              </g>
            )}

            {lines.map((line) => (
              <polyline
                key={line.key}
                points={buildPolyline(samples, line.getValue, VIEW_W, VIEW_H, maxVal)}
                fill="none"
                stroke={line.color}
                strokeWidth={1.6}
                strokeLinejoin="round"
                strokeLinecap="round"
                vectorEffect="non-scaling-stroke"
              />
            ))}

            {activeIndex != null && count > 1 ? (
              <line
                x1={activeX}
                y1={0}
                x2={activeX}
                y2={VIEW_H}
                stroke="rgba(255,255,255,0.55)"
                strokeWidth={1}
                vectorEffect="non-scaling-stroke"
                pointerEvents="none"
              />
            ) : null}

            {activeSample
              ? lines.map((line) => (
                  <circle
                    key={`dot-${line.key}`}
                    cx={chartX(activeIndex as number, count, VIEW_W)}
                    cy={chartY(line.getValue(activeSample), maxVal, VIEW_H)}
                    r={1.8}
                    fill={line.color}
                    stroke="rgba(2,6,15,0.9)"
                    strokeWidth={0.6}
                    pointerEvents="none"
                  />
                ))
              : null}
          </svg>

          {hundredLineTop != null ? (
            <span
              aria-hidden="true"
              className="absolute left-0 -translate-y-1/2 text-[10px] leading-none text-slate-500"
              style={{ top: `${hundredLineTop}%` }}
            >
              100%
            </span>
          ) : null}

          {activeSample ? (
            <div
              role="tooltip"
              className={cn(
                'pointer-events-none absolute top-0 z-10 whitespace-nowrap rounded-lg border border-white/[0.14] bg-ink-950/95 px-2 py-1 shadow-lg',
                activeLeftPct <= 15
                  ? 'left-0'
                  : activeLeftPct >= 85
                    ? 'right-0'
                    : '-translate-x-1/2',
              )}
              style={{ left: activeLeftPct > 15 && activeLeftPct < 85 ? `${activeLeftPct}%` : undefined }}
            >
              <p className="text-[11px] font-semibold text-slate-100">{tooltipTime}</p>
              {lines.map((line) => (
                <p key={line.key} className="flex items-center gap-1.5 text-[11px] text-slate-200">
                  <span aria-hidden="true" className="h-2 w-2 shrink-0 rounded-full" style={{ background: line.color }} />
                  <span className="tabular-nums">{formatValueLabel(line.getValue(activeSample), domain)}</span>
                </p>
              ))}
            </div>
          ) : null}
        </div>
      </div>

      {tickIndices.length > 0 ? (
        <div
          aria-hidden="true"
          className="mt-1 flex items-center justify-between text-[10px] leading-none text-slate-500"
        >
          {tickIndices.map((index) => (
            <span key={index} className="tabular-nums">
              {formatChartAxisTime(samples[index]?.t ?? '', periodHours)}
            </span>
          ))}
        </div>
      ) : null}
    </div>
  )
}