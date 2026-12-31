import Modal from './Modal'
import RaceForm from './RaceForm'
import type { RaceEvent } from '../store/useAppStore'
import { useT } from '../i18n'

/**
 * Add a race (ai-trainer-ops#175): from a free day in the calendar, from "+ Add
 * race" beside the chat, or from the chat's offer, which brings the date it
 * read. The race is what the plan is built toward, and the plan rebuilds
 * itself toward it (ai-trainer-ops#206).
 */
export default function AddRaceDialog({
  date = '',
  facts,
  onClose,
  onSaved,
}: {
  /** ISO date to start from, e.g. the one the chat read; the athlete may change it. */
  date?: string
  facts?: Partial<RaceEvent> | null
  onClose: () => void
  onSaved?: (event: RaceEvent) => void
}) {
  const t = useT()

  return (
    <Modal open onClose={onClose} title={t('Add race')}>
      <div className="mx-auto max-w-lg">
        <RaceForm
          date={date}
          facts={facts}
          hint={t('Once you add it, your plan is rebuilt toward this race. Done and logged sessions stay.')}
          onSaved={(event) => {
            onSaved?.(event)
            onClose()
          }}
        />
      </div>
    </Modal>
  )
}
