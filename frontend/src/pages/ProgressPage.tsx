import EfficiencyFactorCard from '../components/EfficiencyFactorCard'
import ProgressionChart from '../components/ProgressionChart'
import { useT } from '../i18n'

/** How the athlete develops over months: the fitness curve and the Efficiency
 *  Factor. Expert mode only (the route in App.tsx). Both sat at the bottom of
 *  the "Calendar & season" dialog, where nobody found them (ai-trainer-ops#400). */
export default function ProgressPage() {
  const t = useT()
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900">{t('Progress')}</h1>
        <p className="text-sm text-gray-500 mt-0.5">{t('How your fitness and your efficiency develop over months')}</p>
      </div>
      <ProgressionChart />
      <EfficiencyFactorCard />
    </div>
  )
}
