import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import StravaConnect from './StravaConnect'
import { useAppStore } from '../store/useAppStore'

const { mockGetStravaAuthUrl, mockDisconnectStrava } = vi.hoisted(() => ({
  mockGetStravaAuthUrl: vi.fn(),
  mockDisconnectStrava: vi.fn(),
}))

vi.mock('../services/strava', () => ({
  getStravaAuthUrl: mockGetStravaAuthUrl,
  disconnectStrava: mockDisconnectStrava,
}))

beforeEach(() => {
  useAppStore.getState().resetAll()
  // The component as it works where a direct connection is offered; milestone 1
  // offers none (utils/stravaRoute, ai-trainer-ops#391 U6).
  useAppStore.setState({ stravaAvailable: true })
  vi.clearAllMocks()
  mockGetStravaAuthUrl.mockResolvedValue('https://www.strava.com/oauth/authorize?client_id=123')
  mockDisconnectStrava.mockResolvedValue(undefined)
})

describe('StravaConnect', () => {
  it('offers no button where the server cannot connect Strava (ai-trainer-ops#131)', () => {
    useAppStore.setState({ authToken: 'tok-123', stravaConnection: null, stravaAvailable: false })
    render(<StravaConnect />)
    expect(screen.queryByRole('button', { name: /connect strava/i })).not.toBeInTheDocument()
    expect(screen.getByText(/Connect your device to intervals.icu, then intervals.icu to this app/)).toBeInTheDocument()
  })

  it('says the server is not set up instead of "try again" on a 503', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    mockGetStravaAuthUrl.mockRejectedValueOnce(Object.assign(new Error('Strava credentials are not configured'), { status: 503 }))
    useAppStore.setState({ authToken: 'tok-123', stravaConnection: null })
    render(<StravaConnect />)

    await userEvent.click(screen.getByRole('button', { name: /connect strava/i }))

    expect(await screen.findByText(/Strava is not connected directly here/)).toBeInTheDocument()
    expect(screen.queryByText(/Please try again/)).not.toBeInTheDocument()
  })

  it('reads a gateway 503 as a failure to retry, not as a server without Strava', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    mockGetStravaAuthUrl.mockRejectedValueOnce(
      Object.assign(new Error('The server is busy right now. Try again in a minute.'), { status: 503 })
    )
    useAppStore.setState({ authToken: 'tok-123', stravaConnection: null })
    render(<StravaConnect />)

    await userEvent.click(screen.getByRole('button', { name: /connect strava/i }))

    expect(await screen.findByText(/Please try again/)).toBeInTheDocument()
    expect(screen.queryByText(/not connected directly here/)).not.toBeInTheDocument()
  })

  it('shows the Connect Strava button when not connected', () => {
    useAppStore.setState({ authToken: 'tok-123', stravaConnection: null })
    render(<StravaConnect />)
    expect(screen.getByRole('button', { name: /connect strava/i })).toBeInTheDocument()
  })

  it('shows the connected athlete name when already connected', () => {
    useAppStore.setState({
      authToken: 'tok-123',
      stravaConnection: { athleteId: 7, athleteName: 'Alice Rider' },
    })
    render(<StravaConnect />)
    expect(screen.getByText('Alice Rider')).toBeInTheDocument()
    expect(screen.getByText(/Connected to Strava/i)).toBeInTheDocument()
  })

  it('shows a Disconnect button when connected', () => {
    useAppStore.setState({
      authToken: 'tok-123',
      stravaConnection: { athleteId: 7, athleteName: 'Alice Rider' },
    })
    render(<StravaConnect />)
    expect(screen.getByRole('button', { name: /disconnect/i })).toBeInTheDocument()
  })

  it('clears stravaConnection after clicking Disconnect', async () => {
    useAppStore.setState({
      authToken: 'tok-123',
      stravaConnection: { athleteId: 7, athleteName: 'Alice Rider' },
    })
    render(<StravaConnect />)

    await userEvent.click(screen.getByRole('button', { name: /disconnect/i }))

    await waitFor(() => {
      expect(mockDisconnectStrava).toHaveBeenCalledWith('tok-123')
      expect(useAppStore.getState().stravaConnection).toBeNull()
    })
  })

  it('fetches the auth URL when Connect is clicked', async () => {
    useAppStore.setState({ authToken: 'tok-123', stravaConnection: null })
    render(<StravaConnect />)

    await userEvent.click(screen.getByRole('button', { name: /connect strava/i }))

    await waitFor(() => {
      expect(mockGetStravaAuthUrl).toHaveBeenCalledWith('tok-123')
    })
  })

  it('redirects the browser to the Strava OAuth URL when Connect is clicked', async () => {
    const stravaAuthUrl = 'https://www.strava.com/oauth/authorize?client_id=123&state=abc'
    mockGetStravaAuthUrl.mockResolvedValue(stravaAuthUrl)
    useAppStore.setState({ authToken: 'tok-123', stravaConnection: null })

    // Intercept window.location.href assignments so we can assert the target URL
    // without triggering an actual navigation in jsdom.
    let capturedHref = ''
    Object.defineProperty(window, 'location', {
      value: {
        ...window.location,
        set href(url: string) {
          capturedHref = url
        },
        get href() {
          return capturedHref
        },
      },
      writable: true,
    })

    render(<StravaConnect />)
    await userEvent.click(screen.getByRole('button', { name: /connect strava/i }))

    await waitFor(() => {
      expect(capturedHref).toBe(stravaAuthUrl)
    })
  })

  it('shows an inline error banner when getting the auth URL fails', async () => {
    mockGetStravaAuthUrl.mockRejectedValue(new Error('Strava credentials are not configured on the server'))
    useAppStore.setState({ authToken: 'tok-123', stravaConnection: null })
    render(<StravaConnect />)

    await userEvent.click(screen.getByRole('button', { name: /connect strava/i }))

    await waitFor(() => {
      expect(screen.getByText(/Could not start the Strava connection/i)).toBeInTheDocument()
    })
  })

  it('logs a technical error to the console when getting the auth URL fails', async () => {
    const consoleSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
    mockGetStravaAuthUrl.mockRejectedValue(new Error('Strava credentials are not configured on the server'))
    useAppStore.setState({ authToken: 'tok-123', stravaConnection: null })
    render(<StravaConnect />)

    await userEvent.click(screen.getByRole('button', { name: /connect strava/i }))

    await waitFor(() => {
      expect(consoleSpy).toHaveBeenCalledWith(
        expect.stringContaining('[StravaConnect]'),
        expect.stringContaining('Strava credentials are not configured'),
        expect.any(Error),
      )
    })
    consoleSpy.mockRestore()
  })

  it('does not fetch auth URL if the user is not authenticated', async () => {
    useAppStore.setState({ authToken: null, stravaConnection: null })
    render(<StravaConnect />)

    await userEvent.click(screen.getByRole('button', { name: /connect strava/i }))

    expect(mockGetStravaAuthUrl).not.toHaveBeenCalled()
  })

  it('runs onBeforeConnect before requesting auth URL', async () => {
    const onBeforeConnect = vi.fn().mockResolvedValue(undefined)
    useAppStore.setState({ authToken: 'tok-123', stravaConnection: null })
    render(<StravaConnect onBeforeConnect={onBeforeConnect} />)

    await userEvent.click(screen.getByRole('button', { name: /connect strava/i }))

    await waitFor(() => {
      expect(onBeforeConnect).toHaveBeenCalledTimes(1)
      expect(mockGetStravaAuthUrl).toHaveBeenCalledWith('tok-123')
    })
  })

  it('shows connect error when onBeforeConnect fails', async () => {
    const consoleSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
    const onBeforeConnect = vi.fn().mockRejectedValue(new Error('Profile save failed'))
    useAppStore.setState({ authToken: 'tok-123', stravaConnection: null })
    render(<StravaConnect onBeforeConnect={onBeforeConnect} />)

    await userEvent.click(screen.getByRole('button', { name: /connect strava/i }))

    await waitFor(() => {
      expect(screen.getByText(/Could not start the Strava connection/i)).toBeInTheDocument()
    })
    expect(mockGetStravaAuthUrl).not.toHaveBeenCalled()
    consoleSpy.mockRestore()
  })
})
