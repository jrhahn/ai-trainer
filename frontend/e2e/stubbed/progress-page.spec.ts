/**
 * The progress page: the fitness curve and the Efficiency Factor over 12
 * months, in expert mode only (ai-trainer-ops#400).
 *
 * The backend tests prove which rides come back. This spec runs what a browser
 * sees, in German: no menu entry and no page without expert mode; with it, the
 * entry in the desktop sidebar or the phone menu; both cards on the page, a
 * break of several weeks as a gap in the curve, and neither card in "Kalender &
 * Saison". The figures are invented and answered here, since a stubbed account
 * has no year of rides. It attaches a screenshot of the page and of the menu,
 * and writes them to `PROGRESS_PAGE_SHOTS` when that names a directory.
 */

import { join } from 'node:path'
import { expect, test, type Page, type TestInfo } from '@playwright/test'

// German, as the owner sees it.
test.use({ locale: 'de-DE' })

const DAY_MS = 24 * 60 * 60 * 1000

function newAthlete() {
  const stamp = `${Date.now()}-${Math.floor(Math.random() * 1e6)}`
  return {
    name: 'Kim Kurve',
    email: `e2e-progress-${stamp}@aitrainer-e2e.com`,
    password: 'Str0ng!Passw0rd',
  }
}

async function onboard(page: Page, athlete: ReturnType<typeof newAthlete>) {
  await page.goto('/register')
  await page.getByPlaceholder('Dein Name').fill(athlete.name)
  await page.getByPlaceholder('du@example.com').fill(athlete.email)
  await page.getByPlaceholder('Sicheres Passwort').fill(athlete.password)
  await page.getByPlaceholder('Passwort wiederholen').fill(athlete.password)
  await page.getByRole('checkbox', { name: /Datenschutzerklärung/ }).check()
  await page.getByRole('button', { name: 'Konto erstellen' }).click()
  await expect(page.getByText(`Willkommen, ${athlete.name}!`).first()).toBeVisible({ timeout: 30_000 })
  const next = page.getByRole('button', { name: /^weiter$/i }).first()
  for (let step = 0; step < 10 && (await next.isVisible()); step++) {
    // Step 4 preselects nothing for a new account (ai-trainer-ops#391 U7).
    if (step === 3) await page.getByRole('button', { name: 'Erst mal ohne', exact: false }).click()
    await next.click()
  }
  await page.getByRole('button', { name: 'Meinen 14-Tage-Trainingsplan erstellen' }).click()
  await expect(page.getByTestId('today-bar')).toBeVisible({ timeout: 60_000 })
}

function daysAgo(days: number): string {
  return new Date(Date.now() - days * DAY_MS).toISOString().slice(0, 10)
}

/** Invented comparable rides: two a week or so, none for seven weeks. */
const RIDE_DAYS = Array.from({ length: 80 }, (_, i) => 360 - Math.round(i * 4.5)).filter(
  (days) => days >= 3 && (days > 190 || days < 141),
)

async function answerWithAYear(page: Page) {
  const points = RIDE_DAYS.map((days, i) => ({
    date: daysAgo(days),
    ef: Number((1.42 + (360 - days) * 0.0005 - (days < 141 ? 0.06 : 0) + Math.sin(i * 2.1) * 0.03).toFixed(3)),
  }))
  await page.route('**/api/v1/users/me/efficiency-factor', (route) =>
    route.fulfill({
      json: {
        points,
        recentMedian: 1.55,
        previousMedian: 1.48,
        recentRides: 6,
        previousRides: 6,
        change: 0.0473,
        direction: 'rising',
        windowDays: 28,
        minRidesPerWindow: 3,
        afterIllness: false,
        healthNote: null,
      },
    }),
  )
  const snapshots = Array.from({ length: 52 }, (_, i) => {
    const ctl = 45 + 15 * Math.sin(i / 8)
    const atl = ctl + 10 * Math.sin(i / 2)
    return {
      recordedAt: `${daysAgo(360 - i * 7)}T08:00:00Z`,
      ftp: 240 + Math.floor(i / 13) * 5,
      ctl: Number(ctl.toFixed(1)),
      atl: Number(atl.toFixed(1)),
      tsb: Number((ctl - atl).toFixed(1)),
      source: 'strava_analysis',
    }
  })
  await page.route('**/api/v1/users/me/metrics-history', (route) => route.fulfill({ json: { snapshots } }))
}

async function shoot(page: Page, name: string, testInfo: TestInfo, fullPage: boolean) {
  const dir = process.env.PROGRESS_PAGE_SHOTS
  const path = dir ? join(dir, `${name}-${testInfo.project.name}.png`) : testInfo.outputPath(`${name}.png`)
  const body = await page.screenshot({ path, fullPage })
  await testInfo.attach(name, { body, contentType: 'image/png' })
}

test('the progress page is there in expert mode only, with a year of the Efficiency Factor', async ({
  page,
}, testInfo) => {
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  const phone = (page.viewportSize()?.width ?? 0) < 500
  await onboard(page, newAthlete())
  await answerWithAYear(page)

  const openMenu = async () => {
    if (phone) await page.getByRole('button', { name: 'Menü umschalten' }).click()
  }
  const entry = page.getByRole('link', { name: 'Fortschritt', exact: true })

  // Without expert mode: no entry, and the address leads to the coach.
  await page.goto('/progress')
  await expect(page.getByTestId('today-bar')).toBeVisible({ timeout: 30_000 })
  expect(new URL(page.url()).pathname).toBe('/')
  await openMenu()
  await expect(page.getByRole('link', { name: 'Einstellungen' })).toBeVisible()
  await expect(entry).toHaveCount(0)

  // With it: the entry, and the page behind it.
  await page.getByRole('button', { name: 'Experte', exact: true }).click()
  await expect(entry).toBeVisible()
  await shoot(page, 'menu', testInfo, false)
  await entry.click()
  await expect(page.getByRole('heading', { level: 1, name: 'Fortschritt' })).toBeVisible()
  expect(new URL(page.url()).pathname).toBe('/progress')
  await expect(page.getByRole('heading', { name: 'Fitnessverlauf' })).toBeVisible()
  const curve = page.getByLabel('Effizienzfaktor pro vergleichbarer Fahrt')
  await expect(curve).toBeVisible()
  await expect(curve.locator('circle')).toHaveCount(RIDE_DAYS.length)
  // The seven weeks without a ride: two stretches, a seventh of the width apart.
  await expect(curve.locator('polyline')).toHaveCount(2)
  const x = await curve.locator('circle').evaluateAll((dots) => dots.map((dot) => Number(dot.getAttribute('cx'))))
  expect(Math.max(...x.slice(1).map((value, i) => value - x[i]))).toBeGreaterThan(45)
  const sideways = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  )
  expect(sideways, 'the page should not scroll sideways').toBeLessThanOrEqual(0)
  await shoot(page, 'progress', testInfo, true)

  // A bookmark opens it too, and the dialog no longer holds the two cards.
  await page.reload()
  await expect(curve).toBeVisible({ timeout: 30_000 })
  await page.goto('/')
  await page.getByTestId('today-bar').getByRole('button').first().click()
  await page.getByRole('button', { name: 'Kalender & Saison' }).click()
  const dialog = page.getByRole('dialog', { name: 'Kalender & Saison' })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('heading', { name: 'Fitnessverlauf' })).toHaveCount(0)
  await expect(dialog.getByRole('heading', { name: 'Effizienzfaktor (EF)' })).toHaveCount(0)

  expect(errors).toEqual([])
})
