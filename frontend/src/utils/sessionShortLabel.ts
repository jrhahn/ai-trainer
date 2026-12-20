import type { TrainingDay } from '../types/domain'
import { PLAN_SPORT_CYCLING, PLAN_SPORT_RUNNING, PLAN_SPORT_STRENGTH, PLAN_SPORT_WALKING, planSport } from './planSport'
import { sessionTypeStyle } from './sessionType'

/** What a session is in one word: "Cycling", "Running", "Strength", "Rest day",
 *  "Intervals". An endurance session is named by its sport, since "Endurance"
 *  says nothing about what the athlete does; every other type names what the
 *  session is for, in any sport (#710). An English key for `t()`. */
export function shortSessionLabel(session: TrainingDay): string {
  if (session.workoutType === 'endurance' || session.workoutType === 'strength') {
    switch (planSport(session)) {
      case PLAN_SPORT_CYCLING:
        return 'Cycling'
      case PLAN_SPORT_RUNNING:
        return 'Running'
      case PLAN_SPORT_STRENGTH:
        return 'Strength'
      case PLAN_SPORT_WALKING:
        return 'Walking'
      default:
        return 'Session'
    }
  }
  return sessionTypeStyle(session.workoutType).label
}
