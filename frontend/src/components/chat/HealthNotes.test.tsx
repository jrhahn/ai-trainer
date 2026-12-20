import { render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { useAppStore } from '../../store/useAppStore'
import ChatMessageView from './ChatMessageView'
import HealthNotes from './HealthNotes'
import { HEALTH_ORDER, NOT_A_DOCTOR_KINDS, orderHealthNotes } from '../../utils/healthNotes'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

// The warning-sign box (ai-trainer-ops#391 U4): its own calm box, the
// emergency line first, the not-a-doctor line exactly once.
const EMERGENCY = { kind: 'red_flag_emergency', text: 'If it is acute, call emergency services (112 in the EU).' }
const RED_FLAG = {
  kind: 'red_flag',
  text: 'Chest pain, fainting, a racing heart, shortness of breath or dizziness during exercise are a reason to stop and have it checked by a doctor before you train again.',
}
const FEVER = { kind: 'fever_return_signs', text: 'Coming back after a fever: if you notice chest pain, stop and see a doctor before you train on.' }
const NOT_A_DOCTOR = {
  kind: 'not_a_doctor_warning',
  text: "I'm not a doctor: what I say here is caution for your training, not a diagnosis or treatment. For questions about your health, please get medical advice.",
}
const LOCATION = { kind: 'location', text: 'I set your usual training location.' }
const LANGUAGE = useAppStore.getState().uiLanguage

afterEach(() => useAppStore.setState({ uiLanguage: LANGUAGE }))

describe('orderHealthNotes', () => {
  it('puts the emergency line first and the not-a-doctor line last, whatever order they came in', () => {
    const ordered = orderHealthNotes([NOT_A_DOCTOR, FEVER, RED_FLAG, EMERGENCY])
    expect(ordered.map((note) => note.kind)).toEqual([
      'red_flag_emergency',
      'red_flag',
      'fever_return_signs',
      'not_a_doctor_warning',
    ])
  })

  it('keeps one not-a-doctor line when two topics asked for it', () => {
    const second = { ...NOT_A_DOCTOR, kind: 'not_a_doctor_illness' }
    const ordered = orderHealthNotes([RED_FLAG, NOT_A_DOCTOR, second])
    expect(ordered.filter((note) => note.kind.startsWith('not_a_doctor'))).toHaveLength(1)
  })

  it('knows each kind by the name the backend gives it', () => {
    const source = readFileSync(resolve(__dirname, '../../../../backend/services/reply_notes.py'), 'utf8')
    for (const kind of [...HEALTH_ORDER, ...NOT_A_DOCTOR_KINDS]) {
      expect(source, kind).toContain(`= "${kind}"`)
    }
  })

  it('takes the emergency line out of a warning sign stored before it was a note of its own', () => {
    const stored = {
      kind: 'red_flag',
      text: 'Brustschmerzen beim Training sind ein Grund, aufzuhören. Bei akuten Beschwerden ruf den Notruf 112. Bis dahin plant dein Plan keine Einheiten.',
    }
    const ordered = orderHealthNotes([stored, NOT_A_DOCTOR])
    expect(ordered.map((note) => note.kind)).toEqual(['red_flag_emergency', 'red_flag', 'not_a_doctor_warning'])
    expect(ordered[0].text).toBe('Bei akuten Beschwerden ruf den Notruf 112.')
    expect(ordered[1].text).toBe('Brustschmerzen beim Training sind ein Grund, aufzuhören. Bis dahin plant dein Plan keine Einheiten.')
  })

  it('knows the old sentence the backend wrote in English too', () => {
    const stored = { kind: 'red_flag', text: 'Stop and see a doctor. If it is acute, call 112. Until then your plan holds no sessions.' }
    expect(orderHealthNotes([stored])[0]).toEqual({ kind: 'red_flag_emergency', text: 'If it is acute, call 112.' })
  })

  it('leaves out the notes that are not about health', () => {
    expect(orderHealthNotes([LOCATION])).toEqual([])
  })
})

describe('HealthNotes', () => {
  it('opens with the emergency line, in bold, and says it is not a doctor once', () => {
    useAppStore.setState({ uiLanguage: 'en' })
    render(<HealthNotes notes={[RED_FLAG, NOT_A_DOCTOR, EMERGENCY, { ...NOT_A_DOCTOR, kind: 'not_a_doctor_illness' }]} />)

    const box = screen.getByRole('region', { name: 'About your health' })
    const items = within(box).getAllByRole('listitem')
    expect(items[0]).toHaveTextContent(/112/)
    expect(items[0]).toHaveClass('font-semibold')
    expect(within(box).getAllByText(/not a doctor/)).toHaveLength(1)
    expect(items.at(-1)).toHaveTextContent(/not a doctor/)
    // The referral to a doctor stays.
    expect(within(box).getByText(/get medical advice/)).toBeInTheDocument()
  })

  it('is headed in German on a German screen', () => {
    useAppStore.setState({ uiLanguage: 'de' })
    render(<HealthNotes notes={[EMERGENCY]} />)

    expect(screen.getByRole('region', { name: 'Zu deiner Gesundheit' })).toBeInTheDocument()
  })

  it('shows nothing without a health note', () => {
    const { container } = render(<HealthNotes notes={[LOCATION]} />)
    expect(container).toBeEmptyDOMElement()
  })
})

describe('a reply with a warning sign', () => {
  it('shows the health notes in their own box, apart from the grey notes of the app', () => {
    useAppStore.setState({ uiLanguage: 'en' })
    render(
      <ChatMessageView
        msg={{
          role: 'assistant',
          content: 'Please stop for today.',
          timestamp: '2026-12-20T10:00:00Z',
          notes: [RED_FLAG, EMERGENCY, NOT_A_DOCTOR, LOCATION],
        }}
        lastFailedMessage={null}
        retryDisabled={false}
        onRetry={() => {}}
      />,
    )

    const box = screen.getByTestId('health-notes')
    const aside = screen.getByTestId('reply-aside')
    expect(within(box).getByText(/112/)).toBeInTheDocument()
    expect(within(aside).queryByText(/112|not a doctor/)).not.toBeInTheDocument()
    expect(within(aside).getByText(LOCATION.text)).toBeInTheDocument()
    expect(screen.getAllByText(/not a doctor/)).toHaveLength(1)
    // The box comes before the app's other notes.
    expect(box.compareDocumentPosition(aside) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('shows no grey aside when every note is about health', () => {
    render(
      <ChatMessageView
        msg={{ role: 'assistant', content: 'Rest.', timestamp: '2026-12-20T10:00:00Z', notes: [EMERGENCY, RED_FLAG] }}
        lastFailedMessage={null}
        retryDisabled={false}
        onRetry={() => {}}
      />,
    )
    expect(screen.queryByTestId('reply-aside')).not.toBeInTheDocument()
    expect(screen.getByTestId('health-notes')).toBeInTheDocument()
  })
})
