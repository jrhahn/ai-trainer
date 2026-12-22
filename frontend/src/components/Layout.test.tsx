import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { BrowserRouter, MemoryRouter, Routes, Route } from 'react-router-dom'
import Layout from './Layout'
import { setProfile } from '../queries/profile'
import type { UserProfile } from '../types/domain'

const mockUseImportProgress = vi.hoisted(() => vi.fn())
vi.mock('../hooks/useImportProgress', () => ({ useImportProgress: mockUseImportProgress }))
const mockPlanTranslationSync = vi.hoisted(() => vi.fn())
vi.mock('../hooks/usePlanTranslations', () => ({ usePlanTranslationSync: mockPlanTranslationSync }))
const mockLegalContact = vi.hoisted(() => vi.fn())
vi.mock('../hooks/useLegalContact', () => ({ useLegalContact: mockLegalContact }))
// The plan follows the athlete's changes from here (ai-trainer-ops#206); its
// own tests are in usePlanAutoRebuild.test.tsx.
const mockPlanAutoRebuild = vi.hoisted(() => vi.fn())
vi.mock('../hooks/usePlanAutoRebuild', () => ({ usePlanAutoRebuild: mockPlanAutoRebuild }))

const mockLanguage = vi.hoisted(() => vi.fn(() => 'en'))
vi.mock('../i18n', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../i18n')>()),
  useLanguage: mockLanguage,
}))
const mockToggleExpertMode = vi.hoisted(() => vi.fn())
const mockLogout = vi.hoisted(() => vi.fn())
const mockToggleSidebar = vi.hoisted(() => vi.fn())
let expertMode = false
let rail = false
let uiLanguage: 'en' | 'de' = 'en'
type StoreShape = {
  uiLanguage: 'en' | 'de'
  isExpertMode: boolean
  toggleExpertMode: () => void
  sidebarCollapsed: boolean
  toggleSidebar: () => void
  logout: () => void
}
vi.mock('../store/useAppStore', () => ({
  useAppStore: (selector: (s: StoreShape) => unknown) =>
    selector({
      uiLanguage,
      isExpertMode: expertMode,
      toggleExpertMode: mockToggleExpertMode,
      sidebarCollapsed: rail,
      toggleSidebar: mockToggleSidebar,
      logout: mockLogout,
    }),
}))

function renderLayout() {
  return render(
    <MemoryRouter initialEntries={['/']}>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<div>Dashboard content</div>} />
        </Route>
      </Routes>
    </MemoryRouter>
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  // The profile is react-query's, not the store's (ai-trainer-ops#273).
  setProfile({ name: 'Jane Rider' } as UserProfile)
  expertMode = false
  rail = false
  uiLanguage = 'en'
  mockUseImportProgress.mockReturnValue({ status: 'idle', imported: 0, skipped: 0 })
})

