/**
 * What a logged-out visitor costs (#704).
 *
 * App used to probe `GET /auth/session` on every logged-out page load, behind an
 * overlay reading "Checking your secure session… Authelia will continue sign-in
 * if needed." It could never succeed — that endpoint answers from `Remote-*`
 * headers and forward-auth is attached to no router (#696) — so every visitor
 * paid a round trip and a flash of Authelia before the landing page, and the
 * backend logged a warning for each one.
 *
 * It was reported as "I still briefly see Authelia before the homepage". These
 * tests exist because the probe had none, which is how it survived being
 * pointless for as long as it did.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import App from './App'
import { useAppStore } from './store/useAppStore'
import { getProfile } from './queries/profile'

const mockFetch = vi.fn()

// AUTHELIA_URL is empty in the test environment, so without this the probe
// would not have fired here either and these tests would pass against the very
// code they exist to rule out. `apiFetch` stays real: a probe has to reach the
// stubbed `fetch` for its absence to mean anything.
vi.mock('./services/api', async () => ({
  ...(await vi.importActual<typeof import('./services/api')>('./services/api')),
  AUTHELIA_URL: 'https://auth.trainlikea.pro',
}))

// Whether the browser holds a cookie session (ai-trainer-ops#45). Stubbed: the
// real one asks once per page load and caches the answer, which would carry
// one test's session into the next.
const mockResumeSession = vi.hoisted(() => vi.fn())
vi.mock('./services/auth', async () => ({
  ...(await vi.importActual<typeof import('./services/auth')>('./services/auth')),
  resumeSession: mockResumeSession,
}))

/** Render, then let the session check answer, which is when routing starts. */
async function renderResumed() {
  render(<App />)
  await act(async () => {
    await Promise.resolve()
  })
}

vi.mock('./hooks/useImportProgress', () => ({
  useImportProgress: () => ({
    status: 'idle',
    total: 0,
    processed: 0,
    imported: 0,
    skipped: 0,
    failedActivities: [],
    error: '',
  }),
}))

beforeEach(() => {
  vi.clearAllMocks()
  window.sessionStorage.clear()
  // The store is a module singleton, so one test's session would otherwise be
  // the next test's starting point — and the signed-out tests below would be
  // testing a signed-in app.
  useAppStore.setState({ authToken: null, isOnboarded: false, isLoadingUserData: false })
  window.history.pushState({}, '', '/')
  mockResumeSession.mockResolvedValue({ state: 'none' })
  mockFetch.mockResolvedValue({
    ok: false,
    status: 401,
    headers: new Headers(),
    json: async () => ({ detail: 'Authelia session not found' }),
  })
  vi.stubGlobal('fetch', mockFetch)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('App, signed out', () => {
  it('reaches the landing page asking the backend nothing but whether a session exists', async () => {
    await renderResumed()

    await waitFor(() => {
      expect(screen.queryByText(/Checking your secure session/i)).not.toBeInTheDocument()
    })
    // Not "does not call /auth/session" but "calls nothing": a logged-out
    // visitor has no session to check, and any request here is a round trip
    // between them and the page. The one exception is the session check
    // (stubbed here): the session is an HttpOnly cookie, so only the server
    // can say whether there is one (ai-trainer-ops#45).
    expect(mockFetch).not.toHaveBeenCalled()
    expect(mockResumeSession).toHaveBeenCalledTimes(1)
    expect(screen.getAllByRole('link', { name: /sign in|log in/i }).length).toBeGreaterThan(0)
  })

  it('shows a failed load and a failed action together, and Dismiss clears both (review of #1068)', async () => {
    useAppStore.setState({
      dataLoadWarning: 'Some data failed to load (ride history).',
      dataLoadFailures: ['ride history'],
      notice: 'The conversation could not be cleared. Try again.',
    })
    await renderResumed()

    expect(
      screen.getByText('Some data failed to load (ride history). The conversation could not be cleared. Try again.'),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }))
    expect(useAppStore.getState()).toMatchObject({ dataLoadWarning: null, dataLoadFailures: [], notice: null })
  })

  it('retries the load from the banner, without a page reload (ai-trainer-ops#338 A13)', async () => {
    const original = useAppStore.getState().loadUserData
    const loadUserData = vi.fn(async () => {})
    useAppStore.setState({ dataLoadFailures: ['ride history'], dataLoadWarning: 'x', loadUserData })
    try {
      await renderResumed()
      loadUserData.mockClear()

      fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
      expect(loadUserData).toHaveBeenCalledTimes(1)
    } finally {
      useAppStore.setState({ loadUserData: original })
    }
  })

  it.each([
    [false, 'md:left-56'],
    [true, 'md:left-16'],
  ])('starts the banner beside the sidebar (rail %s) (ai-trainer-ops#348)', async (rail, left) => {
    useAppStore.setState({ dataLoadFailures: [], dataLoadWarning: 'Banner beside the sidebar.', sidebarCollapsed: rail })
    await renderResumed()

    const banner = screen.getByText('Banner beside the sidebar.').closest('div.fixed')
    expect(banner).toHaveClass(left, 'motion-reduce:transition-none')
    useAppStore.setState({ sidebarCollapsed: false })
  })

  it('offers no retry for a failed action alone', async () => {
    // A warning with no failed load behind it: reloading would not help.
    useAppStore.setState({ dataLoadFailures: [], dataLoadWarning: 'The conversation could not be cleared.' })
    await renderResumed()

    expect(screen.getByText('The conversation could not be cleared.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Try again' })).not.toBeInTheDocument()
  })

  it.each([
    ['/anleitung', 'Erste Schritte'],
    ['/guide', 'Getting started'],
  ])('opens the setup guide at %s without an account (ai-trainer-ops#305)', async (path, title) => {
    window.history.pushState({}, '', path)
    await renderResumed()

    expect(await screen.findByRole('heading', { level: 1, name: title })).toBeInTheDocument()
    expect(window.location.pathname).toBe(path)
  })

  it('never mentions Authelia to a visitor who has no session there', () => {
    render(<App />)

    // Checked on the first paint, deliberately without `waitFor`. The overlay
    // used to appear immediately and disappear once the probe failed, so a
    // retrying assertion passes against the broken code — it just waits out the
    // flash this test is about.
    expect(screen.queryByText(/Authelia/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/Checking your secure session/i)).not.toBeInTheDocument()
  })
})


