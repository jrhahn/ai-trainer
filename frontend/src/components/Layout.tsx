import { useEffect, useRef, useState } from 'react'
import { Outlet, NavLink } from 'react-router-dom'
import { LayoutDashboard, Settings, Menu, X, Bike, SlidersHorizontal, CheckCircle, LogOut, User, LifeBuoy, ShieldCheck, Scale, BookOpen, ChevronsLeft, ChevronsRight, TrendingUp } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { useImportProgress } from '../hooks/useImportProgress'
import { usePlanTranslationSync } from '../hooks/usePlanTranslations'
import { usePlanAutoRebuild } from '../hooks/usePlanAutoRebuild'
import { usePlanRefreshOnReturn } from '../hooks/usePlanRefreshOnReturn'
import { useLegalContact } from '../hooks/useLegalContact'
import { useOverlayDismiss } from '../hooks/useOverlayDismiss'
import { useAppStore } from '../store/useAppStore'
import { useProfile } from '../queries/profile'
import type { UserProfile } from '../store/useAppStore'
import { signOut } from '../services/sessions'
import { useLanguage, useT } from '../i18n'

const navItems: { to: string; label: string; icon: LucideIcon; exact?: boolean; expertOnly?: boolean }[] = [
  { to: '/', label: 'Coach', icon: LayoutDashboard, exact: true },
  { to: '/progress', label: 'Progress', icon: TrendingUp, expertOnly: true },
  { to: '/settings', label: 'Settings', icon: Settings },
]

// The desktop sidebar as a narrow rail of icons (ai-trainer-ops#348): each label
// stays for screen readers and shows as the tooltip.
// `whitespace-nowrap`: a label does not wrap while the width glides.
const railLabel = (rail: boolean | undefined) => (rail ? 'sr-only' : 'whitespace-nowrap')
const railItem = (rail: boolean | undefined) => (rail ? 'justify-center px-0' : 'px-4')

function Brand({
  compact,
  rail,
  onNavigate,
  replace,
}: {
  compact?: boolean
  rail?: boolean
  onNavigate?: () => void
  replace?: boolean
}) {
  return (
    <NavLink
      to="/"
      end
      replace={replace}
      onClick={onNavigate}
      title={rail ? 'Train Like a Pro' : undefined}
      className={`flex min-h-10 items-center gap-2 rounded-lg focus:outline-hidden focus-visible:ring-2 focus-visible:ring-amber-400 ${
        rail ? 'justify-center' : ''
      }`}
    >
      <div className={`bg-amber-500 rounded-lg ${compact ? 'p-1' : 'p-1.5'}`}>
        <Bike size={compact ? 18 : 20} className="text-white" />
      </div>
      <span className={rail ? 'sr-only' : `whitespace-nowrap font-bold tracking-tight ${compact ? 'text-base' : 'text-base'}`}>
        Train Like a Pro
      </span>
    </NavLink>
  )
}

function NavLinks({ onClick, rail }: { onClick?: () => void; rail?: boolean }) {
  const t = useT()
  const isExpertMode = useAppStore((s) => s.isExpertMode)
  return (
    <nav className="flex flex-col gap-1 mt-6">
      {navItems.filter((item) => isExpertMode || !item.expertOnly).map(({ to, label, icon: Icon, exact }) => (
        <NavLink
          key={to}
          to={to}
          end={exact}
          // Only the drawer passes onClick: replace its history entry, so back
          // on the new page does not land on the old one (#338 A12).
          replace={!!onClick}
          onClick={onClick}
          title={rail ? t(label) : undefined}
          className={({ isActive }) =>
            `flex items-center gap-3 ${railItem(rail)} py-3 rounded-lg text-sm font-medium transition-colors ${
              isActive
                ? 'bg-amber-500 text-gray-950'
                : 'text-gray-300 hover:bg-white/10 hover:text-white'
            }`
          }
        >
          <Icon size={18} aria-hidden="true" />
          <span className={railLabel(rail)}>{t(label)}</span>
        </NavLink>
      ))}
    </nav>
  )
}

