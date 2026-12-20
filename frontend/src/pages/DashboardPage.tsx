import { lazy, Suspense, useEffect, useState } from 'react'
import { subDays } from 'date-fns'
import { localeTag, useLanguage, useT } from '../i18n'
import { note } from '../components/ui'
import { useShallow } from 'zustand/shallow'
import { useAppStore } from '../store/useAppStore'
import { useProfile } from '../queries/profile'
import { usePlan } from '../queries/plan'
import type { RideMetricPoint, TrainingDay } from '../store/useAppStore'
import AIChat from '../components/AIChat'
import PlanChangesPanel from '../components/PlanChangesPanel'
import TrainingCalendar from '../components/TrainingCalendar'
import AthletePerformanceModelCard from '../components/AthletePerformanceModelCard'
import ActivityAnalysisProgress from '../components/ActivityAnalysisProgress'
import ActivityFeedCard from '../components/chat/ActivityFeedCard'
import TodayBar from '../components/TodayBar'
import DayBoardWhy from '../components/DayBoardWhy'
import SummaryMessage from '../components/chat/SummaryMessage'
import { sessionsForDate } from '../utils/planSessions'
import { loggedSessionKeys, nextUnfinishedSession } from '../utils/sessionCompletion'
import { dedupeRideMetricsByActivity, rideActivityKey } from '../utils/rideDedupe'
import { rideFeedTimestamp } from '../utils/rideFeedTime'
import type { FeedActivity } from '../utils/coachTimeline'
import SeasonCountdown from '../components/SeasonCountdown'
import ColdStartNote from '../components/ColdStartNote'
import PlanRebuildNotice from '../components/PlanRebuildNotice'
import SeasonPlan from '../components/SeasonPlan'
import Modal from '../components/Modal'
import LogSessionDialog, { type EditedActivity } from '../components/LogSessionDialog'
import { useEnteredActivityActions } from '../hooks/useEnteredActivityActions'
import AddRaceDialog from '../components/AddRaceDialog'
import { useLogPlannedSession } from '../hooks/useLogPlannedSession'
import { useStravaSync } from '../hooks/useStravaSync'
import { useTrainingSummary } from '../hooks/useTrainingSummary'
import PredictionScoreboard from '../components/PredictionScoreboard'
import EfficiencyFactorCard from '../components/EfficiencyFactorCard'
import { useScoredPredictions } from '../hooks/useScoredPredictions'
import { formatLocalDate, parseLocalDate } from '../utils/workout'
import { accountKey, readLocal, writeLocal } from '../lib/storage'

// Expert mode only, so most athletes never need its code (ai-trainer-ops#275).
const ProgressionChart = lazy(() => import('../components/ProgressionChart'))

// Per account (ai-trainer-ops#269): two friends on one browser shared it, and
// the second saw "new" badges from the first one's last login.
const PREV_LOGIN_KEY = 'ai_trainer_previous_login'

