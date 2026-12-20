import { HeartPulse } from 'lucide-react'
import { useT } from '../../i18n'
import { EMERGENCY_KIND, NOT_A_DOCTOR_KINDS, orderHealthNotes, type Note } from '../../utils/healthNotes'

/**
 * The app's words on a health topic under a coach reply, in a box of their own
 * (ai-trainer-ops#391 U4). They sat in the grey list of app notes as one wall
 * of text, the emergency number in the middle of it. Calm, not alarming: a
 * quiet tint and a heart, the emergency line first and in bold, the
 * not-a-doctor line once at the end. The words are the server's, unchanged.
 */
export default function HealthNotes({ notes }: { notes: readonly Note[] }) {
  const t = useT()
  const shown = orderHealthNotes(notes)
  if (shown.length === 0) return null
  return (
    <section
      data-testid="health-notes"
      aria-label={t('About your health')}
      className="mt-3 rounded-lg border border-sky-200 bg-sky-50 p-3 text-xs text-gray-800"
    >
      <p className="mb-1.5 flex items-center gap-1.5 font-medium text-sky-900">
        <HeartPulse size={14} aria-hidden="true" />
        {t('About your health')}
      </p>
      <ul className="space-y-1.5">
        {shown.map((note, index) => (
          <li
            key={`${note.kind}-${index}`}
            data-note-kind={note.kind}
            className={
              note.kind === EMERGENCY_KIND
                ? 'font-semibold text-gray-900'
                : NOT_A_DOCTOR_KINDS.has(note.kind)
                  ? 'border-t border-sky-200 pt-1.5 text-gray-600'
                  : undefined
            }
          >
            {note.text}
          </li>
        ))}
      </ul>
    </section>
  )
}
