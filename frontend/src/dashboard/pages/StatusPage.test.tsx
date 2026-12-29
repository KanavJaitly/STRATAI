import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { axeViolations, renderAt } from '../../test/dashboard'
import { apiError, mockApi } from '../../test/mockApi'
import { StatusPage } from './StatusPage'

describe('StatusPage (P8-M1 g)', () => {
  it('says the server and the database are working only as their own probes report it', async () => {
    mockApi({ 'GET /health': { status: 'ok', env: 'development' }, 'GET /ready': { status: 'ready', checks: { database: 'ok' } } })
    const { container } = renderAt('/status', '/status', <StatusPage />)
    expect(await screen.findAllByText('Working')).toHaveLength(2) // the server and the database
    expect(screen.getByRole('heading', { name: 'Database' })).toBeInTheDocument()
    expect(await axeViolations(container)).toEqual([])
  })

  it('shows a not-ready probe as such', async () => {
    mockApi({ 'GET /health': { status: 'ok', env: 'development' }, 'GET /ready': apiError(503, 'service_unavailable', 'Service unavailable') })
    renderAt('/status', '/status', <StatusPage />)
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('service_unavailable')
    expect(alert).toHaveTextContent('(503)')
  })
})
