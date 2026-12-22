/**
 * A power meter that read wrong for a period, corrected in expert mode
 * (ai-trainer-ops#399).
 *
 * The backend tests prove the arithmetic and the recompute. This spec runs the
 * loop a browser sees, in German: the setting is not there without expert
 * mode; an entry for one kind of bike leaves the other alone; an entry that
 * covers a stored ride marks it on its day with what was measured; deleting
 * the entry takes the mark away. The second test chooses the correction on the
 * ride itself (ai-trainer-ops#403). It attaches a screenshot of each step, and
 * writes them to `POWER_CORRECTION_SHOTS` when that names a directory.
 */

import { join } from 'node:path'
import { expect, test, type ConsoleMessage, type Locator, type Page, type TestInfo } from '@playwright/test'

// German, as the owner sees it: the interface and the browser's date fields.
test.use({ locale: 'de-DE' })

function newAthlete() {
  const stamp = `${Date.now()}-${Math.floor(Math.random() * 1e6)}`
  return {
    name: 'Pat Power',
    email: `e2e-power-${stamp}@aitrainer-e2e.com`,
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

/** A local calendar date `days` before today, as the date input takes it. */
function daysAgo(days: number): string {
  const d = new Date()
  d.setDate(d.getDate() - days)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

/** Half an hour at a steady 300 W on `day`, ten seconds apart. */
function gpxRide(day: string): string {
  const start = Date.parse(`${day}T07:00:00Z`)
  const points = Array.from({ length: 181 }, (_, i) => {
    const time = new Date(start + i * 10_000).toISOString().replace('.000Z', 'Z')
    return (
      `<trkpt lat="${(47.99 + i * 0.0007).toFixed(6)}" lon="7.85"><time>${time}</time>` +
      '<extensions><power>300</power></extensions></trkpt>'
    )
  }).join('')
  return `<?xml version="1.0"?><gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>${points}</trkseg></trk></gpx>`
}

async function shoot(target: Locator, name: string, testInfo: TestInfo) {
  const dir = process.env.POWER_CORRECTION_SHOTS
  const path = dir ? join(dir, `${name}-${testInfo.project.name}.png`) : testInfo.outputPath(`${name}.png`)
  await target.scrollIntoViewIfNeeded()
  const body = await target.screenshot({ path })
  await testInfo.attach(name, { body, contentType: 'image/png' })
}

/** Upload one ride with power on `day`: a GPX export books as a bike ride. */
async function uploadRide(page: Page, day: string) {
  await page.getByRole('button', { name: 'Aktivität oder Rennen eintragen' }).click()
  await page.getByRole('button', { name: /Aktivität hinzufügen/i }).click()
  await page.getByRole('tab', { name: 'Datei hochladen' }).click()
  await page.locator('input[type="file"]').setInputFiles({
    name: 'steady-ride.gpx',
    mimeType: 'application/gpx+xml',
    buffer: Buffer.from(gpxRide(day)),
  })
  await expect(page.getByText('1 importiert')).toBeVisible()
}

test('a period of wrong power is entered, marks the ride it covers, and comes off again', async ({
  page,
}, testInfo) => {
  const errors = watchConsole(page)
  await onboard(page, newAthlete())
  const rideDay = daysAgo(20)

  await uploadRide(page, rideDay)

  await page.goto('/settings')
  const activities = page.locator('#settings-activities')
  // Not without expert mode.
  await expect(activities.getByRole('heading', { name: 'Powermeter-Korrektur' })).toHaveCount(0)
  await page.getByRole('button', { name: /^(Experte|Expertenmodus umschalten)$/ }).click()
  const card = activities.locator('section', { has: page.getByRole('heading', { name: 'Powermeter-Korrektur' }) })
  await expect(card.getByText('Keine Korrekturen eingetragen.')).toBeVisible()
  await shoot(card, '1-power-correction-empty', testInfo)

  // The mountain bike read 18 % too much until a date; the start is open.
  await card.getByRole('button', { name: 'Korrektur hinzufügen' }).click()
  await card.getByRole('button', { name: 'Mountainbike' }).click()
  await card.getByLabel('Bis einschließlich').fill('2026-07-10')
  await card.getByLabel('Abweichung in Prozent').fill('18')
  await expect(card.getByText('Gemessene 300 W zählen als 254 W.')).toBeVisible()
  await shoot(card, '2a-power-correction-form', testInfo)
  await card.getByRole('button', { name: 'Speichern und neu berechnen' }).click()
  const list = card.getByRole('list', { name: 'Powermeter-Korrekturen' })
  await expect(list).toContainText('Mountainbike, bis 10. Juli 2026: der Powermeter zeigte 18 % zu viel an')
  // The uploaded ride is no mountain-bike ride: nothing to recalculate.
  await expect(card.getByText('0 Fahrten neu berechnet.')).toBeVisible()
  await shoot(card, '2-power-correction-mtb-entry', testInfo)

  // Another period for the other bikes, which covers the uploaded ride.
  await card.getByRole('button', { name: 'Korrektur hinzufügen' }).click()
  await card.getByRole('button', { name: /^Andere Räder/ }).click()
  await card.getByLabel('Von (optional)').fill(daysAgo(30))
  await card.getByLabel('Bis einschließlich').fill(daysAgo(10))
  await card.getByLabel('Abweichung in Prozent').fill('18')
  await card.getByRole('button', { name: 'Speichern und neu berechnen' }).click()
  await expect(card.getByText('1 Fahrt neu berechnet.')).toBeVisible()
  await expect(list.getByRole('listitem')).toHaveCount(2)

  // The ride's day marks it, with what the meter measured.
  await page.goto(`/workout/${rideDay}`)
  const day = page.locator('section', { hasText: 'Was du an diesem Tag gemacht hast' })
  const mark = day.getByText(
    'Leistung korrigiert: Der Powermeter zeigte 18 % zu viel an. Gemessen NP 300 W, gewertet 254 W. ' +
      'Das kommt aus einem Zeitraum in den Einstellungen.',
  )
  await expect(mark).toBeVisible()
  await shoot(day, '3-ride-marked-corrected', testInfo)

  // Deleted, the ride counts as measured again.
  await page.goto('/settings')
  page.once('dialog', (dialog) => void dialog.accept())
  await list
    .getByRole('listitem')
    .filter({ hasText: 'Andere Räder' })
    .getByRole('button', { name: /löschen$/ })
    .click()
  await expect(list.getByRole('listitem')).toHaveCount(1)
  await expect(card.getByText('1 Fahrt neu berechnet.')).toBeVisible()
  await page.goto(`/workout/${rideDay}`)
  await expect(day.getByText(/^Leistung korrigiert/)).toHaveCount(0)

  expect(errors, `console errors: ${errors.join(' | ')}`).toEqual([])
})

test('one ride is corrected by itself, switched off and handed back (ai-trainer-ops#403)', async ({
  page,
}, testInfo) => {
  const errors = watchConsole(page)
  await onboard(page, newAthlete())
  const rideDay = daysAgo(20)
  await uploadRide(page, rideDay)

  // No upload names a bike or a power meter, only intervals.icu does: the rides
  // are answered as if it had.
  await page.route('**/users/me/ride-metrics-history*', async (route) => {
    const response = await route.fetch()
    const body = await response.json()
    for (const ride of body.rides) ride.equipment = { bike: 'Testrad Zebra', powerMeter: 'Testmeter Quokka' }
    await route.fulfill({ response, json: body })
  })

  const day = page.locator('section', { hasText: 'Was du an diesem Tag gemacht hast' })
  await page.goto(`/workout/${rideDay}`)
  await expect(day).toBeVisible()
  // Not without expert mode.
  await expect(day.getByRole('button', { name: /^Leistung korrigieren/ })).toHaveCount(0)
  await expect(day.getByText(/Testrad/)).toHaveCount(0)
  await page.goto('/settings')
  await page.getByRole('button', { name: /^(Experte|Expertenmodus umschalten)$/ }).click()

  await page.goto(`/workout/${rideDay}`)
  await expect(day.getByText('Rad: Testrad Zebra')).toBeVisible()
  await expect(day.getByText('Powermeter: Testmeter Quokka')).toBeVisible()
  await expect(day.getByText('Leistung nicht korrigiert: Es zählt, was gemessen wurde.')).toBeVisible()
  await shoot(day, '4-ride-without-a-choice', testInfo)

  await day.getByRole('button', { name: /^Leistung korrigieren/ }).click()
  await day.getByLabel('Abweichung in Prozent').fill('10')
  await expect(day.getByText('Gemessene 300 W zählen als 273 W.')).toBeVisible()
  await shoot(day, '5-choice-being-entered', testInfo)
  await day.getByRole('button', { name: 'Speichern und neu berechnen' }).click()
  await expect(
    day.getByText(
      'Leistung nur für diese Fahrt korrigiert: Der Powermeter zeigte 10 % zu viel an. Gemessen NP 300 W, gewertet 273 W.',
    ),
  ).toBeVisible()
  await shoot(day, '6-ride-with-its-own-correction', testInfo)

  await day.getByRole('button', { name: /^Korrektur ändern/ }).click()
  await day.getByRole('button', { name: 'Nicht korrigieren' }).click()
  await day.getByRole('button', { name: 'Speichern und neu berechnen' }).click()
  await expect(
    day.getByText('Leistungskorrektur für diese Fahrt ausgeschaltet: Es zählt, was gemessen wurde.'),
  ).toBeVisible()
  await shoot(day, '7-ride-not-corrected', testInfo)

  // It holds after a reload, until it is taken back.
  await page.reload()
  await day.getByRole('button', { name: /^Korrektur ändern/ }).click()
  await day.getByRole('button', { name: 'Wie in den Einstellungen' }).click()
  await day.getByRole('button', { name: 'Speichern und neu berechnen' }).click()
  await expect(day.getByText('Leistung nicht korrigiert: Es zählt, was gemessen wurde.')).toBeVisible()

  expect(errors, `console errors: ${errors.join(' | ')}`).toEqual([])
})