describe('App, signed in but not yet told whose session this is (ai-trainer-ops#57)', () => {
  it('keeps the requested URL instead of answering before it can', async () => {
    // A load that never settles, which is the whole window this is about: the
    // token is read synchronously at start-up but `isOnboarded` is not
    // persisted, so for as long as the profile is in flight the app holds a
    // session it knows nothing about.
    mockFetch.mockReturnValue(new Promise(() => {}))
    window.history.pushState({}, '', '/settings')
    useAppStore.setState({ authToken: 'tok-deep-link' })

    await renderResumed()

    // Synchronously, with no `waitFor`: the redirect this prevents happened
    // *during* render, so a retrying assertion would simply wait past it and
    // then read the URL the bug had already replaced.
    expect(window.location.pathname).toBe('/settings')
  })

  it('does not strand the athlete there when the load fails, and sends them nowhere', async () => {
    // The gate has to lift on an answer of *either* kind: leaving it unresolved
    // would hold a blank page for as long as the backend stayed unreachable. A
    // failed load lifts it onto a retry, not onto onboarding, which saved its
    // defaults over the race and the plan (ai-trainer-ops#118). The URL stays.
    mockFetch.mockRejectedValue(new Error('backend unreachable'))
    window.history.pushState({}, '', '/settings')
    useAppStore.setState({ authToken: 'tok-doomed' })

    await renderResumed()

    expect(await screen.findByText('Your profile could not be loaded')).toBeInTheDocument()
    expect(window.location.pathname).toBe('/settings')
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })

  it('holds the URL from the very first render after a sign-in, not one later', async () => {
    // The window a boolean would have left open: `authToken` goes null → value
    // while the "have we checked?" flag is still true, so that one render takes
    // the not-onboarded branch and replaces the URL before any effect can hold
    // it. Deriving the state from *which* token was checked closes it. Found in
    // review on PR #798.
    mockFetch.mockReturnValue(new Promise(() => {}))
    window.history.pushState({}, '', '/settings')

    await renderResumed()
    // Signed out to begin with, so the landing page is correct here.
    expect(window.location.pathname).toBe('/')

    window.history.pushState({}, '', '/settings')
    await act(async () => {
      useAppStore.setState({ authToken: 'tok-fresh-login' })
    })

    // Still /settings: the sign-in must not cost the athlete the page they
    // asked for, which is also what a `from`-style redirect target depends on.
    expect(window.location.pathname).toBe('/settings')
  })

  it('holds the URL on the real sign-in path, where the load is already running', async () => {
    // The sign-in pages call `loadUserData(token)` themselves, and that sets
    // the token and `isLoadingUserData` before its first await. App's own call
    // then hits the dedupe guard and returns immediately, so its `.finally`
    // fires while the profile is still in flight. Marking the token checked on
    // that signal alone lifted the gate with `isOnboarded` still false — the
    // redirect this whole change exists to prevent, on every fresh sign-in.
    // Found in review on PR #798.
    mockFetch.mockReturnValue(new Promise(() => {}))
    window.history.pushState({}, '', '/settings')

    await act(async () => {
      // Exactly what LoginPage/RegisterPage/AuthCallbackPage do.
      void useAppStore.getState().loadUserData('tok-via-login-page')
    })

    await renderResumed()

    // Let App's own (deduped) call resolve and its `.finally` run. Asserting
    // before this flushes reads the URL *before* the hole can open, which is
    // how the first version of this test passed against the bug.
    await act(async () => {
      await Promise.resolve()
      await Promise.resolve()
    })

    expect(window.location.pathname).toBe('/settings')
  })

  it('does not blank the page after a logout that follows a completed load', async () => {
    // The case `!authToken ||` exists for, and the one a `checkedToken ===
    // authToken` comparison alone gets wrong: once a token *has* been looked up,
    // signing out leaves a stale token on one side of that comparison and `null`
    // on the other, so the gate would hold shut and render nothing to someone
    // who should be looking at the landing page.
    mockFetch.mockResolvedValue({
      ok: false,
      status: 500,
      headers: new Headers(),
      json: async () => ({ detail: 'nope' }),
    })
    useAppStore.setState({ authToken: 'tok-looked-up' })
    window.history.pushState({}, '', '/settings')

    await renderResumed()
    // Let the lookup finish, so the token counts as checked.
    await waitFor(() => expect(mockFetch).toHaveBeenCalled())
    await act(async () => {
      await Promise.resolve()
    })

    await act(async () => {
      useAppStore.setState({ authToken: null })
    })

    expect(window.location.pathname).toBe('/')
  })

  it('does not blank the page for the render after a logout mid-load', async () => {
    // The other end of the same transition. With a boolean, `authToken` is null
    // while the flag is still false for one render, so the held branch would
    // render nothing to someone who should be looking at the landing page.
    mockFetch.mockReturnValue(new Promise(() => {}))
    useAppStore.setState({ authToken: 'tok-interrupted' })
    window.history.pushState({}, '', '/settings')

    await renderResumed()
    expect(window.location.pathname).toBe('/settings')

    await act(async () => {
      useAppStore.setState({ authToken: null })
    })

    // Signed out is an answer, so the router may act on it immediately.
    expect(window.location.pathname).toBe('/')
  })

  it('sends a visitor with no session to the landing page as soon as the server says so', async () => {
    // The other side of the gate: once the session check says "none", there is
    // nothing more to find out, so no profile load holds the page.
    window.history.pushState({}, '', '/settings')

    await renderResumed()

    expect(window.location.pathname).toBe('/')
  })
})


