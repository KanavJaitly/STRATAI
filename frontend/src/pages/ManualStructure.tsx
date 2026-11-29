// Game manual structure, search and revisions (2026-11-28). Every value shown here is machine-extracted from the
// manual's own text and unverified; the page links open the stored PDF so a person can check it. Nothing here saves
// or approves anything except the explicit "Structure now" write, which only builds the write-once structure.

import { useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'

import { api, ApiRequestError } from '../api/client'
import type {
  GameSpecWorksheet, OcrStage, RevisionComparison, RuleDetail, ScoringTable, SearchAnswer, SeasonDocument,
  StructureSummary,
} from '../api/managerTypes'
import type { Manual } from '../api/types'
import { ErrorNotice, LoadState, StateBadge, WriteGate, useAction, useLoad } from '../components/common'
import { DataTable } from '../components/seasonUi'

const UNVERIFIED_NOTE = 'Machine-extracted from the manual’s text and unverified. Check every value on the cited page; ' +
  'only a game spec approved by a named reviewer is authoritative.'

export function PageLink({ manualId, page }: { manualId: number; page: number | null | undefined }) {
  if (!page) return <span className="muted">—</span>
  return <a href={`${api.manualFileUrl(manualId)}#page=${page}`} target="_blank" rel="noreferrer">p. {page}</a>
}

function RevisionBadge({ status }: { status: SeasonDocument['revision_status'] }) {
  const tone = status === 'current' ? 'approved' : status === 'historical_revision' ? 'superseded' : 'draft'
  const label = status === 'current' ? 'current revision' : status === 'historical_revision' ? 'historical revision'
    : 'not structured'
  return <StateBadge state={tone} label={label} />
}

// --- structure -----------------------------------------------------------------------------------------------------

export function StructurePanel({ manual }: { manual: Manual }) {
  const summary = useLoad<StructureSummary>(() => api.structure(manual.id), [manual.id])
  const build = useAction()
  const [tab, setTab] = useState<'rules' | 'tables' | 'checks' | 'worksheet'>('rules')
  const code = summary.error instanceof ApiRequestError ? summary.error.code : null
  const { reload } = summary
  useEffect(() => { // structuring runs right after processing: poll until it finishes
    if (code !== 'structuring') return undefined
    const timer = window.setInterval(() => void reload(), 1500)
    return () => window.clearInterval(timer)
  }, [code, reload])
  if (code === 'structuring') return <p className="muted" role="status">Structuring the manual into rules and tables…</p>
  if (code === 'wrong_season') {
    return <p className="notice notice-error">{(summary.error as ApiRequestError).message}</p>
  }
  if (code === 'not_structured') {
    return (
      <div>
        <p className="muted">This manual has been processed but not yet structured into rules and scoring tables
          (manuals processed before 2026-11-28 need this once).</p>
        <WriteGate>
          <button type="button" disabled={build.busy}
            onClick={() => void build.run(async () => { await api.structureManual(manual.id); await summary.reload() })}>
            Structure now</button>
        </WriteGate>
        <ErrorNotice error={build.error} />
      </div>
    )
  }
  if (summary.loading || summary.error || !summary.data) return <LoadState loading={summary.loading} error={summary.error} />
  const data = summary.data
  const tabs = [['rules', `Rules (${data.rules})`], ['tables', `Scoring tables (${data.scoring_tables.length})`],
    ['checks', `Conflicts and checks (${data.conflicts + data.checks.length})`], ['worksheet', 'Game spec worksheet']] as const
  return (
    <div>
      <p className="notice notice-warn small">{UNVERIFIED_NOTE}</p>
      {data.ocr_stage && <OcrStatus manualId={manual.id} stage={data.ocr_stage} onChanged={() => void summary.reload()} />}
      <p className="small">
        Document: {data.document.document_type.replace('_', ' ')} · version{' '}
        <strong>{data.document.version ?? 'not stated as one version'}</strong>
        {data.document.version_note && <span className="muted"> ({data.document.version_note})</span>}
        {' '}· rule families {Object.entries(data.rule_families).map(([f, n]) => `${f} ${n}`).join(', ') || 'none'}
      </p>
      <div className="tabs" role="tablist">
        {tabs.map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)}>{label}</button>
        ))}
      </div>
      {tab === 'rules' && <RulesView manual={manual} families={Object.keys(data.rule_families)} />}
      {tab === 'tables' && <TablesView manual={manual} />}
      {tab === 'checks' && <ChecksView manual={manual} summary={data} />}
      {tab === 'worksheet' && <WorksheetView manual={manual} />}
    </div>
  )
}

