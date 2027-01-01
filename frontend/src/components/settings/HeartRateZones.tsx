import { useAuthToken } from '../../hooks/useAuthToken'
import { useSaveStatus } from '../../hooks/useSaveStatus'
import { setProfile, useProfile } from '../../queries/profile'
import { fetchCurrentUser, removeStateRemote } from '../../services/user'
import { useT } from '../../i18n'
import SaveStatus from '../SaveStatus'
import { button } from '../ui'

const ROUGH = 'Rough: fixed shares of your maximum heart rate. On easy rides, go by feel: you can still talk.'

/** Why the rides give no zones yet, by the server's reason. */
const WHY: Record<string, string> = {
  scatter: 'Your rides do not agree: at the same power your heart rate was far apart.',
  above_max: 'On two rides or more your heart rate went clearly above the maximum you entered. Please check it.',
  implausible: 'The heart rate on your rides does not fit your FTP and your maximum heart rate. Please check both.',
}

/** The athlete's own figures hold the app back. The chip in the chat that undoes
 *  it sits under an old reply, and there is none when the figures were read from
 *  earlier messages, so it can be undone here too. */
function OwnFigures() {
  const t = useT()
  const authToken = useAuthToken()
  const status = useSaveStatus()

  const setTargetsAgain = () =>
    status.run(async () => {
      if (!authToken) return
      try {
        await removeStateRemote(authToken, 'own-heart-rate')
        setProfile((await fetchCurrentUser(authToken)).profile)
      } catch {
        throw new Error('That did not work. Please try again.')
      }
    })

  return (
    <div className="mt-3">
      <p className="text-sm text-gray-700">
        {t('You gave the coach heart rates of your own. They come first, and the app sets none in your plan.')}{' '}
        {t('If that is wrong or no longer applies, the app can set heart-rate targets from these zones again, from the next plan update on.')}
      </p>
      <button
        type="button"
        className={`mt-2 ${button}`}
        disabled={status.state === 'saving'}
        onClick={() => void setTargetsAgain()}
      >
        {t('Let the app set heart-rate targets again')}
      </button>
      <SaveStatus state={status.state} />
    </div>
  )
}

/** Settings → Profile: the zones the coach and the plan use on rides, and where
 *  they come from (ai-trainer-ops#449). Nothing without zones. */
export default function HeartRateZones() {
  const t = useT()
  const own = useProfile()?.heartRateZones
  if (!own) return null
  const why =
    own.reason === 'few_rides'
      ? t(
          'For zones from your own rides the app needs {needed} steady road rides of 45 minutes or more, with power and heart rate, over at least two weeks. It has {count}.',
          { needed: own.ridesNeeded, count: own.rides },
        )
      : own.reason && t(WHY[own.reason])

  return (
    <div className="mb-4" data-testid="heart-rate-zones">
      <h4 className="text-sm font-semibold text-gray-900">{t('Your heart-rate zones on the bike')}</h4>
      <ul className="mt-1 text-sm text-gray-700">
        {own.zones.map((zone, i) => (
          <li key={i} className="flex gap-3">
            <span className="w-16 text-gray-500">{t('Zone {n}', { n: i + 1 })}</span>
            <span>
              {i === 0
                ? t('below {n} bpm', { n: zone.high })
                : t('{low}–{high} bpm', { low: zone.low, high: zone.high })}
            </span>
          </li>
        ))}
      </ul>
      <p className="mt-1 text-sm text-gray-500">
        {own.source === 'rides'
          ? `${t('From {count} of your own rides with power and heart rate.', { count: own.rides })} ${
              own.zones.length > 2
                ? t('The upper zones are worked out towards your maximum heart rate.')
                : t('With your maximum heart rate the app can work out the upper zones too.')
            }`
          : `${t(ROUGH)} ${why ?? ''}`}
      </p>
      {own.ownStated && <OwnFigures />}
    </div>
  )
}