describe('Layout', () => {
  it.each([
    [false, 'Expert mode OFF'],
    [true, 'Expert mode ON'],
  ])('names the phone bar expert switch for its state (expert mode %s)', (on, title) => {
    expertMode = on
    renderLayout()
    expect(screen.getByRole('button', { name: 'Toggle expert mode' })).toHaveAttribute('title', title)
  })

  it('renders the brand, navigation and routed content', () => {
    renderLayout()
    expect(screen.getAllByText('Train Like a Pro').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Coach').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Settings').length).toBeGreaterThan(0)
    expect(screen.getByText('Dashboard content')).toBeInTheDocument()
    // The plan's translations are kept current on every signed-in page (ai-trainer-ops#121).
    expect(mockPlanTranslationSync).toHaveBeenCalled()
    expect(mockPlanAutoRebuild).toHaveBeenCalled()
  })

  it('toggles expert mode when the Expert button is clicked', async () => {
    renderLayout()
    await userEvent.click(screen.getByRole('button', { name: 'Expert' }))
    expect(mockToggleExpertMode).toHaveBeenCalledTimes(1)
  })

  it('opens the mobile drawer, revealing a second navigation', async () => {
    renderLayout()
    expect(screen.getAllByText('Coach')).toHaveLength(1)
    await userEvent.click(screen.getByRole('button', { name: 'Toggle menu' }))
    expect(screen.getAllByText('Coach')).toHaveLength(2)
  })

  it('names expert mode in the phone menu, not only as the header icon (ai-trainer-ops#391 U9)', async () => {
    expertMode = true
    renderLayout()
    expect(screen.getByRole('button', { name: 'Toggle expert mode' })).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(screen.getByRole('button', { name: 'Toggle menu' }))
    const dialog = screen.getByRole('dialog', { name: 'Navigation menu' })
    const expert = within(dialog).getByRole('button', { name: 'Expert' })
    expect(expert).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(expert)
    expect(mockToggleExpertMode).toHaveBeenCalledTimes(1)
  })

  it.each([
    ['en', 'Progress'],
    ['de', 'Fortschritt'],
  ] as const)('lists the progress page in expert mode, in both menus (%s) (ai-trainer-ops#400)', async (language, label) => {
    expertMode = true
    uiLanguage = language
    renderLayout()
    expect(screen.getByRole('link', { name: label })).toHaveAttribute('href', '/progress')

    await userEvent.click(screen.getByRole('button', { name: language === 'de' ? 'Menü umschalten' : 'Toggle menu' }))
    expect(within(screen.getByRole('dialog')).getByRole('link', { name: label })).toHaveAttribute('href', '/progress')
  })

  it('does not list the progress page without expert mode', async () => {
    renderLayout()
    await userEvent.click(screen.getByRole('button', { name: 'Toggle menu' }))
    expect(screen.queryByRole('link', { name: 'Progress' })).not.toBeInTheDocument()
  })

  it('exposes the mobile drawer as an accessible dialog and closes it on Escape', async () => {
    renderLayout()
    await userEvent.click(screen.getByRole('button', { name: 'Toggle menu' }))
    const dialog = screen.getByRole('dialog', { name: 'Navigation menu' })
    expect(dialog).toHaveAttribute('aria-modal', 'true')

    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('dialog', { name: 'Navigation menu' })).not.toBeInTheDocument()
    expect(screen.getAllByText('Coach')).toHaveLength(1)
  })

  it('signs the user out from the shell', async () => {
    renderLayout()
    // Name is shown and sign-out is reachable directly from the sidebar chrome.
    expect(screen.getByText('Jane Rider')).toBeInTheDocument()
    await userEvent.click(screen.getAllByRole('button', { name: 'Sign out' })[0])
    expect(mockLogout).toHaveBeenCalledTimes(1)
  })

  it('closes the drawer when the overlay or a nav link is clicked', async () => {
    renderLayout()
    await userEvent.click(screen.getByRole('button', { name: 'Toggle menu' }))
    const dialog = screen.getByRole('dialog', { name: 'Navigation menu' })

    // Clicking a nav link inside the drawer closes it (and does not bubble to the overlay).
    await userEvent.click(within(dialog).getByText('Coach'))
    expect(screen.queryByRole('dialog', { name: 'Navigation menu' })).not.toBeInTheDocument()

    // Re-open and close via the backdrop overlay.
    await userEvent.click(screen.getByRole('button', { name: 'Toggle menu' }))
    const overlay = screen.getByRole('dialog', { name: 'Navigation menu' }).parentElement!
    await userEvent.click(overlay)
    expect(screen.queryByRole('dialog', { name: 'Navigation menu' })).not.toBeInTheDocument()

    // Re-open and close by tapping the (mobile) brand/home link.
    await userEvent.click(screen.getByRole('button', { name: 'Toggle menu' }))
    const brandLinks = screen.getAllByRole('link', { name: /Train Like a Pro/ })
    await userEvent.click(brandLinks[brandLinks.length - 1])
    expect(screen.queryByRole('dialog', { name: 'Navigation menu' })).not.toBeInTheDocument()
  })

  it.each([
    ['a nav link', () => within(screen.getByRole('dialog')).getByText('Coach'), '/'],
    ['a help link', () => within(screen.getByRole('dialog')).getByText('Privacy policy'), '/privacy'],
    [
      'the brand',
      () => screen.getAllByRole('link', { name: /Train Like a Pro/ }).at(-1)!,
      '/',
    ],
  ])('lets back from the page %s opened skip the closed drawer (#338 A12)', async (_name, link, path) => {
    // Let an earlier test's drawer finish taking its entry off.
    await new Promise((resolve) => setTimeout(resolve, 50))
    window.history.replaceState(null, '', '/settings')
    render(
      <BrowserRouter>
        <Routes>
          <Route path="*" element={<Layout />} />
        </Routes>
      </BrowserRouter>
    )

    await userEvent.click(screen.getByRole('button', { name: 'Toggle menu' }))
    await userEvent.click(link())

    expect(screen.queryByRole('dialog', { name: 'Navigation menu' })).not.toBeInTheDocument()
    expect(window.location.pathname).toBe(path)
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(window.location.pathname).toBe(path)

    // Back lands on the page the drawer was opened on, not on the drawer's
    // own entry left under the new page.
    window.history.back()
    await waitFor(() => expect(window.location.pathname).toBe('/settings'))
    expect((window.history.state as { overlay?: number } | null)?.overlay).toBeUndefined()
  })

  it('keeps a page the desktop sidebar opened on its own history entry', async () => {
    await new Promise((resolve) => setTimeout(resolve, 50))
    window.history.replaceState(null, '', '/settings')
    render(
      <BrowserRouter>
        <Routes>
          <Route path="*" element={<Layout />} />
        </Routes>
      </BrowserRouter>
    )

    // The first "Coach" link is the sidebar's; no drawer is open.
    await userEvent.click(screen.getAllByRole('link', { name: 'Coach' })[0])
    expect(window.location.pathname).toBe('/')

    window.history.back()
    await waitFor(() => expect(window.location.pathname).toBe('/settings'))
  })

  it('traps Tab focus within the open drawer', async () => {
    renderLayout()
    await userEvent.click(screen.getByRole('button', { name: 'Toggle menu' }))
    const dialog = screen.getByRole('dialog', { name: 'Navigation menu' })
    const focusables = Array.from(
      dialog.querySelectorAll<HTMLElement>('a[href], button:not([disabled])')
    )
    const first = focusables[0]
    const last = focusables[focusables.length - 1]

    // Focus moves into the drawer on open.
    expect(first).toHaveFocus()

    // Tab from the last focusable wraps back to the first, and vice versa.
    last.focus()
    await userEvent.tab()
    expect(first).toHaveFocus()

    first.focus()
    await userEvent.tab({ shift: true })
    expect(last).toHaveFocus()
  })

  it('dismisses the import toast via its close button', async () => {
    mockUseImportProgress.mockReturnValue({ status: 'running', imported: 0, skipped: 0 })
    const { rerender } = renderLayout()
    mockUseImportProgress.mockReturnValue({ status: 'done', imported: 4, skipped: 0 })
    rerender(
      <MemoryRouter initialEntries={['/']}>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<div>Dashboard content</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    )
    // No skipped part when nothing was skipped (ai-trainer-ops#121).
    expect(screen.getByText('History imported: 4 activities imported')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Dismiss' }))
    expect(screen.queryByText(/History imported/)).not.toBeInTheDocument()
  })

  it('shows an import-complete toast when progress transitions running -> done', () => {
    mockUseImportProgress.mockReturnValue({ status: 'running', imported: 0, skipped: 0 })
    const { rerender } = renderLayout()
    expect(screen.queryByText(/History imported/)).not.toBeInTheDocument()

    mockUseImportProgress.mockReturnValue({ status: 'done', imported: 12, skipped: 3 })
    rerender(
      <MemoryRouter initialEntries={['/']}>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<div>Dashboard content</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    )

    expect(
      screen.getByText('History imported: 12 activities imported, 3 skipped')
    ).toBeInTheDocument()
  })

  it('counts one imported activity in the singular', () => {
    mockUseImportProgress.mockReturnValue({ status: 'running', imported: 0, skipped: 0 })
    const { rerender } = renderLayout()
    mockUseImportProgress.mockReturnValue({ status: 'done', imported: 1, skipped: 0 })
    rerender(
      <MemoryRouter initialEntries={['/']}>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<div>Dashboard content</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    )
    expect(screen.getByText('History imported: 1 activity imported')).toBeInTheDocument()
  })

  it('offers a way to report a problem when the server names an address (ai-trainer-ops#15)', () => {
    mockLegalContact.mockReturnValue({ operatorName: 'Jane', contactEmail: 'help@example.com' })
    renderLayout()

    const report = screen.getAllByRole('link', { name: /report a problem/i })[0]
    expect(report.getAttribute('href')).toBe(
      `mailto:help@example.com?subject=${encodeURIComponent('Problem with Train Like a Pro')}`,
    )
    expect(screen.getAllByRole('link', { name: /privacy policy/i })[0]).toHaveAttribute('href', '/privacy')
  })

  it('shows no problem link without an address, but keeps the privacy policy', () => {
    mockLegalContact.mockReturnValue(null)
    renderLayout()

    expect(screen.queryByRole('link', { name: /report a problem/i })).not.toBeInTheDocument()
    expect(screen.getAllByRole('link', { name: /privacy policy/i }).length).toBeGreaterThan(0)
  })

  it('links the legal notice from the app menu (ai-trainer-ops#1)', () => {
    mockLegalContact.mockReturnValue(null)
    renderLayout()

    expect(screen.getAllByRole('link', { name: /legal notice/i })[0]).toHaveAttribute('href', '/impressum')
  })

  it('links the guide in the reader\'s language once signed in (ai-trainer-ops#338 F6)', () => {
    mockLegalContact.mockReturnValue(null)
    const { unmount } = renderLayout()
    expect(screen.getAllByRole('link', { name: 'Guide' })[0]).toHaveAttribute('href', '/guide')
    unmount()

    mockLanguage.mockReturnValue('de')
    renderLayout()
    expect(screen.getAllByRole('link', { name: 'Guide' })[0]).toHaveAttribute('href', '/anleitung')
    mockLanguage.mockReturnValue('en')
  })
})

