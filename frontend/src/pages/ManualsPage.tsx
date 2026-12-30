import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'

import { api } from '../api/client'
import type { Extraction, PageText, ProcessingState, SeasonDocument } from '../api/managerTypes'
import type { Manual } from '../api/types'
import {
  ErrorNotice, LoadState, Section, Sha, StateBadge, SuccessNotice, When, WriteGate, useAction, useLoad,
} from '../components/common'
import { DataTable, ValidationBadge } from '../components/seasonUi'
import { checkManualFile } from '../lib/manualChecks'
import { sha256Hex } from '../lib/sha256'
import { formatValue } from '../lib/format'
import { useSession } from '../state/session'
import { ManualSearch, RevisionBadge, RevisionCompare, StructurePanel } from './ManualStructure'
import { PageHeader } from '../dashboard/common'

const PROCESSING_TONE: Record<string, string> = {
  succeeded: 'approved', running: 'awaiting_review', failed: 'missing', needs_resolution: 'incomplete',
  not_started: 'draft',
}

function Upload({ season, onUploaded }: { season: number; onUploaded: (manual: Manual) => void }) {
  const { actor } = useSession()
  const [file, setFile] = useState<File | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [localSha, setLocalSha] = useState<string | null>(null)
  const [gameName, setGameName] = useState('')
  const [outcome, setOutcome] = useState<string | null>(null)
  const action = useAction()

  const choose = async (chosen: File | null) => {
    setFile(chosen)
    setOutcome(null)
    setLocalSha(null)
    const found = chosen ? await checkManualFile(chosen) : null
    setProblem(found)
    if (chosen && !found) setLocalSha(await sha256Hex(await chosen.arrayBuffer()))
  }

  const upload = () => action.run(async () => {
    if (!file || problem) throw new Error(problem ?? 'Choose the manual PDF first.')
    const response = await api.uploadManual({ season, game_name: gameName.trim(), filename: file.name,
      uploaded_by: actor }, file)
    if (localSha && response.manual.content_sha256 !== localSha) {
      throw new Error(`The server's checksum ${response.manual.content_sha256} does not match this file's ${localSha}.`)
    }
    await api.startProcessing(response.manual.id, actor) // idempotent: an already-processed manual is not redone
    setOutcome(response.created
      ? `Stored as manual #${response.manual.id}; processing started.`
      : `This exact file is already manual #${response.manual.id}. Nothing was replaced or duplicated.`)
    onUploaded(response.manual)
  })

  return (
    <WriteGate>
      <form className="form-row" onSubmit={(e) => { e.preventDefault(); void upload() }}>
        <label>
          1. Choose the official manual PDF (up to 100 MB)
          <input type="file" accept="application/pdf,.pdf" aria-label="Manual PDF"
            onChange={(e) => void choose(e.target.files?.[0] ?? null)} />
        </label>
        <label>
          2. Type the game's name, as on the manual's cover
          <input value={gameName} placeholder="e.g. REEFSCAPE" onChange={(e) => setGameName(e.target.value)} aria-label="Game name" required />
        </label>
        <button type="submit" disabled={action.busy || !file || Boolean(problem) || !gameName.trim()}>
          Upload and process
        </button>
      </form>
      {!file && <p className="small muted">Then press <strong>Upload and process</strong>. Processing runs by itself and
        takes about a minute.</p>}
      {problem && <div className="notice notice-error" role="alert">{problem}</div>}
      {localSha && <p className="small muted">File fingerprint (sha256): <code>{localSha}</code></p>}
      <ErrorNotice error={action.error} />
      {outcome && <div className="notice notice-ok" role="status">{outcome} Next: when processing shows
        “done”, enter the <Link to="/game">game details</Link> and the <Link to="/rulesets">season rules</Link> from
        the manual.</div>}
    </WriteGate>
  )
}

const PROCESSING_TEXT: Record<string, string> = { succeeded: 'done', failed: 'could not be read', running: 'reading…',
  not_started: 'not started', needs_resolution: 'needs your check' }

