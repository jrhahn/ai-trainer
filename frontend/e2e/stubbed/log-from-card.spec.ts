/**
 * Logging today's session from the dashboard card (ai-trainer-ops#52).
 *
 * Three clicks deep before: "Calendar", the calendar, the day, then the form.
 * Now one tap on the card, the form, and the card says done — and stays done
 * after a reload, which is the part only the real stack can show.
 */

import { expect, test, type ConsoleMessage, type Page } from '@playwright/test'

function newAthlete() {
  const stamp = `${Date.now()}-${Math.floor(Math.random() * 1e6)}`
  return {
    name: 'Robin Card',
    email: `e2e-card-${stamp}@aitrainer-e2e.com`,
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

test("today's session is logged from the card and stays done", async ({ page }) => {
  const errors = watchConsole(page)
  await onboard(page, newAthlete())

  // The day's card is in the Today bar, opened (ai-trainer-ops#353).
  await page.getByTestId('today-bar').getByRole('button').first().click()
  await page.getByRole('button', { name: 'Log it' }).first().click()
  await page.getByRole('button', { name: 'Save session' }).click()

  // The card ticks at once, before the server has the log; the form closes
  // once it does. A reload in between read the day before the save had
  // committed, and nothing reads it again (ai-trainer-ops#161: 4 of 30 runs
  // locally, the log itself stored every time).
  await expect(page.getByRole('heading', { name: 'Log an activity' })).toHaveCount(0)
  await expect(page.getByText('Done', { exact: true }).first()).toBeVisible()
  await expect(page.getByRole('button', { name: 'Log it' })).toHaveCount(0)

  await page.reload()
  await page.getByTestId('today-bar').getByRole('button').first().click()
  await expect(page.getByText('Done', { exact: true }).first()).toBeVisible()

  expect(errors, `console errors: ${errors.join(' | ')}`).toEqual([])
})
