import { useQuery } from '@tanstack/react-query'
import { useAuthToken } from './useAuthToken'
import { fetchAthletePredictions } from '../services/user'
import { ATHLETE_PREDICTIONS_QUERY_KEY } from '../queries/keys'

/**
 * The athlete's predictions with their results, and whether there is a hit
 * rate to show.
 *
 * One query for the scoreboard, for expert mode's record and for the dashboard
 * that decides whether its "More" has anything in it (ai-trainer-ops#68):
 * react-query shares the key, so asking twice costs one request. The backend
 * gives a hit rate only from 20 checked predictions on (ai-trainer-ops#383).
 */
export function useScoredPredictions() {
  const authToken = useAuthToken()
  const { data } = useQuery({
    queryKey: [ATHLETE_PREDICTIONS_QUERY_KEY, authToken, 'resolved'],
    queryFn: () => fetchAthletePredictions(authToken, { includeResolved: true }),
    enabled: !!authToken,
  })
  const rate = data?.accuracy?.accuracy
  return { data, hasScored: typeof rate === 'number' }
}
