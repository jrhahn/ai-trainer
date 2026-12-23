import { useQuery } from '@tanstack/react-query'
import { HeartPulse } from 'lucide-react'
import { format } from 'date-fns'
import { de as germanDates } from 'date-fns/locale'
import { useAuthToken } from '../hooks/useAuthToken'
import { fetchEfficiencyFactor } from '../services/user'
import { EFFICIENCY_FACTOR_QUERY_KEY } from '../queries/keys'
import { formatDecimal, useLanguage, useT } from '../i18n'
import type { EfficiencyFactorResponse } from '../types/api.gen'
import { LineChart } from './charts/LineChart'
import { formatLocalDate, parseLocalDate } from '../utils/workout'

// Power per heartbeat on comparable endurance rides on the road, across weeks
// (ai-trainer-ops#389). Expert mode only: the rules that pick the rides and
// the trend are in backend/domain/efficiency_factor.py; this only shows them.

const DAY_MS = 24 * 60 * 60 * 1000

const VERDICT: Record<EfficiencyFactorResponse['direction'], string | null> = {
  rising: 'Rising: a sign of aerobic progress.',
  falling: 'Clearly falling: take it more carefully for now.',
  steady: 'Steady.',
  insufficient: null,
}

export default function EfficiencyFactorCard() {
  const authToken = useAuthToken()
  const t = useT()
  const language = useLanguage()
  const query = useQuery({
    queryKey: [EFFICIENCY_FACTOR_QUERY_KEY, authToken],
    queryFn: () => fetchEfficiencyFactor(authToken),
    enabled: !!authToken,
  })
  const data = query.data
  // With the year: the axis reaches 12 months back, so both ends can be the same day.
  const axisDate = (time: number) =>
    language === 'de' ? format(time, 'd. MMM yyyy', { locale: germanDates }) : format(time, 'MMM d, yyyy')
  const decimal = (value: number) => formatDecimal(value, 2, language)

  return (
    <section className="bg-white rounded-xl shadow-xs border border-gray-100 p-4">
      <div className="flex items-center gap-2 mb-1">
        <div className="w-8 h-8 rounded-lg bg-rose-50 flex items-center justify-center">
          <HeartPulse size={16} className="text-rose-600" />
        </div>
        <h3 className="text-sm font-bold text-gray-800">{t('Efficiency Factor (EF)')}</h3>
      </div>
      <p className="text-xs text-gray-500 mb-3">
        {t(
          'Normalized power per heartbeat on comparable endurance rides of the last 12 months. Only road rides count, outdoors or virtual. Higher means more power for the same heart rate.',
        )}
      </p>

      {query.isLoading && <p className="text-sm text-gray-400">{t('Loading…')}</p>}
      {query.isError && <p className="text-sm text-red-600">{t('Could not load the Efficiency Factor.')}</p>}

      {data && (
        <div className="space-y-2">
          {data.points.length >= 2 && (
            <LineChart
              data={data.points.map((point) => point.ef)}
              // By date up to today, so weeks without a comparable ride show as
              // a gap (ai-trainer-ops#400): more than one trend window breaks the line.
              timeAxis={{
                times: data.points.map((point) => parseLocalDate(point.date).getTime()),
                end: parseLocalDate(formatLocalDate(new Date())).getTime(),
                breakAfter: data.windowDays * DAY_MS,
                formatTick: axisDate,
              }}
              color="#e11d48"
              height={110}
              yLabel={t('Efficiency Factor per comparable ride')}
              formatValue={decimal}
            />
          )}
          {data.direction === 'insufficient' ? (
            <div>
              <p className="text-sm font-semibold text-gray-700">{t('Not enough comparable rides yet')}</p>
              <p className="text-xs text-gray-500 mt-0.5">
                {t(
                  'The trend appears once the last {days} days and the {days} days before each hold at least {count} comparable rides (now {recent} and {previous}).',
                  {
                    days: data.windowDays,
                    count: data.minRidesPerWindow,
                    recent: data.recentRides,
                    previous: data.previousRides,
                  },
                )}
              </p>
              <p className="text-xs text-gray-500 mt-0.5">
                {t('Mountain bike and gravel rides do not count, nor do rides whose type is unknown.')}
              </p>
            </div>
          ) : (
            <div>
              {data.recentMedian != null && data.previousMedian != null && data.change != null && (
                <p className="text-sm text-gray-700 tabular-nums">
                  {t('Median {recent} over the last {days} days, {previous} in the {days} days before ({change})', {
                    recent: decimal(data.recentMedian),
                    previous: decimal(data.previousMedian),
                    days: data.windowDays,
                    change: `${data.change >= 0 ? '+' : '−'}${formatDecimal(Math.abs(data.change) * 100, 0, language)} %`,
                  })}
                </p>
              )}
              {VERDICT[data.direction] && (
                <p
                  className={`text-sm font-semibold mt-0.5 ${
                    data.direction === 'falling' ? 'text-amber-700' : 'text-gray-800'
                  }`}
                >
                  {t(VERDICT[data.direction] as string)}
                </p>
              )}
            </div>
          )}
          {data.afterIllness && (
            <div className="rounded-lg bg-amber-50 border border-amber-100 p-2.5 text-xs text-amber-800 space-y-1">
              <p>{t('Since your illness your EF has dropped clearly: build back up gently.')}</p>
              {data.healthNote && <p>{data.healthNote}</p>}
            </div>
          )}
          <p className="text-[11px] text-gray-400">
            {t('Heat, fuelling, fatigue, caffeine and wrist-optical heart rate distort EF.')}
          </p>
        </div>
      )}
    </section>
  )
}
