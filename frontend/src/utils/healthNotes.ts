import type { ChatMessage } from '../types/domain'

export type Note = NonNullable<ChatMessage['notes']>[number]

/** The emergency line: call 112 (backend ``red_flags.EMERGENCY``). */
export const EMERGENCY_KIND = 'red_flag_emergency'

/** The coach is no doctor (backend ``medical_line.NOT_A_DOCTOR``), one kind per topic. */
export const NOT_A_DOCTOR_KINDS = new Set(['not_a_doctor_illness', 'not_a_doctor_warning', 'not_a_doctor_injury'])

/** The app's fixed words on health, in the order the box shows them
 *  (backend ``reply_notes``): the emergency line, the warning sign, then the
 *  rest, and the not-a-doctor line last. */
export const HEALTH_ORDER = [
  EMERGENCY_KIND,
  'red_flag',
  'fever_return_signs',
  'mono_doctor',
  'medication_doctor',
  'condition_doctor',
  'fatigue_doctor',
  'injury_physio',
]

export function isHealthNote(note: Note): boolean {
  return HEALTH_ORDER.includes(note.kind) || NOT_A_DOCTOR_KINDS.has(note.kind)
}

/** The emergency sentence a warning sign's note carried inside it before it
 *  became a note of its own (backend ``red_flags``, ai-trainer-ops#391 U4). */
const LEGACY_EMERGENCY = ['Bei akuten Beschwerden ruf den Notruf 112.', 'If it is acute, call 112.']

/** A reply stored before the emergency line was a note of its own: the line
 *  out of the warning sign's note and in front of it, in the same words. */
function withEmergencyLine(notes: readonly Note[]): readonly Note[] {
  if (notes.some((note) => note.kind === EMERGENCY_KIND)) return notes
  return notes.flatMap((note) => {
    const sentence = note.kind === 'red_flag' && LEGACY_EMERGENCY.find((line) => note.text.includes(line))
    if (!sentence) return [note]
    const rest = note.text.replace(sentence, '').replace(/\s{2,}/g, ' ').trim()
    return [{ kind: EMERGENCY_KIND, text: sentence }, { ...note, text: rest }]
  })
}

/** The health notes of a reply, ordered: the emergency line first, the
 *  not-a-doctor line once and last, however many topics asked for it. */
export function orderHealthNotes(given: readonly Note[]): Note[] {
  const notes = withEmergencyLine(given)
  const ordered = notes
    .filter((note) => HEALTH_ORDER.includes(note.kind))
    .sort((a, b) => HEALTH_ORDER.indexOf(a.kind) - HEALTH_ORDER.indexOf(b.kind))
  const notADoctor = notes.find((note) => NOT_A_DOCTOR_KINDS.has(note.kind))
  return notADoctor ? [...ordered, notADoctor] : ordered
}