function processingText(status: string): string {
  return PROCESSING_TEXT[status] ?? status.replaceAll('_', ' ')
}

const NEEDED_FOR: Record<string, string> = { game_manual: 'The manual itself', season_ruleset: 'Alliance selection and playoff rules',
  score_components: 'Auto, teleop and endgame points' }
const NOT_READY: Record<string, string> = {
  season_ruleset: 'The season rules have not been approved yet.',
  score_components: 'StratAI does not know how this game\'s scores split up yet. That needs a code change once real match scores exist.' }

function Progress({ state }: { state: ProcessingState }) {
  if (state.status !== 'running') return null
  return <div className="progress" aria-label="Processing"><span /></div>
}

function ProcessingPanel({ manual, state, onChange }: { manual: Manual; state: ProcessingState;
  onChange: () => void }) {
  const { actor, season } = useSession()
  const action = useAction()
  const [note, setNote] = useState('')
  const report = state.report
  const lastFailure = [...state.attempts].reverse().find((a) => a.error)
  return (
    <div>
      <dl className="facts">
        <dt>Manual</dt><dd>#{manual.id} · {manual.filename} · {manual.game_name}</dd>
        <dt>Season</dt><dd>{manual.season}</dd>
        <dt>File fingerprint (sha256)</dt><dd><code>{manual.content_sha256}</code></dd>
        <dt>Size</dt><dd>{(manual.byte_size / 1048576).toFixed(2)} MB</dd>
        <dt>Uploaded</dt><dd>{manual.uploaded_by} · <When value={manual.uploaded_at} /></dd>
        <dt>Processing</dt>
        <dd><StateBadge state={PROCESSING_TONE[state.status]} label={processingText(state.status)} />
          <span className="muted small"> · {state.processor_version}</span></dd>
      </dl>
      <Progress state={state} />
      {state.status === 'failed' && lastFailure && (  // why it failed, without expanding the history (D3, 2026-10-12)
        <div className="notice notice-error" role="alert">
          <strong>StratAI could not read this file.</strong> {lastFailure.error?.code === 'wrong_season'
            ? `It looks like the manual of another season, not ${manual.season}. ` : ''}<span className="small">(Attempt {lastFailure.attempt}, {lastFailure.error?.code}: {lastFailure.error?.message})</span>
        </div>
      )}
      <div className="actions">
        <a href={api.manualFileUrl(manual.id)} target="_blank" rel="noreferrer">Open the original PDF</a>
        {state.retry_allowed && (
          <WriteGate>
            <button type="button" className="secondary" disabled={action.busy}
              onClick={() => void action.run(async () => { await api.startProcessing(manual.id, actor); onChange() },
                'Processing restarted.')}>
              {state.status === 'not_started' ? 'Start processing' : 'Retry processing'}
            </button>
          </WriteGate>
        )}
      </div>
      <ErrorNotice error={action.error} />
      <SuccessNotice message={action.message} />
      {report && (
        <>
          <h3>What StratAI found</h3>
          <dl className="facts">
            <dt>Season check</dt>
            <dd>{report.identity.decision} — {report.identity.reason}
              {report.identity.revision && <> · revision {report.identity.revision}</>}
              {report.identity.date && <> · {report.identity.date}</>}</dd>
            <dt>Pages</dt><dd>{report.page_count} ({report.text_pages} with text)</dd>
            <dt>Sections / suggestions</dt><dd>{report.sections} / {report.suggestions}</dd>
            <dt>Fingerprint of the text (sha256)</dt><dd><Sha value={report.extraction_sha256} /></dd>
          </dl>
          <p className="notice notice-info small">{report.note}</p>
          {report.warnings.length > 0 && (
            <div className="notice notice-warn">
              <strong>{report.warnings.length} warning(s)</strong>
              <ul>{report.warnings.map((w, i) => <li key={i}>{w.page ? `page ${w.page}: ` : ''}{w.message}</li>)}</ul>
            </div>
          )}
        </>
      )}
      {state.status === 'needs_resolution' && !state.identity_resolution && (
        <div className="review-box">
          <p><strong>The manual's season could not be read from its title pages.</strong> Confirm it is the {season}
            {' '}manual only if you have checked the document itself.</p>
          <WriteGate>
            <label>Note (what you checked)<textarea value={note} onChange={(e) => setNote(e.target.value)}
              aria-label="What you checked" /></label>
            <button type="button" disabled={action.busy || !note.trim()}
              onClick={() => void action.run(async () => {
                await api.resolveIdentity(manual.id, { season: manual.season, resolved_by: actor, note })
                await api.startProcessing(manual.id, actor)
                onChange()
              }, 'Season confirmed; processing restarted.')}>
              Confirm this is the {manual.season} manual
            </button>
          </WriteGate>
        </div>
      )}
      <details className="raw">
        <summary>Processing attempts ({state.attempts.length})</summary>
        <ul>{state.attempts.map((a, i) => (
          <li key={i}>#{a.attempt} {a.status}{a.requested_by ? ` by ${a.requested_by}` : ''}
            {a.started_at ? ` · started ${new Date(a.started_at).toLocaleString()}` : ''}
            {a.finished_at ? ` · finished ${new Date(a.finished_at).toLocaleString()}` : ''}
            {a.error ? ` · ${a.error.code}: ${a.error.message}` : ''}</li>
        ))}</ul>
      </details>
    </div>
  )
}

