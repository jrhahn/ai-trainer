import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Trash2 } from 'lucide-react'
import Modal from './Modal'
import RaceForm from './RaceForm'
import { useAppStore } from '../store/useAppStore'
import { usePlan } from '../queries/plan'
import type { RaceEvent } from '../store/useAppStore'
import { useRaceActions } from '../hooks/useRaceActions'
import { sessionKey, sessionLabel, sessionSlot, sessionsForDate } from '../utils/planSessions'
import { raceTitle } from '../utils/raceEvent'
import { parseLocalDate } from '../utils/workout'
import { localeTag, useLanguage, useT } from '../i18n'
import { chip, deleteButton, note } from './ui'

/** A day's races in the calendar, open for a change or to be deleted, and the
 *  links to the day's sessions (ai-trainer-ops#274, #429). */
export default function RaceEventEditor({
  date,
  onClose,
  onSaved,
}: {
  date: string
  onClose: () => void
  /** After a save, with the day the race is on: the calendar shows its month. */
  onSaved: (date: string) => void
}) {
  const navigate = useNavigate()
  const t = useT()
  const language = useLanguage()
  const plan = usePlan()
  const allRaces = useAppStore((s) => s.raceEvents)
  const { remove } = useRaceActions()
  const races = allRaces.filter((event) => event.date === date)
  const [chosenId, setChosenId] = useState<string | null>(null)
  const chosen = races.find((event) => event.id === chosenId) ?? races[0]
  const [removing, setRemoving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const sessions = sessionsForDate(plan, date)

  const removeRace = async (event: RaceEvent) => {
    if (!window.confirm(t('Delete this race? Your plan is rebuilt without it.'))) return
    setRemoving(true)
    setError(null)
    try {
      await remove(event.id)
      if (races.length <= 1) onClose()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not remove race event')
    } finally {
      setRemoving(false)
    }
  }

  return (
    <Modal
      open
      onClose={onClose}
      title={t('Race on {date}', {
        date: parseLocalDate(date).toLocaleDateString(localeTag(language), {
          day: 'numeric',
          month: 'long',
          year: 'numeric',
        }),
      })}
    >
      <div className="mx-auto max-w-lg space-y-4">
        {/* One link per planned session, so the evening ride is reachable
            from the calendar and not just the morning one (#496). */}
        {sessions.map((session) => {
          const label = sessionLabel(session, sessions.length)
          const slot = sessionSlot(session)
          return (
            <button
              key={sessionKey(session)}
              type="button"
              onClick={() =>
                navigate(slot > 0 ? `/workout/${session.date}?slot=${slot}` : `/workout/${session.date}`)
              }
              className="block min-h-10 text-sm font-medium text-amber-700 hover:text-amber-800"
            >
              {label ? t('Open {label} planned workout', { label }) : t('Open planned workout')}
            </button>
          )
        })}
        {races.length > 1 && (
          <div className="flex flex-wrap gap-2">
            {races.map((event) => (
              <button
                key={event.id}
                type="button"
                aria-pressed={event.id === chosen?.id}
                onClick={() => setChosenId(event.id)}
                className={chip(event.id === chosen?.id)}
              >
                {raceTitle(event, t, language)}
              </button>
            ))}
          </div>
        )}
        {chosen && (
          <>
            <RaceForm
              key={chosen.id}
              event={chosen}
              hint={t('Your plan follows the change. Done and logged sessions stay.')}
              onSaved={(event) => {
                onSaved(event.date)
                onClose()
              }}
            />
            <div className="space-y-2 border-t border-gray-100 pt-3">
              <button
                type="button"
                onClick={() => void removeRace(chosen)}
                disabled={removing}
                className={deleteButton}
              >
                <Trash2 size={14} aria-hidden="true" />
                {t('Delete race')}
              </button>
              {error && (
                <p role="alert" className={note(false)}>
                  {t(error)}
                </p>
              )}
            </div>
          </>
        )}
      </div>
    </Modal>
  )
}
