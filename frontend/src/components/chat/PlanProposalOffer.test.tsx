import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import ChatMessageView from './ChatMessageView'
import { useAppStore, type ChatMessage } from '../../store/useAppStore'
import { chatMessageFromServer } from '../../services/user'
import { getPlan } from '../../queries/plan'

const { mockApply, mockRemember, mockRefresh } = vi.hoisted(() => ({
  mockApply: vi.fn(),
  mockRemember: vi.fn(),
  mockRefresh: vi.fn(),
}))
vi.mock('../../services/chatOffers', () => ({
  applyPlanProposalRemote: mockApply,
  rememberOfferAnswer: mockRemember,
}))
vi.mock('../../services/ai', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../services/ai')>()),
  refreshLoginSummary: mockRefresh,
}))

const MONDAY = '2026-12-21'
const PROPOSAL = {
  updates: [{ date: MONDAY, title: 'Bouldern' }],
  daySummaries: [{ date: MONDAY, summary: 'Bouldern statt der Ausfahrt.' }],
}

function offered(): ChatMessage {
  return {
    id: 'm1',
    role: 'assistant',
    content: 'Wenn du Montag bouldern gehst, würde ich die Ausfahrt streichen.',
    timestamp: '2026-12-19T10:00:00Z',
    planProposal: PROPOSAL,
  }
}

function show(msg: ChatMessage) {
  return render(
    <ChatMessageView msg={msg} lastFailedMessage={null} retryDisabled={false} onRetry={() => {}} />,
  )
}

/** The message as the store holds it now: the view re-renders from there. */
function showFromStore(msg: ChatMessage) {
  useAppStore.setState({ chatHistory: [msg] })
  const view = show(msg)
  return () => view.rerender(
    <ChatMessageView
      msg={useAppStore.getState().chatHistory[0]}
      lastFailedMessage={null}
      retryDisabled={false}
      onRetry={() => {}}
    />,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  useAppStore.getState().resetAll()
  useAppStore.setState({ authToken: 'tok', uiLanguage: 'en' })
})

// ai-trainer-ops#391 C8: entered or offered, said by the screen.
describe('a plan change the coach entered', () => {
  it('says it is saved, in English and in German', () => {
    const msg = { ...offered(), planProposal: undefined, planUpdateCount: 2 }
    const { unmount } = show(msg)
    expect(screen.getByTestId('plan-saved')).toHaveTextContent('Saved to your plan: 2 days changed.')
    unmount()

    useAppStore.setState({ uiLanguage: 'de' })
    show({ ...msg, planUpdateCount: 1 })
    expect(screen.getByTestId('plan-saved')).toHaveTextContent('Im Plan eingetragen: 1 Tag geändert.')
    expect(screen.queryByRole('button', { name: 'Eintragen' })).not.toBeInTheDocument()
  })
})

