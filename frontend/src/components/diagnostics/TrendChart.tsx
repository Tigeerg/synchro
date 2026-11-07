import type { DiagnosticsSample } from '../../api/types'
import {
  buildPolyline,
  formatValueLabel,
  resolveDomain,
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
  ariaLabel: string
  /** Short x-axis label at the left edge (start of the period). */
  xStart: string
  /** Short x-axis label at the right edge (end of the period). */
  xEnd: string
}

const VIEW_W = 100
const VIEW_H = 100

/** A controls-free SVG sparkline with a y-axis gutter and time labels. */
export function TrendChart({
  samples,
  lines,
  domain,
  ariaLabel,
  xStart,
  xEnd,
}: TrendChartProps): JSX.Element {
  const maxVal = resolveDomain(lines, samples, domain)
  const yMaxLabel = formatValueLabel(maxVal, domain)
  const gridYs = [0.5, 1].map((fraction) => VIEW_H * fraction)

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
        <div className="min-w-0 flex-1">
          <svg
            viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
            preserveAspectRatio="none"
            className="block h-28 w-full"
          >
            <title>{ariaLabel}</title>
            {gridYs.map((y) => (
              <line
                key={y}
                x1={0}
                y1={y}
                x2={VIEW_W}
                y2={y}
                stroke="rgba(255,255,255,0.08)"
                strokeWidth={1}
                vectorEffect="non-scaling-stroke"
              />
            ))}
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
          </svg>
          <div
            aria-hidden="true"
            className="mt-1 flex items-center justify-between text-[10px] leading-none text-slate-500"
          >
            <span>{xStart}</span>
            <span>{xEnd}</span>
          </div>
        </div>
      </div>
    </div>
  )
}