describe('App, with a cookie session from an earlier visit (ai-trainer-ops#45)', () => {
  it('renders nothing, and keeps the URL, until the server has answered', () => {
    mockResumeSession.mockReturnValue(new Promise(() => {}))
    window.history.pushState({}, '', '/settings')

    const { container } = render(<App />)

    expect(container).toBeEmptyDOMElement()
    expect(window.location.pathname).toBe('/settings')
  })

  it('picks the session up and loads the athlete, without a sign-in', async () => {
    mockResumeSession.mockResolvedValue({ state: 'session', marker: 'cookie-session:restored' })
    mockFetch.mockReturnValue(new Promise(() => {}))
    window.history.pushState({}, '', '/settings')

    await renderResumed()

    expect(useAppStore.getState().authToken).toBe('cookie-session:restored')
    await waitFor(() => expect(mockFetch).toHaveBeenCalled())
    expect(window.location.pathname).toBe('/settings')
  })

  it('leaves a sign-in that finished first in charge', async () => {
    let answer: (result: { state: 'session'; marker: string }) => void = () => {}
    mockResumeSession.mockReturnValue(new Promise((resolve) => { answer = resolve }))
    mockFetch.mockReturnValue(new Promise(() => {}))
    render(<App />)

    useAppStore.setState({ authToken: 'cookie-session:from-login' })
    await act(async () => {
      answer({ state: 'session', marker: 'cookie-session:stale' })
      await Promise.resolve()
    })

    expect(useAppStore.getState().authToken).toBe('cookie-session:from-login')
  })
})


