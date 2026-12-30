import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'

import { BASE_SESSION, SignedInAs } from '../test/auth'
import { renderAt } from '../test/dashboard'
import { apiError, mockApi } from '../test/mockApi'
import { StatusPage } from './pages/StatusPage'
import { ReplayLink } from './ReplayLink'
import { useReplays } from './replays'

afterEach(() => vi.unstubAllGlobals())

function Links() {
  const replays = useReplays('2099x')
  return <>{['2099x_qm1', '2099x_qm2'].filter((k) => replays.has(k)).map((k) => <ReplayLink key={k} matchKey={k} name={k}>Watch</ReplayLink>)}</>
}

it('links only the matches the other site has a page for, in a new tab', async () => {
  mockApi({ 'GET /workspace/match-replays': { event_key: '2099x', match_keys: ['2099x_qm2'] } })
  renderAt('/', '/', <SignedInAs session={BASE_SESSION}><Links /></SignedInAs>)
  const link = await screen.findByRole('link', { name: /Watch: 2099x_qm2/ })
  expect(link).toHaveAttribute('href', 'https://frcscout.app/match/2099x_qm2/play')
  expect(link).toHaveAttribute('target', '_blank')
  expect(screen.getAllByRole('link')).toHaveLength(1)
})

const PROBES = { 'GET /health': { status: 'ok', env: 'development' }, 'GET /ready': { status: 'ready', checks: { database: 'ok' } } }

it('loads the match video data when an administrator presses the button', async () => {
  const loaded = { loaded: { season: 2099, teams: 3263, measured_at: '2099-04-01T00:00:00Z' } }
  const api = mockApi({ ...PROBES, 'GET /workspace/match-video': { loaded: null }, 'POST /workspace/match-video/load': loaded })
  renderAt('/status', '/status', <SignedInAs><StatusPage /></SignedInAs>)
  expect(await screen.findByText('Not loaded yet.')).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Load match video data' }))
  expect(await screen.findByText('Loaded the newest match video data.')).toBeInTheDocument()
  expect(api.calls.filter((c) => c.method === 'POST')).toHaveLength(1)
})

it('says why when the file could not be read, and shows a member without the permission no button', async () => {
  mockApi({ ...PROBES, 'GET /workspace/match-video': { loaded: null },
    'POST /workspace/match-video/load': apiError(409, 'match_video_unreadable', 'The file could not be read.') })
  const { unmount } = renderAt('/status', '/status', <SignedInAs><StatusPage /></SignedInAs>)
  await userEvent.click(await screen.findByRole('button', { name: 'Load match video data' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('The file could not be read.')
  unmount()
  renderAt('/status', '/status', <SignedInAs session={BASE_SESSION}><StatusPage /></SignedInAs>)
  await screen.findAllByText('Working')
  expect(screen.queryByRole('heading', { name: 'Match video data' })).toBeNull()
})