function ExtractionView({ manual }: { manual: Manual }) {
  const { data, error, loading } = useLoad<Extraction>(() => api.extraction(manual.id), [manual.id])
  const [tab, setTab] = useState<'sections' | 'topics' | 'suggestions' | 'text'>('suggestions')
  const [page, setPage] = useState(1)
  const [text, setText] = useState<PageText | null>(null)
  const [textError, setTextError] = useState<unknown>(null)
  const show = async (n: number) => {
    setPage(n)
    setTab('text')
    try {
      setText((await api.pages(manual.id, n, n))[0] ?? null)
      setTextError(null)
    } catch (caught) {
      setTextError(caught)
    }
  }
  const pageLink = (n: number) => (
    <span>
      <button type="button" className="link" onClick={() => void show(n)}>p. {n}</button>
      <a className="small" href={`${api.manualFileUrl(manual.id)}#page=${n}`} target="_blank" rel="noreferrer">PDF</a>
    </span>
  )
  if (loading || error || !data) return <LoadState loading={loading} error={error} />
  const tabs = [['suggestions', `Suggestions (${data.suggestions.length})`], ['sections', `Sections (${data.sections.length})`],
    ['topics', 'Topics'], ['text', 'Page text']] as const
  return (
    <div>
      <div className="tabs" role="tablist">
        {tabs.map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)}>{label}</button>
        ))}
      </div>
      {tab === 'suggestions' && (
        <>
          <p className="notice notice-warn small">A computer read these from the PDF, so some may be wrong. Each one shows its page and the exact
            words. Check it against the manual before you use it. Nothing here is filled in or approved for you.</p>
          <DataTable rows={data.suggestions as unknown as Record<string, unknown>[]}
            columns={['rule', 'target', 'value', 'page', 'snippet', 'status']}
            empty="No suggestions were found in this manual."
            render={{ page: (r) => pageLink(r.page as number), value: (r) => formatValue(r.value),
              status: (r) => <ValidationBadge status={r.status} /> }} />
        </>
      )}
      {tab === 'sections' && (
        <DataTable rows={data.sections as unknown as Record<string, unknown>[]} columns={['number', 'title', 'page']}
          empty="No numbered sections were found." render={{ page: (r) => pageLink(r.page as number) }} />
      )}
      {tab === 'topics' && (
        <DataTable rows={Object.entries(data.topics).map(([topic, t]) => ({ topic, mentions: t.mentions,
          top_pages: t.top_pages }))} columns={['topic', 'mentions', 'top_pages']}
          render={{ top_pages: (r) => (r.top_pages as number[]).length
            ? <>{(r.top_pages as number[]).map((n) => <span key={n}>{pageLink(n)} </span>)}</>
            : <span className="muted">not found</span> }} />
      )}
      {tab === 'text' && (
        <div>
          <div className="form-row">
            <label>Page<input type="number" min={1} max={data.page_count} value={page} aria-label="Page number"
              onChange={(e) => setPage(Number(e.target.value))} /></label>
            <button type="button" className="secondary" onClick={() => void show(page)}>Show page</button>
          </div>
          <ErrorNotice error={textError} />
          {text && (
            <>
              <p className="small muted">Page {text.page} · {text.chars} characters · sha256 <Sha value={text.text_sha256} />
                {text.error && <> · error: {text.error}</>}</p>
              <pre className="page-text" data-testid="page-text">{text.text || '(no extractable text on this page)'}</pre>
            </>
          )}
        </div>
      )}
    </div>
  )
}

