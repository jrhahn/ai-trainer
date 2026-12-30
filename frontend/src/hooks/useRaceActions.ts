import { useAppStore } from '../store/useAppStore'
import type { RaceEvent } from '../store/useAppStore'
import {
  createRaceEvent,
  deleteRaceEventRemote,
  fetchCurrentUser,
  updateRaceEventRemote,
  type RaceEventInput,
} from '../services/user'
import { setProfile } from '../queries/profile'

/** Add, change and delete a race, for every form and offer that does.
 *
 * The server keeps the profile's race in step with the calendar's next one, so
 * the profile is read again after each: the countdown went on counting to a
 * race that had been deleted (ai-trainer-ops#429). The plan follows by itself
 * (`usePlanAutoRebuild`). */
export function useRaceActions() {
  const authToken = useAppStore((s) => s.authToken)
  const addRaceEvent = useAppStore((s) => s.addRaceEvent)
  const updateRaceEvent = useAppStore((s) => s.updateRaceEvent)
  const removeRaceEvent = useAppStore((s) => s.removeRaceEvent)

  const followProfile = (token: string) => {
    fetchCurrentUser(token)
      .then((user) => setProfile(user.profile))
      .catch((err) => {
        // The race is saved; the countdown follows on the next load.
        console.error('[races] Failed to read the profile again:', err)
      })
  }

  /** Change the race `id`, or add one when it is null. */
  const save = async (id: string | null, input: RaceEventInput): Promise<RaceEvent | null> => {
    if (!authToken) return null
    const saved = id ? await updateRaceEventRemote(authToken, id, input) : await createRaceEvent(authToken, input)
    if (id) updateRaceEvent(saved)
    else addRaceEvent(saved)
    followProfile(authToken)
    return saved
  }

  const remove = async (event: RaceEvent): Promise<void> => {
    if (!authToken) return
    await deleteRaceEventRemote(authToken, event.id)
    removeRaceEvent(event.id)
    followProfile(authToken)
  }

  return { save, remove }
}
