import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { ChatMessage } from '../../store/useAppStore'
import ChatMessageView from './ChatMessageView'

/** ``sources`` as it can arrive, also in a shape the type rules out. */
function show(sources: unknown) {
  render(
    <ChatMessageView
      msg={
        {
          role: 'assistant',
          content: 'Ride easy.',
          timestamp: '2026-11-01T10:00:00Z',
          sources,
        } as ChatMessage
      }
      lastFailedMessage={null}
      retryDisabled={false}
      onRetry={() => {}}
    />,
  )
}

describe('the sources under a reply (ai-trainer-ops#465)', () => {
  it('leaves out an entry without a title', () => {
    show(['Tapering', null, {}, { title: '  ' }, { title: 'Periodization', doi: null, url: null }])

    expect(screen.getByText('Sources')).toBeInTheDocument()
    expect(screen.getAllByRole('listitem').map((item) => item.textContent)).toEqual(['Periodization'])
  })

  it.each([[['Tapering', 'FTP']], [[{ title: '' }]], [[]], [null], [undefined]])(
    'shows no heading when nothing is left to list: %j',
    (sources) => {
      show(sources)

      expect(screen.getByText('Ride easy.')).toBeInTheDocument()
      expect(screen.queryByText('Sources')).not.toBeInTheDocument()
      expect(screen.queryByRole('listitem')).not.toBeInTheDocument()
    },
  )

  it('links a work that has an address and names its DOI', () => {
    show([{ title: 'Polarized Training', url: 'https://example.com/p', doi: '10.1/p' }])

    expect(screen.getByRole('link', { name: 'Polarized Training' })).toHaveAttribute(
      'href',
      'https://example.com/p',
    )
    expect(screen.getByText(/DOI: 10\.1\/p/)).toBeInTheDocument()
  })
})