function DependentFeatures({ season }: { season: number }) {
  const { data, error, loading } = useLoad(() => api.readiness(season), [season])
  if (loading || error || !data) return <LoadState loading={loading} error={error} />
  const dependent = data.features.filter((f) => ['game_manual', 'season_ruleset', 'score_components']
    .includes(f.key))
  return (
    <>
      <DataTable rows={dependent as unknown as Record<string, unknown>[]} columns={['needed for', 'ready', 'what is missing', 'what to do']}
        render={{ 'needed for': (r) => NEEDED_FOR[r.key as string] ?? String(r.name), ready: (r) => <StateBadge state={r.available ? 'approved' : 'missing'} label={r.available ? 'ready' : 'not yet'} />,
          'what is missing': (r) => (r.reasons as string[]).length ? <span title={(r.reasons as string[]).join('; ')}>{NOT_READY[r.key as string] ?? (r.reasons as string[]).join('; ')}</span> : '—', 'what to do': (r) => (r.requires_human as string)?.replace('ruleset', 'season rules') ?? '—' }} />
      <p className="small">
        Next: <Link to="/game">enter the game details</Link>, then <Link to="/rulesets">write the season rules</Link>.
      </p>
    </>
  )
}

/** Where a document stands: uploaded is not processed, processed is not structured, and nothing here is approved. */
function PipelineState({ document }: { document: SeasonDocument }) {
  return (
    <span className="small">
      <StateBadge state={PROCESSING_TONE[document.processing_status] ?? 'draft'} label={processingText(document.processing_status)} />{' '}
      {document.structured
        ? <><StateBadge state="computed" label={`${document.rules} rules found`} /> <RevisionBadge status={document.revision_status} /></>
        : <StateBadge state="draft" label="rules not read yet" />}
    </span>
  )
}

function StorageNotice() {
  const { access } = useSession()
  const storage = access?.storage
  if (!storage || storage.persistence !== 'database' || storage.durable !== false) return null
  return <p className="notice notice-error" role="alert">This server cannot keep manual files safely right now, so
    uploading is turned off until that is fixed (docs/DEPLOYMENT.md). Files already saved are not affected.</p>
}

