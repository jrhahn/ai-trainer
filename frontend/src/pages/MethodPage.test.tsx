import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import MethodPage from './MethodPage'
import LandingPage from './LandingPage'
import { SOURCES } from '../method/sources'
import { DE } from '../i18n/de'
import { useAppStore } from '../store/useAppStore'

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/" element={<LandingPage />} />
        <Route path="/methodik" element={<MethodPage language="de" />} />
        <Route path="/method" element={<MethodPage language="en" />} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  // jsdom has no scrolling of the window.
  vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
})

afterEach(() => {
  vi.restoreAllMocks()
  useAppStore.setState({ uiLanguage: 'auto' })
})

describe('how the coach works (ai-trainer-ops#374)', () => {
  it.each([
    ['/method', 'en', 'How the coach works', ['In short', 'In detail', 'Limits', 'Sources']],
    ['/methodik', 'de', 'So arbeitet der Coach', ['Kurz gesagt', 'Im Detail', 'Grenzen', 'Quellen']],
  ])('%s shows the page in its language, whatever the interface speaks', (path, language, title, sections) => {
    // The route decides, not the interface language: a link carries its language.
    useAppStore.setState({ uiLanguage: language === 'de' ? 'en' : 'de' })
    const { container } = renderAt(path)

    expect(screen.getByRole('heading', { level: 1, name: title })).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)).toEqual(sections)
    expect(container.querySelector(`[lang="${language}"]`)).not.toBeNull()
  })

  it('explains each part of the method', () => {
    renderAt('/method')

    for (const card of [
      'Training load',
      'Fitness, fatigue and form',
      'Your performance estimate',
      'Periodisation',
      'The plan',
      'Hypotheses and predictions',
      'The knowledge base',
      'What the app fetches from the internet',
    ]) {
      expect(screen.getByRole('heading', { level: 3, name: card })).toBeInTheDocument()
    }
    // The six rungs of the load ladder, strongest first, in the "Training load" card.
    const loadCard = screen.getByRole('heading', { level: 3, name: 'Training load' }).parentElement!
    expect(within(loadCard).getByRole('list').children).toHaveLength(6)
    expect(screen.getByText(/time constant of 42 days, fatigue \(ATL\) the same with 7 days/)).toBeInTheDocument()
    expect(screen.getByText(/Gemini 3\.5 Flash-Lite/)).toBeInTheDocument()
  })

  it('names the limits plainly', () => {
    renderAt('/method')

    const limits = screen.getByRole('region', { name: 'Limits' })
    expect(within(limits).getByText(/not fitted to you/)).toBeInTheDocument()
    expect(within(limits).getByText(/partly drafted with an AI model/)).toBeInTheDocument()
    expect(within(limits).getByText(/checked against Europe PMC/)).toBeInTheDocument()
  })

  it.each([
    ['/method', /The coach is not a doctor\./, /After glandular fever, hard sessions stay easy for about a month/],
    ['/methodik', /Der Coach ist kein Arzt\./, /Nach Pfeifferschem Drüsenfieber bleiben harte Einheiten/],
  ])('%s says the coach is no doctor and names the illness rules (ai-trainer-ops#387)', (path, line, rule) => {
    renderAt(path)

    expect(screen.getByText(line)).toBeInTheDocument()
    expect(screen.getByText(rule)).toBeInTheDocument()
  })

  it('lists every source, each with a DOI link or an ISBN', () => {
    renderAt('/method')

    const sources = screen.getByRole('region', { name: 'Sources' })
    const doiLinks = within(sources)
      .getAllByRole('link')
      .map((a) => a.getAttribute('href'))
    expect(doiLinks).toEqual(SOURCES.filter((s) => s.doi).map((s) => `https://doi.org/${s.doi}`))
    expect(SOURCES.every((s) => Boolean(s.doi) !== Boolean(s.isbn))).toBe(true)
    expect(within(sources).getByText(/ISBN 978-1-5011-4431-8/)).toBeInTheDocument()
  })

  it('lists every DOI the knowledge base has in sources.md', () => {
    // The page carries its own copy: the frontend image is built from frontend/ alone.
    const listed = readFileSync(resolve(__dirname, '../../../backend/knowledge/sources.md'), 'utf8')
    const dois = [...listed.matchAll(/doi: ?(10\.\S+?)\.?(?=\s|$)/gi)].map((m) => m[1].toLowerCase())
    const onPage = new Set(SOURCES.map((s) => s.doi?.toLowerCase()))

    expect(dois.length).toBeGreaterThan(0)
    expect(dois.filter((doi) => !onPage.has(doi))).toEqual([])
  })

  it('has German for every source group', () => {
    for (const group of new Set(SOURCES.map((s) => s.group))) {
      expect(DE[group], group).toBeTruthy()
    }
  })

  it('links the other language', () => {
    renderAt('/methodik')
    expect(screen.getByRole('link', { name: 'English version' })).toHaveAttribute('href', '/method')
  })

  it.each([
    ['en', '/method', 'How the coach works'],
    ['de', '/methodik', 'So arbeitet der Coach'],
  ] as const)('the landing page footer links it in %s', (language, href, name) => {
    useAppStore.setState({ uiLanguage: language })
    renderAt('/')

    const footer = screen.getByRole('contentinfo')
    expect(within(footer).getByRole('link', { name })).toHaveAttribute('href', href)
  })
})