function RulesView({ manual, families }: { manual: Manual; families: string[] }) {
  const [family, setFamily] = useState<string>('')
  const [open, setOpen] = useState<string | null>(null)
  const rules = useLoad(() => api.rules(manual.id, family || undefined), [manual.id, family])
  return (
    <div>
      <div className="form-row">
        <label>Family
          <select value={family} onChange={(e) => setFamily(e.target.value)} aria-label="Rule family">
            <option value="">All</option>
            {families.map((f) => <option key={f} value={f}>{f}</option>)}
          </select>
        </label>
      </div>
      {open && <RuleCard manual={manual} ruleId={open} onOpen={setOpen} onClose={() => setOpen(null)} />}
      <LoadState loading={rules.loading} error={rules.error} />
      {rules.data && (
        <DataTable rows={rules.data.rules as unknown as Record<string, unknown>[]}
          columns={['rule_id', 'title', 'page', 'penalty_terms', 'references', 'confidence']}
          empty="No rules were recognized."
          render={{
            rule_id: (r) => <button type="button" className="link" onClick={() => setOpen(r.rule_id as string)}>
              {r.rule_id as string}</button>,
            page: (r) => <PageLink manualId={manual.id} page={r.page as number} />,
            penalty_terms: (r) => (r.penalty_terms as string[]).join(', ') || '—',
            references: (r) => (r.references as string[]).join(', ') || '—',
          }} />
      )}
    </div>
  )
}

function RuleCard({ manual, ruleId, onOpen, onClose }: { manual: Manual; ruleId: string; onOpen: (id: string) => void;
  onClose: () => void }) {
  const rule = useLoad<RuleDetail>(() => api.rule(manual.id, ruleId), [manual.id, ruleId])
  if (rule.loading || rule.error || !rule.data) return <LoadState loading={rule.loading} error={rule.error} />
  const r = rule.data
  const refs = (ids: string[]) => ids.length ? ids.map((id) => (
    <button key={id} type="button" className="link" onClick={() => onOpen(id)}>{id} </button>)) : <span className="muted">none</span>
  return (
    <article className="card" aria-label={`Rule ${r.rule_id}`}>
      <h4>{r.rule_id} {r.title} <span className="small muted">({r.confidence} confidence)</span></h4>
      <p className="small">Section {r.section.number} {r.section.title} · pages{' '}
        {r.pages.map((p) => <span key={p}><PageLink manualId={manual.id} page={p} /> </span>)}
        · document version {r.document_version ?? 'per section'}</p>
      <p>{r.text}</p>
      {r.violation && <p><strong>Violation:</strong> {r.violation}</p>}
      {r.notes && <p className="small muted">{r.notes}</p>}
      <p className="small">Machine reading (unverified): {[
        r.modality.prohibition && 'prohibition', r.modality.requirement && 'requirement', r.modality.permission && 'permission',
      ].filter(Boolean).join(', ') || 'no modality cue'}{r.periods.length > 0 && <> · periods {r.periods.join(', ')}</>}
        {r.penalty_terms.length > 0 && <> · penalties {r.penalty_terms.join(', ')}</>}</p>
      {r.exceptions.length > 0 && <p className="small">Exceptions: {r.exceptions.join(' · ')}</p>}
      <p className="small">References: {refs(r.references)} · Referenced by: {refs(r.referenced_by)}</p>
      {r.flags.length > 0 && <p className="small muted">Flags: {r.flags.join(', ')}</p>}
      <button type="button" className="secondary" onClick={onClose}>Close</button>
    </article>
  )
}