function ExpertToggle({
  isExpertMode,
  toggleExpertMode,
  rail,
}: {
  isExpertMode: boolean
  toggleExpertMode: () => void
  rail?: boolean
}) {
  const t = useT()
  return (
    <button
      onClick={toggleExpertMode}
      aria-pressed={isExpertMode}
      title={isExpertMode ? t('Expert mode ON — click to turn off') : t('Turn on Expert mode')}
      className={`w-full flex items-center gap-3 ${railItem(rail)} py-3 rounded-lg text-sm font-medium transition-colors ${
        isExpertMode
          ? 'bg-amber-500 text-gray-950'
          : 'text-gray-300 hover:bg-white/10 hover:text-white'
      }`}
    >
      <SlidersHorizontal size={18} aria-hidden="true" />
      <span className={railLabel(rail)}>{t('Expert')}</span>
    </button>
  )
}

/** Where to turn when something is broken, and the privacy page (ai-trainer-ops#15, #2).
 *  The problem link appears only when the server names a contact address. */
function HelpLinks({
  contactEmail,
  onNavigate,
  rail,
}: {
  contactEmail: string | null
  onNavigate?: () => void
  rail?: boolean
}) {
  const t = useT()
  const language = useLanguage()
  const linkClass = `w-full flex items-center gap-3 ${railItem(rail)} py-2 rounded-lg text-sm text-gray-400 hover:bg-white/10 hover:text-white transition-colors`
  return (
    <div className="border-t border-white/10 pt-2 mt-2">
      {/* The guide, with its "every day" part, also once signed in: two weeks
          without the owner standing next to the tester (review of 2026-11-01,
          ai-trainer-ops#338 F6). */}
      <NavLink
        to={language === 'de' ? '/anleitung' : '/guide'}
        replace={!!onNavigate}
        onClick={onNavigate}
        title={rail ? t('Guide') : undefined}
        className={linkClass}
      >
        <BookOpen size={16} aria-hidden="true" />
        <span className={railLabel(rail)}>{t('Guide')}</span>
      </NavLink>
      {contactEmail && (
        <a
          href={`mailto:${contactEmail}?subject=${encodeURIComponent(t('Problem with Train Like a Pro'))}`}
          title={rail ? t('Report a problem') : undefined}
          className={linkClass}
        >
          <LifeBuoy size={16} aria-hidden="true" />
          <span className={railLabel(rail)}>{t('Report a problem')}</span>
        </a>
      )}
      <NavLink to="/privacy" replace={!!onNavigate} onClick={onNavigate} title={rail ? t('Privacy policy') : undefined} className={linkClass}>
        <ShieldCheck size={16} aria-hidden="true" />
        <span className={railLabel(rail)}>{t('Privacy policy')}</span>
      </NavLink>
      <NavLink to="/impressum" replace={!!onNavigate} onClick={onNavigate} title={rail ? t('Legal notice') : undefined} className={linkClass}>
        <Scale size={16} aria-hidden="true" />
        <span className={railLabel(rail)}>{t('Legal notice')}</span>
      </NavLink>
    </div>
  )
}

function AccountBlock({
  userProfile,
  onLogout,
  rail,
}: {
  userProfile: UserProfile | null
  onLogout: () => void
  rail?: boolean
}) {
  const t = useT()
  return (
    <div className="border-t border-white/10 pt-2 mt-2">
      {userProfile?.name && (
        <div
          title={rail ? userProfile.name : undefined}
          className={`flex items-center gap-2 ${railItem(rail)} py-2 text-sm text-gray-400`}
        >
          <User size={16} className="shrink-0" aria-hidden="true" />
          <span className={rail ? 'sr-only' : 'truncate'}>{userProfile.name}</span>
        </div>
      )}
      <button
        onClick={onLogout}
        title={rail ? t('Sign out') : undefined}
        className={`w-full flex items-center gap-3 ${railItem(rail)} py-3 rounded-lg text-sm font-medium text-gray-300 hover:bg-white/10 hover:text-white transition-colors`}
      >
        <LogOut size={18} aria-hidden="true" />
        <span className={railLabel(rail)}>{t('Sign out')}</span>
      </button>
    </div>
  )
}

