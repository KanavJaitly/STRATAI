// LIVE end-to-end checks (2026-10-11): the real React app (jsdom) against a running local STRATAI API on the isolated
// stratai_test copy (scripts/local_test_env.py). Opt-in: runs only with STRATAI_LIVE_API set, for example
//   STRATAI_LIVE_API=1 VITE_API_BASE=http://127.0.0.1:8765 npx vitest run src/live
// It uploads a SYNTHETIC PDF under season 2099 (the historical-season checks left with those pages, 2026-12-29).
// It is not a real browser: layout, CSS and real file pickers still need manual browser checks.
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { File as NodeFile } from 'node:buffer'
import { appendFileSync } from 'node:fs'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import { Shell } from '../App'
import { SignedInAs } from '../test/auth'
import { setWriteToken } from '../api/client'
import { SessionProvider } from '../state/session'

const LIVE = Boolean(process.env.STRATAI_LIVE_API)
const LONG = 120_000

/** Records an outcome (to STRATAI_LIVE_OUT as JSON lines, when set). */
function record(entry: Record<string, unknown>) {
  console.info('LIVE', JSON.stringify(entry))
  if (process.env.STRATAI_LIVE_OUT) appendFileSync(process.env.STRATAI_LIVE_OUT, JSON.stringify({ at: new Date().toISOString(), ...entry }) + '\n')
}

function open(path: string, season: number) {
  window.localStorage.setItem('stratai.season', String(season))
  window.localStorage.setItem('stratai.actor', 'Live Test')
  return render(<SessionProvider><MemoryRouter initialEntries={[path]}><SignedInAs><Shell /></SignedInAs></MemoryRouter></SessionProvider>)
}

describe.skipIf(!LIVE)('live: the game manual through the real UI', () => {
  it('the manual workflow: upload a SYNTHETIC PDF, processing runs automatically, the extraction is reviewable', async () => {
    setWriteToken('local-test-token')
    open('/manuals', 2099)
    const input = await screen.findByLabelText('Manual PDF', {}, { timeout: LONG })
    const pdf = (await import('./syntheticManual')).syntheticManualPdf()
    // Node's own File: jsdom's File is not a body Node's fetch can send (a real browser sends its own File).
    const file = new NodeFile([pdf], 'synthetic-2099.pdf', { type: 'application/pdf' }) as unknown as File
    await userEvent.upload(input, file)
    await userEvent.type(screen.getByLabelText('Game name'), 'SYNTHETICA')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Upload and process' })).toBeEnabled(), { timeout: LONG })
    await userEvent.click(screen.getByRole('button', { name: 'Upload and process' }))
    expect(await screen.findByText(/A computer read these from the PDF/, {}, { timeout: LONG })).toBeInTheDocument()
    expect(screen.getAllByText(/auto_seconds/).length).toBeGreaterThan(0)
    record({ season: 2099, manual_workflow: 'uploaded, processed, extraction shown' })
  }, 3 * LONG)
})