function TablesView({ manual }: { manual: Manual }) {
  const tables = useLoad<{ tables: ScoringTable[] }>(() => api.scoringTables(manual.id), [manual.id])
  if (tables.loading || tables.error || !tables.data) return <LoadState loading={tables.loading} error={tables.error} />
  if (!tables.data.tables.length) return <p className="muted">No points table was recognized in this manual.</p>
  return (
    <>
      {tables.data.tables.map((table) => (
        <div key={`${table.table}-${table.page}`}>
          <h4>{table.caption} · <PageLink manualId={manual.id} page={table.page} /></h4>
          <p className="small muted">{table.note}. A flagged row was not placed with confidence: enter it from the
            manual.</p>
          <div className="table-scroll">
            <table className="grid compact">
              <thead><tr><th>Group</th><th>Row</th>{table.columns.map((c) => <th key={c}>{c}</th>)}<th>Conditions</th>
                <th>Flags</th></tr></thead>
              <tbody>
                {table.rows.map((row, i) => (
                  <tr key={i} className={row.flags.length ? 'flagged' : undefined}>
                    <td>{row.group ?? ''}</td><td>{row.label}</td>
                    {table.columns.map((c) => <td key={c}>{c in row.values ? (row.values[c] ?? '–') : ''}</td>)}
                    <td>{row.conditions.join('; ')}</td>
                    <td>{[...row.flags, ...(row.unassigned_values.length ? [`unplaced: ${row.unassigned_values.join(' ')}`] : [])]
                      .join(', ')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {(table.text_cells ?? []).length > 0 && (
            <div className="notice notice-warn small" aria-label={`Text cells of ${table.caption}`}>
              <p>Cells printed as text, not a number. They are not values, but one can change a value or a threshold:
                check each and record what it changes in the season scoring configuration.</p>
              <ul>{(table.text_cells ?? []).map((cell, i) => (
                <li key={i}><PageLink manualId={manual.id} page={cell.page} />: “{cell.text}”</li>
              ))}</ul>
            </div>
          )}
        </div>
      ))}
    </>
  )
}

function ChecksView({ manual, summary }: { manual: Manual; summary: StructureSummary }) {
  const conflicts = summary.conflict_list ?? []
  return (
    <div>
      <h4>Conflicts ({conflicts.length})</h4>
      {conflicts.length === 0 ? <p className="muted">None found.</p> : (
        <ul>{conflicts.map((c, i) => (
          <li key={i}><strong>{c.kind.replaceAll('_', ' ')}</strong>: {c.rule_id}{c.reference ? ` → ${c.reference}` : ''}
            {' '}{c.pages ? c.pages.map((p, j) => <span key={`${p}-${j}`}><PageLink manualId={manual.id} page={p} /> </span>)
              : <PageLink manualId={manual.id} page={c.page} />} — {c.note}</li>
        ))}</ul>
      )}
      <h4>Checks ({summary.checks.length})</h4>
      {summary.checks.length === 0 ? <p className="muted">No check raised anything.</p> : (
        <ul>{summary.checks.map((c, i) => <li key={i}><code>{c.code}</code> {JSON.stringify({ ...c, code: undefined })}</li>)}</ul>
      )}
      {summary.rule_check && (
        <p className="small">Rules re-checked against the raw page text: <strong>{summary.rule_check.verified} of{' '}
          {summary.rule_check.rules}</strong> found on their cited pages, with their references defined
          {summary.rule_check.problems.length > 0 && <> · {summary.rule_check.problems.length} problems:{' '}
            {summary.rule_check.problems.slice(0, 10).map((p) => `${p.rule_id} (${p.problem})`).join(', ')}</>}.</p>
      )}
      <p className="small">Pages without text: blank {summary.ocr.blank_pages?.join(', ') || 'none'} (nothing to read) ·
        image-only {summary.ocr.image_only_pages.join(', ') || 'none'}.</p>
    </div>
  )
}

function WorksheetView({ manual }: { manual: Manual }) {
  const sheet = useLoad<GameSpecWorksheet>(() => api.gameSpecWorksheet(manual.id), [manual.id])
  const [copied, setCopied] = useState(false)
  if (sheet.loading || sheet.error || !sheet.data) return <LoadState loading={sheet.loading} error={sheet.error} />
  const data = sheet.data
  const json = JSON.stringify(data.spec_json, null, 2)
  return (
    <div>
      <p className="notice notice-warn small">{data.note}</p>
      <p><strong>{data.markers}</strong> values are marked <code>UNVERIFIED (machine-extracted …)</code>. Not extracted:
        {' '}{data.not_extracted.join(', ')}.</p>
      {data.needs_attention.length > 0 && (
        <>
          <h4>Needs attention</h4>
          <ul>{data.needs_attention.map((n, i) => (
            <li key={i}>{n.row ? <><strong>{n.row}</strong> (<PageLink manualId={manual.id} page={n.page} />): </> : null}
              {n.reason}</li>
          ))}</ul>
        </>
      )}
      <p className="small">Copy the draft, check and complete it, then save it on the <Link to="/inputs/game">game spec
        page</Link>. A draft that still holds a marker cannot be submitted or approved.</p>
      <button type="button" className="secondary" onClick={() => {
        void navigator.clipboard?.writeText(json).then(() => setCopied(true), () => setCopied(false))
      }}>{copied ? 'Copied' : 'Copy draft JSON'}</button>
      <pre className="page-text" data-testid="worksheet-json">{json}</pre>
    </div>
  )
}

// --- search --------------------------------------------------------------------------------------------------------

export function ManualSearch({ season }: { season: number }) {
  const [query, setQuery] = useState('')
  const [history, setHistory] = useState(false)
  const [answer, setAnswer] = useState<SearchAnswer | null>(null)
  const action = useAction()
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!query.trim()) return
    void action.run(async () => setAnswer(await api.manualSearch(season, query.trim(), history)))
  }
  return (
    <div>
      <form className="form-row" onSubmit={submit} role="search">
        <label>Rule ID or words<input value={query} onChange={(e) => setQuery(e.target.value)} maxLength={300}
          placeholder="G301, or: points for parking" aria-label="Search the manual" /></label>
        <label className="check"><input type="checkbox" checked={history} onChange={(e) => setHistory(e.target.checked)} />
          include earlier revisions</label>
        <button type="submit" disabled={action.busy}>Search {season}</button>
      </form>
      <ErrorNotice error={action.error} />
      {answer && <SearchResults answer={answer} />}
    </div>
  )
}

const OCR_LABELS: Record<string, string> = {
  ocr_unavailable: 'image-only, no OCR engine installed', not_run: 'image-only, OCR not run yet',
  running: 'image-only, OCR running', ocr_applied: 'image-only, OCR found no text',
}

export function OcrStatus({ manualId, stage, onChanged }: { manualId: number; stage: OcrStage; onChanged: () => void }) {
  const run = useAction()
  useEffect(() => { // OCR runs after the response: poll until it finishes
    if (stage.status !== 'running') return undefined
    const timer = window.setInterval(onChanged, 3000)
    return () => window.clearInterval(timer)
  }, [stage.status, onChanged])
  const figures = stage.status === 'ocr_applied'
    ? `${stage.figures_read} figures read (${stage.figures_with_text} with text)${stage.complete ? '' : ', not all yet'}`
    : null
  const label = stage.status === 'ocr_applied' ? (stage.complete ? 'read' : 'partly read')
    : stage.status === 'running' ? 'running…' : stage.status === 'ocr_unavailable' ? 'no OCR engine installed'
      : 'not run yet'
  return (
    <div className="small" aria-label="OCR">
      <p>OCR (unverified text from images): <strong>{label}</strong>
        {figures && <> · {figures}</>}
        {stage.status === 'ocr_applied' && stage.image_only_pages.some((n) => !stage.unprocessed_pages.includes(n)) && (
          <> · image-only pages read: {stage.image_only_pages.filter((n) => !stage.unprocessed_pages.includes(n)).join(', ')}</>
        )}
        {stage.unprocessed_pages.length > 0 && <> · <strong>pages not searchable: {stage.unprocessed_pages.join(', ')}</strong></>}
        {stage.blank_pages.length > 0 && <> · blank pages {stage.blank_pages.join(', ')} (nothing to read)</>}</p>
      {!stage.complete && stage.status !== 'running' && stage.status !== 'ocr_unavailable' && (
        <WriteGate>
          <button type="button" className="secondary" disabled={run.busy}
            onClick={() => void run.run(async () => { await api.ocrManual(manualId); onChanged() })}>
            {stage.status === 'ocr_applied' ? 'Finish reading with OCR' : 'Read images with OCR'}</button>
        </WriteGate>
      )}
      <ErrorNotice error={run.error} />
    </div>
  )
}

function CoverageNotice({ answer }: { answer: SearchAnswer }) {
  const coverage = answer.coverage
  if (!coverage) return null
  if (coverage.fully_searchable) return <p className="small muted">{coverage.note}</p>
  return (
    <p className="notice notice-warn small" role="status" aria-label="Search coverage">Not every page was searched:{' '}
      {coverage.unsearchable_pages.map((d) => `${d.filename} pages ${d.pages.join(', ')} (${
        OCR_LABELS[d.ocr_status] ?? d.ocr_status})`).join('; ')}.{' '}
      {coverage.note}</p>
  )
}

function SearchResults({ answer }: { answer: SearchAnswer }) {
  if (answer.answer_status === 'no_structured_manual') {
    return <p className="notice notice-warn">No structured {answer.season} manual exists yet, so nothing can be cited.
      Rules from other seasons are never used.</p>
  }
  if (answer.answer_status === 'insufficient_evidence') {
    return (
      <>
        <p className="notice notice-warn">The {answer.season} manual does not support an answer to
          “{answer.query}”{answer.reason ? `: ${answer.reason}` : ''}. Nothing is inferred.</p>
        <CoverageNotice answer={answer} />
      </>
    )
  }
  return (
    <div>
      <p className="small muted">{answer.note}</p>
      <CoverageNotice answer={answer} />
      {answer.newer_uploads_not_current.length > 0 && (
        <p className="notice notice-warn">A later upload is not the searched revision yet:{' '}
          {answer.newer_uploads_not_current.map((d) => `#${d.manual_id} ${d.filename} (${d.processing_status}${
            d.structured ? '' : ', not structured'})`).join('; ')}. Results come from an earlier revision.</p>
      )}
      <ol className="search-results">
        {answer.results.map((r, i) => (
          <li key={i}>
            <p className="small">
              <StateBadge state={r.evidence_type === 'rule_text' ? 'established' : 'draft'}
                label={r.evidence_type === 'rule_text' ? 'rule text'
                  : r.evidence_type === 'ocr_text_unverified' ? 'OCR text (unverified)' : 'manual text'} />{' '}
              <RevisionBadge status={r.citation.revision_status} />{' '}
              {r.citation.filename} · version {r.citation.document_version ?? 'per section'} ·{' '}
              <PageLink manualId={r.citation.manual_id} page={r.citation.page} />
              {r.citation.section?.number && <> · §{r.citation.section.number} {r.citation.section.title}</>}
              {r.rule_id && <> · <strong>{r.rule_id}</strong> {r.title}</>}
            </p>
            {r.conflicted && <p className="notice notice-error small">This rule is defined more than once with different
              text (also on {r.other_definition_pages?.map((n) => `p. ${n}`).join(', ')}). Check the manual.</p>}
            <blockquote>{r.passage}</blockquote>
            {r.violation && <p className="small"><strong>Violation:</strong> {r.violation}</p>}
            {r.interpretation && r.interpretation.penalty_terms.length > 0 && (
              <p className="small muted">Machine reading (unverified): penalties {r.interpretation.penalty_terms.join(', ')}</p>
            )}
          </li>
        ))}
      </ol>
    </div>
  )
}

// --- revisions -----------------------------------------------------------------------------------------------------

export function RevisionCompare({ documents }: { documents: SeasonDocument[] }) {
  const structured = documents.filter((d) => d.structured)
  const [oldId, setOldId] = useState<number | null>(structured[1]?.manual_id ?? null)
  const [newId, setNewId] = useState<number | null>(structured[0]?.manual_id ?? null)
  const [result, setResult] = useState<RevisionComparison | null>(null)
  const action = useAction()
  if (structured.length < 2) return <p className="muted">Comparing needs two structured documents for this season.</p>
  const option = (d: SeasonDocument) => (
    <option key={d.manual_id} value={d.manual_id}>#{d.manual_id} {d.filename} ({d.version ?? 'per-section versions'})</option>
  )
  return (
    <div>
      <div className="form-row">
        <label>Earlier<select value={oldId ?? ''} onChange={(e) => setOldId(Number(e.target.value))}
          aria-label="Earlier document">{structured.map(option)}</select></label>
        <label>Later<select value={newId ?? ''} onChange={(e) => setNewId(Number(e.target.value))}
          aria-label="Later document">{structured.map(option)}</select></label>
        <button type="button" disabled={action.busy || oldId === null || newId === null || oldId === newId}
          onClick={() => void action.run(async () => setResult(await api.compareManuals(oldId!, newId!)))}>Compare</button>
      </div>
      <ErrorNotice error={action.error} />
      {result && (
        <div>
          <p className="notice notice-warn small">{result.note}</p>
          {result.review_needed && <p className="notice notice-error">Game spec versions drafted from the earlier
            document may need review: {result.specs_from_old_document.map((s) => `v${s.version} (${s.status})`).join(', ')}.</p>}
          <p>Rules added: {result.rules.added.join(', ') || 'none'} · removed: {result.rules.removed.join(', ') || 'none'}
            {' '}· changed: {result.rules.changed.length}</p>
          <DataTable rows={result.rules.changed as unknown as Record<string, unknown>[]}
            columns={['rule_id', 'fields', 'similarity']} empty="No rule text changed."
            render={{ fields: (r) => (r.fields as string[]).join(', ') }} />
          <h4>Scoring rows</h4>
          <DataTable rows={result.scoring_rows.changed.map((c) => ({ ...c, old_values: JSON.stringify(c.old_values),
            new_values: JSON.stringify(c.new_values) }))} columns={['table', 'row', 'old_values', 'new_values']}
            empty="No scoring value changed." />
          {(result.scoring_rows.added.length > 0 || result.scoring_rows.removed.length > 0) && (
            <p className="small">Rows added: {result.scoring_rows.added.join('; ') || 'none'} · removed:{' '}
              {result.scoring_rows.removed.join('; ') || 'none'}</p>
          )}
        </div>
      )}
    </div>
  )
}

export { RevisionBadge }