export default function Layout() {
  const t = useT()
  usePlanTranslationSync()
  // The plan follows the athlete's own changes, wherever they make them (ai-trainer-ops#206).
  usePlanAutoRebuild()
  // And it follows what changed while the app was out of sight: the nightly run,
  // a ride synced in the meantime (ai-trainer-ops#391 U10).
  usePlanRefreshOnReturn()
  const contactEmail = useLegalContact()?.contactEmail ?? null
  const [mobileOpen, setMobileOpen] = useState(false)
  const isExpertMode = useAppStore((s) => s.isExpertMode)
  const toggleExpertMode = useAppStore((s) => s.toggleExpertMode)
  const rail = useAppStore((s) => s.sidebarCollapsed)
  const toggleSidebar = useAppStore((s) => s.toggleSidebar)
  const userProfile = useProfile()
  const logout = useAppStore((s) => s.logout)

  const importProgress = useImportProgress()
  const prevStatusRef = useRef(importProgress.status)
  const [toast, setToast] = useState<string | null>(null)
  const drawerRef = useRef<HTMLElement>(null)

  const handleLogout = () => signOut(logout)

  useEffect(() => {
    if (prevStatusRef.current === 'running' && importProgress.status === 'done') {
      const n = importProgress.imported
      // Counted as activities, not rides: runs and gym sessions are imported
      // too (ai-trainer-ops#121).
      const imported = n === 1 ? t('1 activity imported') : t('{n} activities imported', { n })
      const skipped = importProgress.skipped
      setToast(
        skipped > 0
          ? t('History imported: {imported}, {skipped} skipped', { imported, skipped })
          : t('History imported: {imported}', { imported })
      )
      const id = setTimeout(() => setToast(null), 5000)
      return () => clearTimeout(id)
    }
    prevStatusRef.current = importProgress.status
  }, [importProgress.status, importProgress.imported, importProgress.skipped, t])

  // Body-scroll lock, focus trap, Escape and focus restore — shared with the
  // dashboard's calendar overlay so both behave the same way (#621).
  useOverlayDismiss(mobileOpen, () => setMobileOpen(false), drawerRef)

  return (
    <div className="flex min-h-screen bg-gray-100">
      {/* Desktop sidebar: full, or a narrow rail of icons the athlete chooses
          (ai-trainer-ops#348). It does not slide in from the edge on hover: next
          to the dashboard's left column that fired by accident, and nobody
          finds a menu that is not there. A short glide of the width, none when
          the system asks for less motion. */}
      <aside
        aria-label={t('Navigation menu')}
        className={`hidden md:flex flex-col ${rail ? 'w-16 px-2' : 'w-56 px-3'} bg-[#0f1116] text-white py-5 fixed inset-y-0 left-0 z-30 overflow-x-hidden overflow-y-auto transition-[width] duration-150 motion-reduce:transition-none`}
      >
        <div className={rail ? 'mb-2' : 'px-2 mb-2'}>
          <Brand rail={rail} />
        </div>
        <NavLinks rail={rail} />
        <div className={`mt-auto pt-4 ${rail ? '' : 'px-1'}`}>
          <ExpertToggle isExpertMode={isExpertMode} toggleExpertMode={toggleExpertMode} rail={rail} />
          <HelpLinks contactEmail={contactEmail} rail={rail} />
          <AccountBlock userProfile={userProfile} onLogout={handleLogout} rail={rail} />
          <button
            type="button"
            onClick={toggleSidebar}
            aria-expanded={!rail}
            title={rail ? t('Expand menu') : t('Collapse menu')}
            className={`mt-2 w-full flex items-center gap-3 ${railItem(rail)} py-2 rounded-lg text-sm text-gray-400 hover:bg-white/10 hover:text-white transition-colors`}
          >
            {rail ? <ChevronsRight size={16} aria-hidden="true" /> : <ChevronsLeft size={16} aria-hidden="true" />}
            <span className={railLabel(rail)}>{rail ? t('Expand menu') : t('Collapse menu')}</span>
          </button>
        </div>
      </aside>

      {/* Mobile top bar */}
      <div className="md:hidden fixed top-0 left-0 right-0 z-40 bg-[#0f1116] text-white flex items-center justify-between px-4 h-14">
        <Brand compact replace={mobileOpen} onNavigate={() => setMobileOpen(false)} />
        <div className="flex items-center gap-1">
          <button
            onClick={toggleExpertMode}
            title={isExpertMode ? t('Expert mode ON') : t('Expert mode OFF')}
            className={`inline-flex min-h-10 min-w-10 items-center justify-center rounded-lg transition-colors ${
              isExpertMode ? 'bg-amber-500 text-gray-950' : 'text-gray-300 hover:bg-white/10'
            }`}
            aria-label={t('Toggle expert mode')}
            aria-pressed={isExpertMode}
          >
            <SlidersHorizontal size={18} />
          </button>
          <button
            onClick={() => setMobileOpen(!mobileOpen)}
            className="inline-flex min-h-10 min-w-10 items-center justify-center rounded-lg hover:bg-white/10"
            aria-label={t('Toggle menu')}
            aria-expanded={mobileOpen}
          >
            {mobileOpen ? <X size={22} /> : <Menu size={22} />}
          </button>
        </div>
      </div>

      {/* Mobile drawer */}
      {mobileOpen && (
        <div className="md:hidden fixed inset-0 z-30" onClick={() => setMobileOpen(false)}>
          <div className="absolute inset-0 bg-black/50" />
          <aside
            ref={drawerRef}
            role="dialog"
            aria-modal="true"
            aria-label={t('Navigation menu')}
            className="absolute top-14 left-0 bottom-0 w-56 bg-[#0f1116] text-white px-3 py-4 flex flex-col"
            onClick={(e) => e.stopPropagation()}
          >
            <NavLinks onClick={() => setMobileOpen(false)} />
            {/* Named in the menu too: on a phone the header shows only its
                icon (review of 2026-12-20, ai-trainer-ops#391 U9). */}
            <div className="mt-2">
              <ExpertToggle isExpertMode={isExpertMode} toggleExpertMode={toggleExpertMode} />
            </div>
            <div className="mt-auto px-1 pt-4">
              <HelpLinks contactEmail={contactEmail} onNavigate={() => setMobileOpen(false)} />
              <AccountBlock userProfile={userProfile} onLogout={handleLogout} />
            </div>
          </aside>
        </div>
      )}

      {/* Main content. `min-w-0`: a flex item is otherwise as wide as its widest
          unbreakable line, so a long activity name pushed the page past a
          phone's width instead of being cut short by its `truncate`. */}
      <main
        className={`flex-1 min-w-0 ${rail ? 'md:ml-16' : 'md:ml-56'} pt-14 md:pt-0 min-h-screen transition-[margin] duration-150 motion-reduce:transition-none`}
      >
        <div className="p-4 md:p-8 max-w-6xl mx-auto">
          <Outlet />
        </div>
      </main>

      {/* Import complete toast */}
      {toast && (
        <div className="fixed bottom-6 right-6 z-50 flex items-center gap-2 bg-gray-900 text-white text-sm font-medium px-4 py-3 rounded-xl shadow-lg animate-fade-in">
          <CheckCircle size={16} className="text-green-400 shrink-0" />
          {toast}
          <button
            onClick={() => setToast(null)}
            className="ml-2 text-gray-400 hover:text-white text-xs"
            aria-label={t('Dismiss')}
          >
            <X size={14} aria-hidden="true" />
          </button>
        </div>
      )}
    </div>
  )
}