export default function DashboardPage() {
  const t = useT()
  const language = useLanguage()
  const { hasScored: hasScoredPredictions } = useScoredPredictions()
  const trainingPlan = usePlan()
  const userProfile = useProfile()
  const { authToken, isExpertMode, rideMetricsHistory, riderAssessment } = useAppStore(
    useShallow((s) => ({
      authToken: s.authToken,
      isExpertMode: s.isExpertMode,
      rideMetricsHistory: s.rideMetricsHistory,
      riderAssessment: s.riderAssessment,
    }))
  )

  const [calendarOpen, setCalendarOpen] = useState(false)
  const [addActivityOpen, setAddActivityOpen] = useState(false)
  const [addRaceOpen, setAddRaceOpen] = useState(false)
  const [editingActivity, setEditingActivity] = useState<EditedActivity | null>(null)
  // The session being logged from the card, if any (ai-trainer-ops#52).
  const [loggingSession, setLoggingSession] = useState<TrainingDay | null>(null)
  const { logSession } = useLogPlannedSession()
  // Which day the hero is showing.  Owned here rather than in the strip because
  // the hero is the thing that renders it, and the two are siblings (#634).
  // Lazy, not `today`: that is declared further down this component.
  const [selectedDate, setSelectedDate] = useState(() => formatLocalDate(new Date()))

  // The last login, read once per account while rendering; the effect then
  // stamps this one. No state set in the effect (ai-trainer-ops#286).
  const account = userProfile?.email ?? ''
  const [lastLogin, setLastLogin] = useState<{ account: string; date: string | null } | null>(null)
  if (account && lastLogin?.account !== account) {
    const stored = readLocal(accountKey(PREV_LOGIN_KEY, account))
    setLastLogin({ account, date: stored ? formatLocalDate(new Date(stored)) : null })
  }
  const prevLoginDate = lastLogin?.account === account ? lastLogin.date : null
  useEffect(() => {
    if (account) writeLocal(accountKey(PREV_LOGIN_KEY, account), new Date().toISOString())
  }, [account])

  // keep sync running so analysis status updates remain active
  const { analysisStatus, analysisError } = useStravaSync()

  const firstName = userProfile?.name?.trim().split(/\s+/)[0] ?? ''

  const greeting = () => {
    const hour = new Date().getHours()
    if (hour < 12) return 'Good morning'
    if (hour < 17) return 'Good afternoon'
    return 'Good evening'
  }

  const today = formatLocalDate(new Date())

  const consumedTokens = userProfile?.consumedTokens ?? 0

  // Calendar days back from `today`, so render reads the clock once
  // (ai-trainer-ops#286).
  const threeDaysAgo = formatLocalDate(subDays(parseLocalDate(today), 3))
  const sevenDaysAgo = formatLocalDate(subDays(parseLocalDate(today), 7))

  // Extend the window to 7 days if there are new (since last login) activities
  // that fall between 3 and 7 days ago
  const hasNewBeyond3Days =
    prevLoginDate !== null &&
    rideMetricsHistory.some(
      (r) =>
        r.activityDate >= sevenDaysAgo &&
        r.activityDate < threeDaysAgo &&
        r.activityDate >= prevLoginDate!
    )
  const recentWindow = hasNewBeyond3Days ? sevenDaysAgo : threeDaysAgo

  const recentRides = dedupeRideMetricsByActivity(rideMetricsHistory
    .filter((r) => r.activityDate >= recentWindow && r.activityDate <= today)
    .sort((a, b) => {
      const dateOrder = b.activityDate.localeCompare(a.activityDate)
      if (dateOrder !== 0) return dateOrder
      const startOrder = (b.activityStartDatetime ?? '').localeCompare(a.activityStartDatetime ?? '')
      if (startOrder !== 0) return startOrder
      return b.stravaActivityId - a.stravaActivityId
    }))

  const isNew = (r: RideMetricPoint): boolean => {
    if (!prevLoginDate) return false
    return r.activityDate >= prevLoginDate
  }
  // Every session on the selected date, not `plan.find(d => d.date === …)` —
  // that keeps only one, which is the two-a-day bug #496 fixed and the redesign
  // reintroduced (#645).
  const selectedSessions = sessionsForDate(trainingPlan, selectedDate)
  const selectedDoneKeys = loggedSessionKeys(selectedSessions, recentRides, selectedDate)
  // The coach gets the next session still to be ridden, so a two-a-day stops
  // handing it the morning session all afternoon.
  const coachContextWorkout = nextUnfinishedSession(
    sessionsForDate(trainingPlan, today),
    loggedSessionKeys(sessionsForDate(trainingPlan, today), recentRides, today)
  )

  const latestRecentRide = recentRides[0] ?? null

  // Edit and delete of an entered activity, shared with the day page (#207).
  const enteredActions = useEnteredActivityActions()
  const editEnteredActivity = async (ride: RideMetricPoint) => {
    const edited = await enteredActions.open(ride)
    if (edited) setEditingActivity(edited)
  }
  const removeEnteredActivity = async (ride: RideMetricPoint) => {
    await enteredActions.remove(ride)
  }

  const summaryLoading = useTrainingSummary(latestRecentRide)

  // A ride the coach needs an answer about stays right above the input, with the
  // coach's open question (ai-trainer-ops#68, #351).
  // A ride stays there for the rest of the visit once it was there: answering it
  // must not move the row, or the question's own "thanks" would unmount with
  // it before the athlete sees it. Kept in state and grown while rendering, not
  // in a ref read during render (ai-trainer-ops#286).
  const [keysAwaitingAnswer, setKeysAwaitingAnswer] = useState<ReadonlySet<string>>(() => new Set())
  const questionOpen = (ride: RideMetricPoint) =>
    ride.planMatchStatus === 'ambiguous' || Boolean(ride.purposeQuestionOpen)
  const newlyAwaiting = recentRides
    .filter(questionOpen)
    .map(rideActivityKey)
    .filter((key) => !keysAwaitingAnswer.has(key))
  if (newlyAwaiting.length > 0) setKeysAwaitingAnswer(new Set([...keysAwaitingAnswer, ...newlyAwaiting]))
  const needsAnswer = (ride: RideMetricPoint) => {
    const key = rideActivityKey(ride)
    return keysAwaitingAnswer.has(key) || newlyAwaiting.includes(key)
  }
  // Every recent activity is an item in the coach feed, its feedback on the
  // card (owner, 2026-12-03, ai-trainer-ops#351); one waiting for an answer
  // stands with the coach's open question above the input.
  const feedActivity = (ride: RideMetricPoint): FeedActivity => ({
    id: `activity-${rideActivityKey(ride)}`,
    timestamp: rideFeedTimestamp(ride),
    node: (
      <ActivityFeedCard
        ride={ride}
        isNew={isNew(ride)}
        awaitsAnswer={questionOpen(ride)}
        onEdit={editEnteredActivity}
        onRemove={removeEnteredActivity}
      />
    ),
  })
  // The training summary is the coach's word on the newest ride, so it follows
  // that ride in the feed; with no ride it is the oldest entry (owner,
  // 2026-12-03, ai-trainer-ops#352).
  const newestRideEnd = rideMetricsHistory.map(rideFeedTimestamp).sort().at(-1)
  const summaryEntry: FeedActivity = {
    id: 'training-summary',
    timestamp: newestRideEnd ? new Date(Date.parse(newestRideEnd) + 1000).toISOString() : '',
    node: <SummaryMessage summaryLoading={summaryLoading} />,
  }
  // Only when there is something to say: an empty entry would still take a gap.
  const hasSummary =
    summaryLoading || Boolean(riderAssessment?.loginSummary) || Boolean(riderAssessment?.trainingStatusLabel)
  const feedActivities = [
    ...recentRides.filter((ride) => !needsAnswer(ride)).map(feedActivity),
    ...(hasSummary ? [summaryEntry] : []),
  ]
  const feedActivitiesAwaitingAnswer = recentRides.filter(needsAnswer).map(feedActivity)

  // One column, the chat is the page: today's session in a slim bar on top, the
  // feed with the activities and the coach's words under it, the input at the
  // bottom; the calendar and the season one tap away (owner, 2026-12-03,
  // ai-trainer-ops#350, #353). The height is the screen's less the layout's
  // padding (and the phone's top bar), so the input stays in view.
  return (
    <div className="mx-auto flex h-[calc(100dvh-5.5rem)] min-h-[32rem] w-full max-w-3xl flex-col gap-3 md:h-[calc(100dvh-4rem)]">
      {/* Named for a screen reader; on screen the bar and the coach speak. */}
      {/* No name means no comma: "Good morning!", not "Good morning, !" (ai-trainer-ops#40). */}
      <h1 className="sr-only">{firstName ? `${t(greeting())}, ${firstName}!` : `${t(greeting())}!`}</h1>

      {/* A failed sync was silent: the rides just never came (ai-trainer-ops#95). */}
      {analysisStatus === 'error' && analysisError && (
        <p role="alert" className={note(false)}>
          {/* syncErrorMessage builds one of four fixed sentences (ai-trainer-ops#121). */}
          {t(analysisError)}
        </p>
      )}
      {/* The app rebuilt the plan by itself, and says why (#158, #206). */}
      <PlanRebuildNotice />
      {/* A running history import is news while it runs, so it stays in view. */}
      <ActivityAnalysisProgress />

      <TodayBar
        plan={trainingPlan}
        selectedDate={selectedDate}
        onSelect={setSelectedDate}
        selectedSessions={selectedSessions}
        doneKeys={selectedDoneKeys}
        onLog={setLoggingSession}
        onOpenOverview={() => setCalendarOpen(true)}
      />

      {/* The chat has no title on screen, so this `<h2>` is the region's one
          landmark for a screen reader (ai-trainer-ops#51.6). */}
      <h2 className="sr-only">{t('Coach Timeline')}</h2>
      <AIChat
        contextWorkout={coachContextWorkout}
        activities={feedActivities}
        activitiesAwaitingAnswer={feedActivitiesAwaitingAnswer}
        onAddActivity={() => setAddActivityOpen(true)}
        onAddRace={() => setAddRaceOpen(true)}
        // What a plan without rides rests on, and the way to give the coach the
        // history, at the start of the conversation (ai-trainer-ops#89, #353).
        feedStart={<ColdStartNote />}
        bare
        className="min-h-0 flex-1"
      />

      {addRaceOpen && <AddRaceDialog onClose={() => setAddRaceOpen(false)} />}
      {loggingSession && (
        /* The same form as "Add activity", with this session as the answer to
           "which planned session was it?" (ai-trainer-ops#171). A failed save
           keeps the form, with the error and the save again (#127). */
        <LogSessionDialog
          key={`${loggingSession.date}#${loggingSession.slot ?? 0}`}
          open
          session={loggingSession}
          onLogPlanned={logSession}
          onClose={() => setLoggingSession(null)}
        />
      )}
      {/* Anything the plan and the sync do not know about: a ride on a rest
          day, a run instead of the ride, a day the plan never covered (#47).
          Mounted only while open so every opening starts from an empty form.
          It asks whether this was a planned session of the day, and logs it as
          that one if so (#170, #171). */}
      {addActivityOpen && (
        <LogSessionDialog open onLogPlanned={logSession} onClose={() => setAddActivityOpen(false)} />
      )}
      {editingActivity && (
        <LogSessionDialog
          /* Closing clears `editingActivity`, so this block unmounts and the
             next entry's form is a fresh mount. The key is kept only so the
             guarantee survives a refactor that renders the dialog
             unconditionally. */
          key={`${editingActivity.date}#${editingActivity.slot}`}
          open
          editing={editingActivity}
          onClose={() => setEditingActivity(null)}
        />
      )}

      {/* Everything that is not the day: the calendar, the season, the race,
          what the plan rests on, and the expert's diagnostics. A question asked
          occasionally, so it opens over the page (#621, ai-trainer-ops#353). */}
      <Modal open={calendarOpen} onClose={() => setCalendarOpen(false)} title={t('Calendar & season')}>
        <div className="space-y-5">
          {/* The race the athlete trains for (ai-trainer-ops#68). */}
          <SeasonCountdown />
          <TrainingCalendar showLoggedActivities />
          {/* What the weeks are for (ai-trainer-ops#98). */}
          {trainingPlan.length > 0 && <SeasonPlan />}
          {/* How often the coach's checkable predictions came true, misses
              included (ai-trainer-ops#16). Renders nothing until one is scored. */}
          {hasScoredPredictions && <PredictionScoreboard />}
          {isExpertMode && selectedDate === today && <DayBoardWhy />}
          {isExpertMode && (
            <p className="text-sm text-gray-500">
              {t('Consumed tokens')}:{' '}
              <span className="font-medium text-gray-900">{consumedTokens.toLocaleString(localeTag(language))}</span>
            </p>
          )}
          {/* Form and fitness over time: a diagnostic, not a daily read (#619). */}
          {isExpertMode && (
            // Nothing while its code arrives; the rest stays.
            <Suspense fallback={null}>
              <ProgressionChart />
            </Suspense>
          )}
          {/* Power per heartbeat on comparable rides, across weeks (ai-trainer-ops#389). */}
          {isExpertMode && <EfficiencyFactorCard />}
          {/* Coach's model of the athlete + its confidences — expert mode only */}
          {isExpertMode && <AthletePerformanceModelCard />}
          {/* Recent plan changes / override analytics — expert mode only (#357) */}
          {isExpertMode && authToken && <PlanChangesPanel authToken={authToken} />}
        </div>
      </Modal>
    </div>
  )
}
