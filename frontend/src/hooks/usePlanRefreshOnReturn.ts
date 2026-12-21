import { useEffect, useState } from 'react'
import { useAppStore } from '../store/useAppStore'
import { planWrites, setPlanAndLogsIfUnchanged } from '../queries/plan'
import { fetchTrainingPlanWithTranslations, fetchWorkoutLogs } from '../services/user'
import { formatLocalDate } from '../utils/workout'

/** How long the app has to be out of sight before coming back loads the plan
 *  again. A glance at another tab does not; a ride, a night or a lunch does. */
export const RETURN_REFRESH_AFTER_MS = 60_000

let running: Promise<void> | null = null
let queued: Promise<void> | null = null

function load(token: string): Promise<void> {
  const before = planWrites()
  return Promise.allSettled([fetchTrainingPlanWithTranslations(token), fetchWorkoutLogs(token)]).then(
    ([plan, logs]) => {
      const store = useAppStore.getState()
      // Signed out, or another account, while the reads ran: theirs is not ours.
      if (store.authToken !== token) return
      const planKept = setPlanAndLogsIfUnchanged(before, {
        plan: plan.status === 'fulfilled' ? plan.value.plan : undefined,
        logs: logs.status === 'fulfilled' ? logs.value : undefined,
      })
      // The texts of a plan that was not kept belong to that older plan.
      if (planKept && plan.status === 'fulfilled') store.mergePlanTranslations(plan.value.translations)
    },
  )
}

/**
 * The plan and the logs from the server, in place of the ones held
 * (ai-trainer-ops#391 U10). No model call: two reads.
 *
 * What a write here stored while the reads ran stays: it is newer than what
 * they brought. A failed read keeps what is held; the next return tries again.
 *
 * A call while a load runs gets one more load after it, shared with every other
 * such call: the running one may have been answered before what the caller
 * waits for, such as an import whose rides the server just matched to the plan.
 */
export function refreshPlanFromServer(token: string): Promise<void> {
  if (!running) {
    running = load(token).finally(() => {
      running = null
    })
    return running
  }
  if (!queued) {
    queued = running.then(() => {
      queued = null
      return refreshPlanFromServer(token)
    })
  }
  return queued
}

/** Whether coming back after `awayMs` out of sight, on `today`, warrants a fresh plan. */
export function returnWantsRefresh(awayMs: number, lastDay: string, today: string): boolean {
  return awayMs >= RETURN_REFRESH_AFTER_MS || today !== lastDay
}

/**
 * The plan changes where this tab does not see it: the nightly adaptation, a ride
 * the provider sent while the app was closed, a change made on another device.
 * The week bar showed the old week until the page was reloaded (review of
 * 2026-12, ai-trainer-ops#391 U10). Coming back to the app after a while, or on
 * a new day, loads the plan again. Mounted once, in the signed-in layout.
 */
export function usePlanRefreshOnReturn(): void {
  const authToken = useAppStore((s) => s.authToken)

  useEffect(() => {
    if (!authToken) return
    let hiddenAt: number | null = document.visibilityState === 'hidden' ? Date.now() : null
    let lastDay = formatLocalDate(new Date())

    const onVisibilityChange = () => {
      if (document.visibilityState === 'hidden') {
        hiddenAt = Date.now()
        return
      }
      const awayMs = hiddenAt === null ? 0 : Date.now() - hiddenAt
      hiddenAt = null
      const today = formatLocalDate(new Date())
      if (!returnWantsRefresh(awayMs, lastDay, today)) return
      lastDay = today
      // The first load is still running and brings the plan anyway.
      if (useAppStore.getState().isLoadingUserData) return
      void refreshPlanFromServer(authToken)
    }

    document.addEventListener('visibilitychange', onVisibilityChange)
    return () => document.removeEventListener('visibilitychange', onVisibilityChange)
  }, [authToken])
}

/**
 * Today's local date, read again whenever the app comes back into sight: a tab
 * left open overnight, or over a Sunday night, shows the new day and the new
 * week, even when the plan itself did not change (ai-trainer-ops#391 U10).
 */
export function useLocalToday(): string {
  const [today, setToday] = useState(() => formatLocalDate(new Date()))

  useEffect(() => {
    const onVisibilityChange = () => {
      if (document.visibilityState === 'visible') setToday(formatLocalDate(new Date()))
    }
    document.addEventListener('visibilitychange', onVisibilityChange)
    return () => document.removeEventListener('visibilitychange', onVisibilityChange)
  }, [])

  return today
}
