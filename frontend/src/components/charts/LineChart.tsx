import { useT } from '../../i18n'

// ---------------------------------------------------------------------------
// SVG line-chart used by ProgressionChart and EfficiencyFactorCard.
// ---------------------------------------------------------------------------

/** Places the first series by time instead of one step per point
 *  (ai-trainer-ops#400). All times in milliseconds. */
export interface TimeAxis {
  /** When each value of `data` was measured, oldest first. */
  times: number[]
  /** The right end of the axis; the left end is the first point. */
  end: number
  /** The line is interrupted between two points further apart than this. */
  breakAfter: number
  formatTick: (time: number) => string
}

export interface LineChartProps {
  data: number[]
  /** One label per value, three of them shown; unused with a `timeAxis`. */
  labels?: string[]
  timeAxis?: TimeAxis
  color: string
  /** Optional second series rendered as a dashed line */
  data2?: number[]
  color2?: string
  /** Optional third series rendered as a dotted line */
  data3?: number[]
  color3?: string
  height?: number
  yLabel?: string
  /** Draw a horizontal reference line at y=0 (useful for TSB) */
  zeroLine?: boolean
  /** How a grid value is written; whole numbers by default. */
  formatValue?: (value: number) => string
}

// The drawing scales with the card: 6 units are about 11 px on a wide card and
// 5 px on a phone, so there the axis text is larger (ai-trainer-ops#400).
const AXIS_TEXT = 'text-[11px] sm:text-[6px]'

export function LineChart({
  data,
  labels = [],
  timeAxis,
  color,
  data2,
  color2,
  data3,
  color3,
  height = 80,
  yLabel,
  zeroLine = false,
  formatValue = (value) => String(Math.round(value)),
}: LineChartProps) {
  // `t` is the loop's name for a grid fraction below.
  const translate = useT()
  const width = 400
  // Room on the left for the axis values, so the line does not run over them,
  // and below for the dates.
  const padLeft = 28
  const padRight = 8
  const padTop = 8
  const padBottom = 16
  const plotWidth = width - padLeft - padRight
  const plotHeight = height - padTop - padBottom

  const allValues = [
    ...data,
    ...(data2 ?? []),
    ...(data3 ?? []),
  ].filter((v) => isFinite(v))

  if (allValues.length === 0) return null

  const minVal = Math.min(...allValues)
  const maxVal = Math.max(...allValues)
  const range = maxVal - minVal || 1

  const toX = (i: number, total: number) =>
    padLeft + (i / Math.max(total - 1, 1)) * plotWidth
  const toY = (v: number) =>
    padTop + ((maxVal - v) / range) * plotHeight

  const polyline = (values: number[]) =>
    values.map((v, i) => `${toX(i, values.length)},${toY(v)}`).join(' ')

  // The first series as unbroken stretches of points. By time, a break longer
  // than `breakAfter` ends one, so weeks without a point stay empty instead of
  // being bridged by a line.
  const start = timeAxis?.times[0] ?? 0
  const end = timeAxis ? Math.max(timeAxis.end, timeAxis.times[timeAxis.times.length - 1]) : 0
  const timeToX = (time: number) => padLeft + ((time - start) / (end - start || 1)) * plotWidth
  const points = data.map((v, i) => ({
    x: timeAxis ? timeToX(timeAxis.times[i]) : toX(i, data.length),
    y: toY(v),
  }))
  const stretches: (typeof points)[] = []
  points.forEach((point, i) => {
    if (i === 0 || (timeAxis && timeAxis.times[i] - timeAxis.times[i - 1] > timeAxis.breakAfter)) {
      stretches.push([])
    }
    stretches[stretches.length - 1].push(point)
  })

  const zeroY =
    zeroLine && minVal < 0 && maxVal > 0 ? toY(0) : null

  return (
    <div className="w-full overflow-x-auto">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="w-full"
        style={{ minWidth: '240px' }}
        aria-label={yLabel ?? translate('Line chart')}
      >
        {/* Horizontal grid lines */}
        {[0, 0.5, 1].map((t) => {
          const y = padTop + t * plotHeight
          const val = maxVal - t * range
          return (
            <g key={t}>
              <line
                x1={padLeft}
                y1={y}
                x2={width - padRight}
                y2={y}
                stroke="#e5e7eb"
                strokeWidth="0.5"
              />
              <text x={0} y={y} dominantBaseline="middle" className={AXIS_TEXT} fill="#6b7280">
                {formatValue(val)}
              </text>
            </g>
          )
        })}

        {/* Zero reference line (e.g. for TSB) */}
        {zeroY !== null && (
          <line
            x1={padLeft}
            y1={zeroY}
            x2={width - padRight}
            y2={zeroY}
            stroke="#6b7280"
            strokeWidth="0.8"
            strokeDasharray="4 2"
          />
        )}

        {/* Series 1 */}
        {stretches.map((stretch, i) => (
          <polyline
            key={i}
            points={stretch.map(({ x, y }) => `${x},${y}`).join(' ')}
            fill="none"
            stroke={color}
            strokeWidth="1.5"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        ))}
        {points.map(({ x, y }, i) => (
          <circle key={i} cx={x} cy={y} r="2" fill={color} />
        ))}

        {/* Series 2 — dashed */}
        {data2 && color2 && (
          <>
            <polyline
              points={polyline(data2)}
              fill="none"
              stroke={color2}
              strokeWidth="1.5"
              strokeDasharray="3 2"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
            {data2.map((v, i) => (
              <circle key={i} cx={toX(i, data2.length)} cy={toY(v)} r="1.5" fill={color2} />
            ))}
          </>
        )}

        {/* Series 3 — dotted */}
        {data3 && color3 && (
          <>
            <polyline
              points={polyline(data3)}
              fill="none"
              stroke={color3}
              strokeWidth="1.5"
              strokeDasharray="1.5 3"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
            {data3.map((v, i) => (
              <circle key={i} cx={toX(i, data3.length)} cy={toY(v)} r="1.5" fill={color3} />
            ))}
          </>
        )}

        {/* By time: the two ends and the middle of the span, aligned so that a
            date with its year is not cut off at the edge. */}
        {timeAxis &&
          ([
            [start, 'start'],
            [(start + end) / 2, 'middle'],
            [end, 'end'],
          ] as const).map(([time, anchor]) => (
            <text key={anchor} x={timeToX(time)} y={height - 2} className={AXIS_TEXT} fill="#6b7280" textAnchor={anchor}>
              {timeAxis.formatTick(time)}
            </text>
          ))}

        {/* X-axis labels — show first, middle, last */}
        {!timeAxis && [0, Math.floor((labels.length - 1) / 2), labels.length - 1]
          .filter((i, pos, arr) => arr.indexOf(i) === pos && i < labels.length)
          .map((i) => (
            <text
              key={i}
              x={toX(i, labels.length)}
              y={height - 2}
              className={AXIS_TEXT}
              fill="#6b7280"
              // The outer two aligned inwards, or the edge cuts them off.
              textAnchor={i === 0 ? 'start' : i === labels.length - 1 ? 'end' : 'middle'}
            >
              {labels[i]}
            </text>
          ))}
      </svg>
    </div>
  )
}
