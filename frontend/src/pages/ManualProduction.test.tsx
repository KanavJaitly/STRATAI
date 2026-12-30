// The game manual system as hosted (2026-11-29): writes authorized by the signed-in administrator's account, the
// durable-storage warning, and the OCR status. SYNTHETIC fixtures only (season 2099).

import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { Shell } from '../App'
import { AuthProvider } from '../auth/AuthContext'
import type { OcrStage } from '../api/managerTypes'
import { SessionProvider } from '../state/session'
import { ADMIN_SESSION, SignedInAs } from '../test/auth'
import { WRITE_OK, mockApi } from '../test/mockApi'
import { renderPage } from '../test/render'
import { ManualsPage } from './ManualsPage'
import { OcrStatus } from './ManualStructure'

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); window.localStorage.clear() })

function renderManuals() {
  window.localStorage.setItem('stratai.season', '2099')
  return render(<SignedInAs><SessionProvider><MemoryRouter><ManualsPage /></MemoryRouter></SessionProvider></SignedInAs>)
}

const SESSION_ACCESS = (extra = {}) => ({
  'GET /human-inputs/write-access': { auth_mode: 'session', writes_enabled: true, token_accepted: true,
    actor: 'Ada Admin', storage: { persistence: 'database', durable: true, stored_bytes: 10, max_bytes: 100 },
    ...extra },
})
const MANUALS_PAGE = {
  'GET /human-inputs/game-manuals': [],
  'GET /human-inputs/seasons/2099/manual-documents': { documents: [] },
  'GET /human-inputs/seasons/2099/readiness': { season: 2099, features: [] },
}

describe('writes authorized by the signed-in account', () => {
  it('shows the account as the writer, takes no token, and records the account name', async () => {
    window.localStorage.setItem('stratai.season', '2099')
    window.localStorage.setItem('stratai.actor', 'A Typed Name')
    mockApi({ 'GET /auth/session': ADMIN_SESSION, ...SESSION_ACCESS(), ...MANUALS_PAGE })
    render(<SessionProvider><AuthProvider><MemoryRouter initialEntries={['/manuals']}><Shell /></MemoryRouter>
    </AuthProvider></SessionProvider>)
    expect(await screen.findByText('Ada Admin')).toBeInTheDocument() // the account, in the header
    expect(await screen.findByRole('combobox', { name: 'Season' })).toBeInTheDocument()
    expect(screen.queryByLabelText('Access key')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Your name')).not.toBeInTheDocument() // nothing to type: the account is the writer
    expect(await screen.findByText(/Sign in as an administrator. StratAI records who uploaded the file/))
      .toBeInTheDocument()
  })

  it('asks an administrator to sign in rather than for a token when the account is not accepted', async () => {
    mockApi({ ...SESSION_ACCESS({ token_accepted: false, actor: null }), ...MANUALS_PAGE })
    renderManuals()
    expect(await screen.findByText(/Sign in as an administrator to make changes/)).toBeInTheDocument()
    expect(screen.queryByText(/Enter a valid access key/)).not.toBeInTheDocument()
  })
})

describe('durable storage', () => {
  it('warns that uploads are refused when durable storage is unavailable', async () => {
    mockApi({ ...SESSION_ACCESS({ storage: { persistence: 'database', durable: false, problem: 'x' } }),
      ...MANUALS_PAGE })
    renderManuals()
    expect(await screen.findByText(/This server cannot keep manual files safely/)).toHaveAttribute('role', 'alert')
  })

  it('says nothing when the files are stored durably', async () => {
    mockApi({ ...SESSION_ACCESS(), ...MANUALS_PAGE })
    renderManuals()
    await screen.findByText(/No manual has been uploaded/)
    expect(screen.queryByText(/This server cannot keep manual files safely/)).not.toBeInTheDocument()
  })
})

const stage = (patch: Partial<OcrStage>): OcrStage => ({
  status: 'ocr_applied', complete: true, image_only_pages: [8], blank_pages: [9], figures_found: 3, figures_read: 3,
  figures_with_text: 2, unprocessed_pages: [], needs_ocr_for_pages: false, ...patch,
})

describe('OCR status', () => {
  it('reports what was read and the blank pages, with nothing to run when complete', () => {
    mockApi(WRITE_OK)
    renderPage(<OcrStatus manualId={7} stage={stage({})} onChanged={() => {}} />)
    const box = screen.getByLabelText('OCR')
    expect(box).toHaveTextContent('OCR (unverified text from images): read · 3 figures read (2 with text)')
    expect(box).toHaveTextContent('blank pages 9 (nothing to read)')
    expect(box).toHaveTextContent('image-only pages read: 8')
    expect(within(box).queryByRole('button')).not.toBeInTheDocument()
  })

  it('names the pages that are not searchable and offers to finish a partial run behind the write gate', async () => {
    const api = mockApi({ ...WRITE_OK, 'POST /human-inputs/game-manuals/7/ocr': { status: 202, body: stage({ status: 'running' }) } })
    const changed = vi.fn()
    renderPage(<OcrStatus manualId={7} stage={stage({ complete: false, unprocessed_pages: [8] })} onChanged={changed} />)
    expect(screen.getByLabelText('OCR')).toHaveTextContent('pages not searchable: 8')
    await userEvent.click(await screen.findByRole('button', { name: 'Finish reading with OCR' }))
    await waitFor(() => expect(changed).toHaveBeenCalled())
    expect(api.writes().map((w) => w.path)).toEqual(['/human-inputs/game-manuals/7/ocr'])
  })

  it('offers nothing to run when no engine is installed, and says so', () => {
    mockApi(WRITE_OK)
    renderPage(<OcrStatus manualId={7} stage={stage({ status: 'ocr_unavailable', complete: false, unprocessed_pages: [8] })}
      onChanged={() => {}} />)
    expect(screen.getByLabelText('OCR')).toHaveTextContent('no OCR engine installed')
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('checks again while OCR is running', () => {
    vi.useFakeTimers()
    try {
      mockApi(WRITE_OK)
      const changed = vi.fn()
      renderPage(<OcrStatus manualId={7} stage={stage({ status: 'running', complete: false })} onChanged={changed} />)
      vi.advanceTimersByTime(3100)
      expect(changed).toHaveBeenCalledTimes(1)
    } finally {
      vi.useRealTimers()
    }
  })
})