describe('Layout — the sidebar as a rail (ai-trainer-ops#348)', () => {
  const sidebar = () => screen.getByRole('complementary', { name: 'Navigation menu' })

  it('collapses to a rail of icons from a button at its foot', async () => {
    renderLayout()
    expect(sidebar()).toHaveClass('w-56')
    const toggle = within(sidebar()).getByRole('button', { name: 'Collapse menu' })
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    await userEvent.click(toggle)
    expect(mockToggleSidebar).toHaveBeenCalledTimes(1)
  })

  it('keeps every entry named for screen readers and as a tooltip when narrow', () => {
    rail = true
    renderLayout()
    expect(sidebar()).toHaveClass('w-16')
    expect(screen.getByRole('main')).toHaveClass('md:ml-16')
    for (const name of ['Coach', 'Settings', 'Guide', 'Privacy policy', 'Legal notice']) {
      const link = within(sidebar()).getByRole('link', { name })
      expect(link).toHaveAttribute('title', name)
      expect(within(link).getByText(name)).toHaveClass('sr-only')
    }
    expect(within(sidebar()).getByRole('button', { name: 'Expert' })).toBeInTheDocument()
    expect(within(sidebar()).getByRole('button', { name: 'Sign out' })).toHaveAttribute('title', 'Sign out')
    const toggle = within(sidebar()).getByRole('button', { name: 'Expand menu' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
  })

  it('shows the labels and no tooltips when full', () => {
    renderLayout()
    const settings = within(sidebar()).getByRole('link', { name: 'Settings' })
    expect(settings).not.toHaveAttribute('title')
    expect(within(settings).getByText('Settings')).not.toHaveClass('sr-only')
    expect(screen.getByRole('main')).toHaveClass('md:ml-56')
  })

  it('glides for a moment, and not at all when the system asks for less motion', () => {
    renderLayout()
    expect(sidebar()).toHaveClass('transition-[width]', 'duration-150', 'motion-reduce:transition-none')
    expect(screen.getByRole('main')).toHaveClass('motion-reduce:transition-none')
  })
})