describe('a plan change the coach only offered', () => {
  it('shows the day and a button, and says nothing is saved', () => {
    useAppStore.setState({ uiLanguage: 'de' })
    show(offered())

    const box = screen.getByTestId('plan-proposal')
    expect(box).toHaveTextContent('Vorschlag, noch nicht eingetragen')
    expect(box).toHaveTextContent('Bouldern statt der Ausfahrt.')
    expect(screen.getByRole('button', { name: 'Eintragen' })).toBeInTheDocument()
    expect(screen.queryByTestId('plan-saved')).not.toBeInTheDocument()
    expect(mockApply).not.toHaveBeenCalled()
  })

  it('falls back to the session title for a day without a sentence', () => {
    show({ ...offered(), planProposal: { updates: PROPOSAL.updates } })

    expect(screen.getByTestId('plan-proposal')).toHaveTextContent('Bouldern')
    expect(screen.getByRole('button', { name: 'Add to plan' })).toBeInTheDocument()
  })

  it('the tap enters it: the plan updates and the reply reads as saved', async () => {
    const day = { date: MONDAY, workoutType: 'rest', title: 'Bouldern', description: '', durationMinutes: 0 }
    mockApply.mockResolvedValue({ plan: [day], planUpdateCount: 1, daySummaries: PROPOSAL.daySummaries })
    useAppStore.setState({ riderAssessment: { loginSummary: 'old' } as never })
    mockRefresh.mockResolvedValue('new')
    const user = userEvent.setup()
    const rerender = showFromStore(offered())

    await user.click(screen.getByRole('button', { name: 'Add to plan' }))

    await waitFor(() => expect(mockApply).toHaveBeenCalledWith('tok', 'm1'))
    expect(getPlan()).toEqual([day])
    const stored = useAppStore.getState().chatHistory[0]
    expect(stored.planProposal).toBeUndefined()
    expect(stored.planUpdateCount).toBe(1)
    expect(stored.daySummaries).toEqual(PROPOSAL.daySummaries)
    rerender()
    expect(screen.getByTestId('plan-saved')).toHaveTextContent('Saved to your plan: 1 day changed.')
    expect(screen.queryByTestId('plan-proposal')).not.toBeInTheDocument()
    await waitFor(() => expect(useAppStore.getState().riderAssessment?.loginSummary).toBe('new'))
  })

  it('a change that no longer fits enters nothing and says so', async () => {
    mockApply.mockRejectedValue(Object.assign(new Error('gone'), { status: 409 }))
    const user = userEvent.setup()
    show(offered())

    await user.click(screen.getByRole('button', { name: 'Add to plan' }))

    expect(
      await screen.findByText('This change no longer fits your plan. Nothing was changed.'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add to plan' })).not.toBeInTheDocument()
  })

  it('a failed tap keeps the button to try again', async () => {
    mockApply.mockRejectedValue(Object.assign(new Error('down'), { status: 0 }))
    const user = userEvent.setup()
    show(offered())

    await user.click(screen.getByRole('button', { name: 'Add to plan' }))

    expect(await screen.findByText('Could not add it to your plan. Please try again.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Add to plan' })).toBeEnabled()
  })

  it('no thanks records the answer and takes the offer away', async () => {
    const user = userEvent.setup()
    const rerender = showFromStore(offered())

    await user.click(screen.getByRole('button', { name: 'No thanks' }))
    rerender()

    expect(mockRemember).toHaveBeenCalledWith('tok', 'm1', 'planProposal', 'dismissed')
    expect(screen.queryByTestId('plan-proposal')).not.toBeInTheDocument()
    expect(mockApply).not.toHaveBeenCalled()
  })
})

describe('an offer without a stored reply', () => {
  it('cannot be tapped: there is nothing to enter it by', () => {
    show({ ...offered(), id: undefined })

    expect(screen.getByRole('button', { name: 'Add to plan' })).toBeDisabled()
  })

  it('a tap changes only its own reply in the store', async () => {
    mockApply.mockResolvedValue({ plan: [], planUpdateCount: 1, daySummaries: [] })
    const other: ChatMessage = { id: 'm0', role: 'assistant', content: 'Earlier.', timestamp: 't0' }
    useAppStore.setState({ chatHistory: [other, offered()] })
    const user = userEvent.setup()
    show(offered())

    await user.click(screen.getByRole('button', { name: 'Add to plan' }))

    await waitFor(() => expect(useAppStore.getState().chatHistory[1].planUpdateCount).toBe(1))
    expect(useAppStore.getState().chatHistory[0]).toEqual(other)
    expect(useAppStore.getState().chatHistory[1].daySummaries).toBeUndefined()
  })
})

describe('an offered change from the history', () => {
  const stored = (resolved: Record<string, 'accepted' | 'dismissed'>) => ({
    id: 'm1',
    role: 'assistant',
    content: 'Montag lieber bouldern?',
    timestamp: '2026-12-19T10:00:00Z',
    offers: { planProposal: PROPOSAL, resolved },
  })

  it('comes back while it is open', () => {
    expect(chatMessageFromServer(stored({})).planProposal).toEqual(PROPOSAL)
  })

  it('stays away once answered', () => {
    expect(chatMessageFromServer(stored({ planProposal: 'accepted' })).planProposal).toBeUndefined()
    expect(chatMessageFromServer(stored({ planProposal: 'dismissed' })).planProposal).toBeUndefined()
  })
})
