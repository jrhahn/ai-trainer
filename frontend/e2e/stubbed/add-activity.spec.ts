/**
 * Entering an activity no plan day holds (ai-trainer-ops#47), in the browser.
 *
 * The unit tests pin the dialog and the list with the network mocked; this is
 * the one place the whole loop runs — dialog, route, load chain, the list the
 * dashboard draws from it. It found the bug it now guards: two runs entered on
 * one day were one activity, merged twice over, once by the importer's fuzzy
 * match on the server and once by the dashboard's on the client.
 */

import { expect, test, type ConsoleMessage, type Page } from '@playwright/test'

function newAthlete() {
  const stamp = `${Date.now()}-${Math.floor(Math.random() * 1e6)}`
  return {
    name: 'Robin Entry',
    email: `e2e-entry-${stamp}@aitrainer-e2e.com`,
    password: 'Str0ng!Passw0rd',
  }
}

function watchConsole(page: Page): string[] {
  const errors: string[] = []
  page.on('console', (message: ConsoleMessage) => {
    if (message.type() === 'error') errors.push(message.text())
  })
  page.on('pageerror', (error) => errors.push(`pageerror: ${error.message}`))
  return errors
}

async function onboard(page: Page, athlete: ReturnType<typeof newAthlete>) {
  await page.goto('/register')
  await page.getByPlaceholder('Your name').fill(athlete.name)
  await page.getByPlaceholder('you@example.com').fill(athlete.email)
  await page.getByPlaceholder('Strong password').fill(athlete.password)
  await page.getByPlaceholder('Repeat your password').fill(athlete.password)
  // Health data need explicit consent (ai-trainer-ops#2).
  await page.getByRole('checkbox', { name: /privacy policy/i }).check()
  await page.getByRole('button', { name: 'Create Account' }).click()
  await expect(page.getByText(`Welcome, ${athlete.name}!`).first()).toBeVisible({ timeout: 30_000 })
  for (let step = 0; step < 4; step++) {
    if (step === 2) {
      // Every weekday a training day, so today's stub ride stays a ride: on the
      // sign-up plan a session on another day becomes rest (ai-trainer-ops#234).
      const days = page.getByRole('group', { name: 'Days you can train' })
      for (const day of ['Mon', 'Wed', 'Fri']) {
        await days.getByRole('button', { name: day, exact: true }).click()
      }
      await expect(days.getByRole('button', { pressed: true })).toHaveCount(7)
    }
    // Step 4 opens on intervals.icu for a new account (ai-trainer-ops#213).
    if (step === 3) await page.getByRole('button', { name: 'enter sessions myself', exact: false }).click()
    await page.getByRole('button', { name: /^continue$/i }).first().click()
  }
  await page.getByRole('button', { name: /generate my 14-day training plan/i }).click()
  await expect(page.getByTestId('today-bar')).toBeVisible({
    timeout: 60_000,
  })
}

async function enterRun(page: Page, minutes: string) {
  // Behind the "+" beside the chat input (ai-trainer-ops#353).
  await page.getByRole('button', { name: 'Add an activity or a race' }).click()
  await page.getByRole('button', { name: /add activity/i }).click()
  const dialog = page.getByRole('heading', { name: 'Log an activity' })
  await expect(dialog).toBeVisible()
  await page.getByRole('button', { name: /^running$/i }).click()
  await page.getByLabel('Duration (minutes)').fill(minutes)
  await page.getByRole('button', { name: 'Save session' }).click()
  await expect(dialog).toHaveCount(0)
}

test('two runs entered on one day are two activities, and one can go again', async ({ page }) => {
  const errors = watchConsole(page)
  await onboard(page, newAthlete())

  await enterRun(page, '45')
  await enterRun(page, '30')

  const entries = page.getByText('Entered by you')
  await expect(entries).toHaveCount(2)

  // A run entered on a ride day is not the ride. It used to tick the planned
  // session "Done" and ask "Recovery? Tempo? VO2max?" about itself.
  await expect(page.getByText('Done', { exact: true })).toHaveCount(0)
  await expect(page.getByText(/was Recovery/)).toHaveCount(0)

  // Correct one of them: the duration changes in place, no third entry. Both
  // are items in the coach feed since ai-trainer-ops#351.
  await page.getByRole('button', { name: /edit the running you entered/i }).first().click()
  await expect(page.getByRole('heading', { name: 'Edit activity' })).toBeVisible()
  await page.getByLabel('Duration (minutes)').fill('75')
  await page.getByRole('button', { name: 'Save changes' }).click()
  await expect(page.getByRole('heading', { name: 'Edit activity' })).toHaveCount(0)
  await expect(page.getByText('1 h 15 min')).toBeVisible()
  await expect(entries).toHaveCount(2)

  page.once('dialog', (dialog) => void dialog.accept())
  await page.getByRole('button', { name: /delete the running you entered/i }).first().click()
  await expect(entries).toHaveCount(1)

  // And it is gone on the server too, not just from the list.
  await page.reload()
  await expect(page.getByText('Entered by you')).toHaveCount(1)

  expect(errors, `console errors: ${errors.join(' | ')}`).toEqual([])
})

/** Half an hour of track, ten seconds apart, long past: no heart rate, no power. */
function gpxTrack(): string {
  const start = Date.parse('2026-09-01T07:00:00Z')
  const points = Array.from({ length: 181 }, (_, i) => {
    const time = new Date(start + i * 10_000).toISOString().replace('.000Z', 'Z')
    return `<trkpt lat="${(47.99 + i * 0.0007).toFixed(6)}" lon="7.85"><time>${time}</time></trkpt>`
  }).join('')
  return `<?xml version="1.0"?><gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>${points}</trkseg></trk></gpx>`
}

test('a GPX export comes in, saying what its load rests on, inside the same dialog (ai-trainer-ops#311)', async ({ page }) => {
  // Refused with the way forward since #48; imported with an estimated load since #311.
  const errors = watchConsole(page)
  await onboard(page, newAthlete())

  // Behind the "+" beside the chat input (ai-trainer-ops#353).
  await page.getByRole('button', { name: 'Add an activity or a race' }).click()
  await page.getByRole('button', { name: /add activity/i }).click()
  await page.getByRole('tab', { name: 'Upload a file' }).click()
  await page.locator('input[type="file"]').setInputFiles({
    name: 'morning-ride.gpx',
    mimeType: 'application/gpx+xml',
    buffer: Buffer.from(gpxTrack()),
  })

  await expect(page.getByText('1 imported')).toBeVisible()
  await expect(
    page.getByText('Load estimated from the duration only: the file has neither power nor heart rate.')
  ).toBeVisible()
  expect(errors, `console errors: ${errors.join(' | ')}`).toEqual([])
})

