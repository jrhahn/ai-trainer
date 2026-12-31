/**
 * A race is added, changed and deleted in the calendar, and the season follows
 * (ai-trainer-ops#429).
 *
 * The calendar had the editor all along and no page switched it on, which no
 * unit test could notice. In German, because half the labels are only as long
 * as that there.
 */

import { expect, test, type Page } from '@playwright/test'

function newAthlete() {
  const stamp = `${Date.now()}-${Math.floor(Math.random() * 1e6)}`
  return {
    name: 'Rieke Rennkalender',
    email: `e2e-race-${stamp}@aitrainer-e2e.com`,
    password: 'Str0ng!Passw0rd',
  }
}

async function onboard(page: Page, athlete: ReturnType<typeof newAthlete>) {
  await page.goto('/register')
  await page.getByPlaceholder('Your name').fill(athlete.name)
  await page.getByPlaceholder('you@example.com').fill(athlete.email)
  await page.getByPlaceholder('Strong password').fill(athlete.password)
  await page.getByPlaceholder('Repeat your password').fill(athlete.password)
  await page.getByRole('checkbox', { name: /privacy policy/i }).check()
  await page.getByRole('button', { name: 'Create Account' }).click()
  await expect(page.getByText(`Welcome, ${athlete.name}!`).first()).toBeVisible({ timeout: 30_000 })
  for (let step = 0; step < 4; step++) {
    // Step 4 preselects nothing for a new account (ai-trainer-ops#391 U7).
    if (step === 3) await page.getByRole('button', { name: 'Without for now', exact: false }).click()
    await page.getByRole('button', { name: /^continue$/i }).first().click()
  }
  await page.getByRole('button', { name: /generate my 14-day training plan/i }).click()
  await expect(page.getByTestId('today-bar')).toBeVisible({ timeout: 60_000 })
}

/** The `day` of the month `months` after this one, as the date input takes it. */
function dayIn(months: number, day: number): string {
  const now = new Date()
  const d = new Date(now.getFullYear(), now.getMonth() + months, day, 12)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

test('a race is added, moved and deleted in the calendar', async ({ page }, testInfo) => {
  const shot = async (name: string) =>
    testInfo.attach(name, { body: await page.screenshot(), contentType: 'image/png' })
  const openCalendar = async () => {
    await page.getByTestId('today-bar').getByRole('button').first().click()
    await page.getByRole('button', { name: 'Kalender & Saison' }).click()
  }
  await onboard(page, newAthlete())
  await page.evaluate(() => localStorage.setItem('ai_trainer_ui_language', 'de'))
  await page.reload()

  await openCalendar()
  const calendar = page.getByRole('dialog', { name: 'Kalender & Saison' })
  const day = (date: string) => calendar.getByRole('button', { name: `Kalendertag ${date}` })
  const next = calendar.getByRole('button', { name: 'Nächster Monat' })
  for (let i = 0; i < 4; i++) await next.click()
  await shot('1-free-days')

  // Add: six hours, no distance.
  await day(dayIn(4, 12)).click()
  const form = page.getByRole('dialog', { name: 'Rennen hinzufügen' })
  await expect(form.getByText('Es fehlt noch: Name')).toBeVisible()
  await form.getByLabel('Name').fill('Sechs Stunden vom Sonnental')
  await form.getByRole('button', { name: 'eine feste Zeit' }).click()
  await expect(form.getByText('Es fehlt noch: Dauer')).toBeVisible()
  await shot('2-missing')
  await form.getByLabel('Dauer').fill('6')
  await form.getByLabel('Höhenmeter (optional)').fill('2400')
  await form.getByLabel('Disziplin (optional)').selectOption({ label: 'MTB' })
  await shot('3-filled')
  const save = form.getByRole('button', { name: 'Rennen hinzufügen' })
  const saveBox = (await save.boundingBox())!
  const width = page.viewportSize()!.width
  expect(saveBox.x + saveBox.width).toBeLessThanOrEqual(width)
  await save.click()
  await expect(day(dayIn(4, 12))).toContainText('Sechs Stunden vom Sonnental')
  await expect(calendar.getByText(/\d+ Tage/).first()).toBeVisible()
  await shot('4-added')

  // Change: another day in the month after.
  await day(dayIn(4, 12)).click()
  const editor = page.getByRole('dialog', { name: /^Rennen am / })
  await expect(editor.getByLabel('Dauer')).toHaveValue('6')
  await shot('5-edit')
  await editor.getByLabel('Datum').fill(dayIn(5, 20))
  await editor.getByRole('button', { name: 'Rennen speichern' }).click()
  await expect(day(dayIn(5, 20))).toContainText('Sechs Stunden vom Sonnental')

  // Stored, not only shown.
  await page.reload()
  await openCalendar()
  for (let i = 0; i < 5; i++) await next.click()
  await day(dayIn(5, 20)).click()
  page.once('dialog', (dialog) => void dialog.accept())
  await editor.getByRole('button', { name: 'Rennen löschen' }).click()
  await expect(editor).toHaveCount(0)
  await expect(day(dayIn(5, 20)).getByLabel('Rennen hinzufügen')).toBeVisible()
  // The countdown goes with the race.
  await expect(calendar.getByText('Sechs Stunden vom Sonnental')).toHaveCount(0)
})

test('a race day told to the coach is offered, and the form knows the day', async ({ page }, testInfo) => {
  const shot = async (name: string) =>
    testInfo.attach(name, { body: await page.screenshot(), contentType: 'image/png' })
  const say = async (text: string) => {
    await page.getByRole('textbox').last().fill(text)
    await page.keyboard.press('Enter')
  }
  const german = (iso: string) => iso.split('-').reverse().join('.')
  await onboard(page, newAthlete())
  await page.evaluate(() => localStorage.setItem('ai_trainer_ui_language', 'de'))
  await page.reload()

  await say(`Das Event ist am ${german(dayIn(4, 12))}, 1800 hm`)
  await expect(page.getByText(/Ein Rennen am .* in deinen Kalender/)).toBeVisible({ timeout: 30_000 })
  await shot('6-chat-offer')
  await page.getByRole('button', { name: 'Eintragen', exact: true }).click()
  const form = page.getByRole('dialog', { name: 'Rennen hinzufügen' })
  await expect(form.getByLabel('Datum')).toHaveValue(dayIn(4, 12))
  await form.getByLabel('Name').fill('Sechs Stunden am Berg')
  await form.getByRole('button', { name: 'Rennen hinzufügen' }).click()
  await expect(form).toHaveCount(0)

  // The same race on another day: the app asks instead of adding a second one.
  await say(`Das Rennen ist am ${german(dayIn(4, 20))}`)
  await expect(page.getByText(/Ist es dasselbe, jetzt am/)).toBeVisible({ timeout: 30_000 })
  await shot('7-chat-same-race')
  await page.getByRole('button', { name: 'Verschieben' }).click()
  await expect(page.getByText(/^Verschoben\./)).toBeVisible()
})
