import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, MemoryRouter, RouterProvider } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import { Shell } from './App'
import { SignedInAs } from './test/auth'
import { SessionProvider } from './state/session'
import { axeViolations } from './test/dashboard'
import { EVENTS } from './test/dashboardFixtures'
import { mockApi } from './test/mockApi'

function renderShell(url: string) {
  return render(<SessionProvider><MemoryRouter initialEntries={[url]}><SignedInAs><Shell /></SignedInAs></MemoryRouter></SessionProvider>)
}

describe('app shell', () => {
  it('opens on the dashboard, with landmarks, a skip link and both areas in the navigation', async () => {
    mockApi({ 'GET /events': EVENTS })
    const { container } = renderShell('/?season=2099')
    expect(await screen.findByRole('heading', { name: 'Events' })).toBeInTheDocument()
    expect(screen.getByRole('navigation', { name: 'Main' })).toBeInTheDocument()
    expect(screen.getByRole('main')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Skip to content' })).toHaveAttribute('href', '#main')
    expect(screen.getByRole('link', { name: 'Game manual' })).toHaveAttribute('href', '/manuals')
    await screen.findByText('Synthetic Test Event')
    expect(await axeViolations(container, { region: true })).toEqual([])
  })

  it('redirects the old game spec path', () => {
    mockApi({})
    renderShell('/game')
    expect(screen.getByRole('heading', { name: /Game details/i })).toBeInTheDocument()
  })

  it.each([['/game', '/inputs/game'], ['/inputs', '/manuals'], ['/profiles', '/manuals'], ['/inputs/profiles', '/manuals'],
    ['/review', '/manuals'], ['/inputs/review', '/manuals'], ['/readiness', '/manuals'], ['/explorer', '/'],
    ['/explorer/events/2099synth', '/'], ['/explorer/teams/11', '/']])(
    'sends an old bookmark for %s to %s, replacing the history entry', async (old, target) => {
      mockApi({})
      const router = createMemoryRouter([{ path: '*', element: <SessionProvider><SignedInAs><Shell /></SignedInAs></SessionProvider> }],
        { initialEntries: ['/status', old], initialIndex: 1 })
      render(<RouterProvider router={router} />)
      expect(await screen.findByRole('link', { name: 'System status' })).toBeInTheDocument()
      expect(router.state.location.pathname).toBe(target)
      expect(screen.queryByText('Page not found')).toBeNull()
      expect(screen.getByRole('main').textContent).not.toBe('')
      await act(async () => { await router.navigate(-1) }) // Back skips the old path: no redirect loop
      expect(router.state.location.pathname).toBe('/status')
    })

  it('no longer offers the pages removed for the 2027 season', () => {
    mockApi({})
    renderShell('/status')
    for (const name of ['Historical seasons', 'Inputs overview', 'Readiness & tasks', 'Team profiles', 'Human review']) {
      expect(screen.queryByRole('link', { name })).toBeNull()
    }
  })

  it('shows a not-found page for an unknown path', () => {
    mockApi({})
    renderShell('/nowhere')
    expect(screen.getByRole('heading', { name: 'Page not found' })).toBeInTheDocument()
  })

  it('moves focus to the main region and names the page after a navigation (WCAG 2.4.3, 2.4.2)', async () => {
    mockApi({ 'GET /events': EVENTS, 'GET /health': { status: 'ok', env: 'test' }, 'GET /ready': { status: 'ready', checks: {} } })
    renderShell('/?season=2099')
    expect(await screen.findByRole('heading', { name: 'Events' })).toBeInTheDocument()
    expect(document.title).toBe('Events · STRATAI')
    expect(screen.getByRole('link', { name: 'Events' })).toHaveAttribute('aria-current', 'page')
    await userEvent.click(screen.getByRole('link', { name: 'System status' }))
    expect(await screen.findByRole('heading', { name: 'System status' })).toBeInTheDocument()
    expect(document.activeElement).toBe(screen.getByRole('main'))
    expect(document.title).toBe('System status · STRATAI')
    expect(screen.getByRole('link', { name: 'Events' })).not.toHaveAttribute('aria-current')
  })

  it('keeps the Events navigation current on event, match and report pages', () => {
    mockApi({})
    renderShell('/matches/2099test_qm1')
    expect(screen.getByRole('link', { name: 'Events' })).toHaveAttribute('aria-current', 'page')
  })

  it('does not keep the previous page title on a page without its own', async () => {
    mockApi({ 'GET /health': { status: 'ok', env: 'test' }, 'GET /ready': { status: 'ready', checks: {} } })
    renderShell('/status')
    await screen.findByRole('heading', { name: 'System status' })
    expect(document.title).toBe('System status · STRATAI')
    await userEvent.click(screen.getByRole('link', { name: 'Game manual' }))
    expect(document.title).toBe('STRATAI')
  })
})
