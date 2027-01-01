/**
 * Heart-rate zones in Settings and on a session (ai-trainer-ops#449).
 *
 * The backend tests prove where the zones come from. This spec shows what a
 * browser shows, in German: a new athlete who enters a maximum gets rough zones
 * that say so; the same answer with zones from rides drops the word, in Settings
 * and on the session of the day. A new account has no rides, so the second part
 * puts them into the server's answer. It attaches a screenshot of each step, and
 * writes them to `HEART_RATE_ZONES_SHOTS` when that names a directory.
 */

import { join } from 'node:path'
import { expect, test, type Locator, type Page, type TestInfo } from '@playwright/test'

test.use({ locale: 'de-DE' })

async function onboard(page: Page) {
  const stamp = `${Date.now()}-${Math.floor(Math.random() * 1e6)}`
  await page.goto('/register')
  await page.getByPlaceholder('Dein Name').fill('Hanna Herz')
  await page.getByPlaceholder('du@example.com').fill(`e2e-zones-${stamp}@aitrainer-e2e.com`)
  await page.getByPlaceholder('Sicheres Passwort').fill('Str0ng!Passw0rd')
  await page.getByPlaceholder('Passwort wiederholen').fill('Str0ng!Passw0rd')
  await page.getByRole('checkbox', { name: /Datenschutzerklärung/ }).check()
  await page.getByRole('button', { name: 'Konto erstellen' }).click()
  await expect(page.getByText('Willkommen, Hanna Herz!').first()).toBeVisible({ timeout: 30_000 })
  const next = page.getByRole('button', { name: /^weiter$/i }).first()
  for (let step = 0; step < 10 && (await next.isVisible()); step++) {
    if (step === 3) await page.getByRole('button', { name: 'Erst mal ohne', exact: false }).click()
    await next.click()
  }
  await page.getByRole('button', { name: 'Meinen 14-Tage-Trainingsplan erstellen' }).click()
  await expect(page.getByTestId('today-bar')).toBeVisible({ timeout: 60_000 })
}

/** The dashboard with today's session unfolded. */
async function openToday(page: Page): Promise<Locator> {
  await page.goto('/')
  const bar = page.getByTestId('today-bar')
  await bar.getByRole('button', { name: /Lockere Ausdauerfahrt/ }).first().click({ timeout: 30_000 })
  return bar
}

async function shoot(target: Locator, name: string, testInfo: TestInfo) {
  const dir = process.env.HEART_RATE_ZONES_SHOTS
  const path = dir ? join(dir, `${name}-${testInfo.project.name}.png`) : testInfo.outputPath(`${name}.png`)
  await target.scrollIntoViewIfNeeded()
  const body = await target.screenshot({ path })
  await testInfo.attach(name, { body, contentType: 'image/png' })
}

/** Changes the server's answer to GET `path` before the app reads it. */
async function answer(page: Page, path: RegExp, change: (body: Record<string, unknown>) => void) {
  await page.route(path, async (route) => {
    if (route.request().method() !== 'GET') return route.fallback()
    const response = await route.fetch()
    const body = await response.json()
    change(body)
    await route.fulfill({ response, json: body })
  })
}

test('zones are rough until they come from the athlete’s rides', async ({ page }, testInfo) => {
  await onboard(page)
  await page.goto('/settings')
  const zones = page.getByTestId('heart-rate-zones')
  await expect(page.getByLabel(/^Maximale Herzfrequenz/)).toBeVisible()
  await expect(zones).toHaveCount(0)

  await page.getByLabel(/^Maximale Herzfrequenz/).fill('184')
  await page.getByLabel(/^Maximale Herzfrequenz/).blur()
  await expect(zones).toContainText('110–129 Schläge/min')
  await expect(zones).toContainText('Grob: feste Anteile deiner maximalen Herzfrequenz.')
  await expect(zones).toContainText('Bisher sind es 0.')
  await shoot(zones.locator('..'), '1-settings-rough', testInfo)

  // An endurance ride today, whatever the stub planned.
  const today = await page.evaluate(() => new Date().toLocaleDateString('sv-SE'))
  let target = { low: 110, high: 129 }
  await answer(page, /\/users\/me\/plan(\?.*)?$/, (body) => {
    const rest = (body.plan as { date: string }[]).filter((day) => day.date !== today)
    body.plan = [
      {
        date: today,
        sport: 'cycling',
        workoutType: 'endurance',
        title: 'Lockere Ausdauerfahrt',
        description: 'Fahr 90 Minuten locker und gleichmäßig.',
        durationMinutes: 90,
        targetPower: { low: 132, high: 180 },
        targetHeartRate: target,
      },
      ...rest,
    ]
  })
  const rough = await openToday(page)
  await expect(rough).toContainText('110–129 Schläge/min (grob)')
  await shoot(rough, '2-session-rough', testInfo)

  target = { low: 141, high: 152 }
  await answer(page, /\/users\/me(\?.*)?$/, (body) => {
    const edges = [0, 141, 152, 160, 168, 184]
    body.heartRateZones = {
      source: 'rides',
      reason: null,
      rides: 8,
      ridesNeeded: 6,
      ownStated: false,
      zones: edges.slice(1).map((high, i) => ({ low: edges[i], high })),
    }
  })
  const own = await openToday(page)
  await expect(own).toContainText('141–152 Schläge/min')
  await expect(own).not.toContainText('(grob)')
  await shoot(own, '3-session-from-rides', testInfo)

  await page.goto('/settings')
  await expect(zones).toContainText('Aus 8 deiner eigenen Fahrten')
  await expect(zones).not.toContainText('Grob')
  await shoot(zones.locator('..'), '4-settings-from-rides', testInfo)
})

test('a heart rate given in the chat holds the app back until Settings undoes it', async ({ page }, testInfo) => {
  await onboard(page)
  await page.goto('/settings')
  await page.getByLabel(/^Maximale Herzfrequenz/).fill('184')
  await page.getByLabel(/^Maximale Herzfrequenz/).blur()
  const zones = page.getByTestId('heart-rate-zones')
  await expect(zones).toBeVisible()

  await page.goto('/')
  await page.getByPlaceholder(/Frag deinen Coach/).fill('Ich darf laut Kardiologin nur bis 130 Puls.')
  await page.getByPlaceholder(/Frag deinen Coach/).press('Enter')
  await expect(page.getByText(/Deine eigenen Pulswerte gehen vor/).first()).toBeVisible({ timeout: 30_000 })

  await page.goto('/settings')
  const again = zones.getByRole('button', { name: 'App soll wieder Herzfrequenz-Ziele setzen' })
  await expect(again).toBeVisible()
  await shoot(zones.locator('..'), '5-settings-own-figures', testInfo)
  await again.click()
  await expect(again).toHaveCount(0)
  // Kept by the server, not only gone from the screen.
  await page.reload()
  await expect(zones).toContainText('110–129 Schläge/min')
  await expect(again).toHaveCount(0)
  await shoot(zones.locator('..'), '6-settings-own-figures-undone', testInfo)
})