describe('App, when the server does not answer the session check (ai-trainer-ops#267)', () => {
  it('says so and offers to try again, instead of the landing page', async () => {
    mockResumeSession.mockResolvedValueOnce({ state: 'unreachable' })
    mockResumeSession.mockResolvedValueOnce({ state: 'none' })

    await renderResumed()

    expect(screen.getByRole('heading', { name: 'No connection to the server' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /sign in/i })).not.toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole('button', { name: 'Try again' }))

    await waitFor(() => expect(mockResumeSession).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(screen.queryByRole('heading', { name: 'No connection to the server' })).not.toBeInTheDocument())
  })
})

describe('App, when the profile fails to load once (ai-trainer-ops#118)', () => {
  const json = (status: number, body: unknown) => ({
    ok: status < 400,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => body,
  })

  it('shows a retry, and the retry restores the dashboard with nothing written', async () => {
    let profileCalls = 0
    mockFetch.mockImplementation(async (url: string, init?: RequestInit) => {
      if ((init?.method ?? 'GET') !== 'GET') return json(200, {})
      if (String(url).endsWith('/users/me')) {
        profileCalls += 1
        // A 502 on the first load, as during a deploy.
        if (profileCalls === 1) return json(502, { detail: 'Bad gateway' })
        return json(200, {
          email: 'rider@example.com',
          name: 'Rider',
          isOnboarded: true,
          trainingGoal: 'race',
          raceDate: '2026-11-01',
          raceDescription: 'Season finale',
        })
      }
      return json(503, { detail: 'not in this test' })
    })
    window.history.pushState({}, '', '/')
    useAppStore.setState({ authToken: 'tok-deploy' })

    // The dashboard reads through React Query, which main.tsx provides.
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <App />
      </QueryClientProvider>,
    )
    await act(async () => {
      await Promise.resolve()
    })
    const retry = await screen.findByRole('button', { name: 'Try again' })
    await act(async () => {
      retry.click()
    })

    await waitFor(() => {
      expect(screen.queryByText('Your profile could not be loaded')).not.toBeInTheDocument()
    })
    expect(window.location.pathname).not.toBe('/onboarding')
    expect(useAppStore.getState().isOnboarded).toBe(true)
    expect(getProfile()?.raceDate).toBe('2026-11-01')
    // Nothing was saved over the profile or the plan.
    const writes = mockFetch.mock.calls.filter(([, init]) => (init?.method ?? 'GET') !== 'GET')
    expect(writes).toEqual([])
  })
})


describe('App, the progress page (ai-trainer-ops#400)', () => {
  async function openProgress(isExpertMode: boolean) {
    mockFetch.mockImplementation(async (url: string) => {
      const profile = String(url).endsWith('/users/me')
      return {
        ok: profile,
        status: profile ? 200 : 503,
        headers: new Headers({ 'content-type': 'application/json' }),
        json: async () =>
          profile ? { email: 'rider@example.com', name: 'Rider', isOnboarded: true } : { detail: 'not in this test' },
      }
    })
    window.history.pushState({}, '', '/progress')
    useAppStore.setState({ authToken: 'tok-progress', isExpertMode })
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <App />
      </QueryClientProvider>,
    )
  }

  afterEach(() => useAppStore.setState({ isExpertMode: false }))

  it('opens in expert mode, and switching expert mode off there leads to the coach', async () => {
    await openProgress(true)

    expect(await screen.findByRole('heading', { level: 1, name: 'Progress' })).toBeInTheDocument()
    expect(window.location.pathname).toBe('/progress')

    act(() => useAppStore.setState({ isExpertMode: false }))
    await waitFor(() => expect(window.location.pathname).toBe('/'))
    expect(screen.queryByRole('heading', { level: 1, name: 'Progress' })).not.toBeInTheDocument()
  })

  it('leads to the coach without expert mode', async () => {
    await openProgress(false)

    await waitFor(() => expect(window.location.pathname).toBe('/'))
    expect(await screen.findByTestId('today-bar')).toBeInTheDocument()
  })
})