export function ManualsPage() {
  const { season, accountWrites } = useSession()
  const manuals = useLoad<Manual[]>(() => api.listManuals(season), [season])
  const [selected, setSelected] = useState<number | null>(null)
  const current = manuals.data?.find((m) => m.id === selected) ?? manuals.data?.[manuals.data.length - 1] ?? null
  const currentId = current?.id ?? null
  const processing = useLoad<ProcessingState | null>(
    () => (currentId === null ? Promise.resolve(null) : api.processingStatus(currentId)), [currentId])
  const state = processing.data
  const stateError = processing.error
  const { reload } = processing
  useEffect(() => { // poll while a run is in progress
    if (state?.status !== 'running') return undefined
    const timer = window.setInterval(() => void reload(), 1500)
    return () => window.clearInterval(timer)
  }, [state?.status, reload])
  const documents = useLoad<{ documents: SeasonDocument[] }>(() => api.manualDocuments(season), [season])
  const reloadDocuments = documents.reload
  useEffect(() => { // a finished run changes what is structured and which revision is current
    if (state?.status === 'succeeded' || state?.status === 'failed') void reloadDocuments()
  }, [state?.status, reloadDocuments])
  const byId = new Map((documents.data?.documents ?? []).map((d) => [d.manual_id, d]))
  const refresh = () => void reload()

  return (
    <>
      <PageHeader title="Game manual" subtitle="Upload the official manual. StratAI reads it, then a person checks what it found." />
      <Section title={`${season} game manual`}>
        <ol className="steps">
          <li>Download the season's official game manual (PDF) from{' '}
            <a href="https://www.firstinspires.org/resource-library/frc/competition-manual-qa-system" target="_blank"
              rel="noreferrer">FIRST's game manual page</a>.</li>
          <li>{accountWrites ? 'Sign in as an administrator. StratAI records who uploaded the file.'
            : 'Enter your name and the access key at the top of the page. You cannot upload without them.'}</li>
          <li>Choose the PDF, type the game's name and press <strong>Upload and process</strong>.</li>
          <li>Wait until it says “done”. Then use the pages and sections listed below to fill in
            the <Link to="/game">game details</Link> and the <Link to="/rulesets">season rules</Link>.</li>
        </ol>
        <p className="small muted">StratAI keeps your file unchanged. It reads the text and suggests values, which can be
          wrong. Nothing is used until a person checks and approves the game details and the season rules.</p>
        <StorageNotice />
        <Upload season={season} onUploaded={(m) => { setSelected(m.id); void manuals.reload() }} />
      </Section>
      <Section title="Uploaded versions">
        <LoadState loading={manuals.loading} error={manuals.error} />
        {manuals.data && manuals.data.length === 0 && <p className="muted">No manual has been uploaded for {season}.</p>}
        {manuals.data && manuals.data.length > 0 && (
          <div className="table-scroll">
            <table className="grid compact">
              <thead><tr><th>#</th><th>File</th><th>Game</th><th>Version</th><th>Status</th><th>Fingerprint</th>
                <th>Uploaded</th><th><span className="visually-hidden">Actions</span></th></tr></thead>
              <tbody>
                {manuals.data.map((m) => (
                  <tr key={m.id} className={m.id === current?.id ? 'selected' : undefined}>
                    <td>{m.id}</td><td>{m.filename}</td><td>{m.game_name}</td>
                    <td>{byId.get(m.id)?.version ?? <span className="muted">—</span>}</td>
                    <td>{byId.has(m.id) ? <PipelineState document={byId.get(m.id)!} /> : <span className="muted">…</span>}</td>
                    <td><Sha value={m.content_sha256} /></td>
                    <td>{m.uploaded_by} · <When value={m.uploaded_at} /></td>
                    <td><button type="button" className="link" onClick={() => setSelected(m.id)}>Open</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>
      {current && (
        <Section title={`Manual ${current.id}: reading the file`}>
          <ErrorNotice error={stateError} />
          {state && state.manual_id === current.id && (
            <ProcessingPanel manual={current} state={state} onChange={refresh} />
          )}
        </Section>
      )}
      {current && state?.status === 'succeeded' && state.manual_id === current.id && (
        <Section title="What StratAI read (check it yourself)">
          <ExtractionView manual={current} />
        </Section>
      )}
      {current && state?.status === 'succeeded' && state.manual_id === current.id && (
        <Section title="Rules and scoring tables (check them yourself)">
          <StructurePanel manual={current} />
        </Section>
      )}
      <Section title={`Search the ${season} manual`}>
        <ManualSearch season={season} />
      </Section>
      {documents.data && documents.data.documents.filter((d) => d.structured).length > 1 && (
        <Section title="Compare versions of the manual">
          <RevisionCompare key={`${season}-${documents.data.documents.map((d) => d.manual_id).join(',')}`}
            documents={documents.data.documents} />
        </Section>
      )}
      <Section title="What still needs this manual">
        <DependentFeatures season={season} />
      </Section>
    </>
  )
}
