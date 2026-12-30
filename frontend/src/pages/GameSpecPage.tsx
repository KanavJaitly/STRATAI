import { PageHeader } from '../dashboard/common'
import { useState } from 'react'
import { Link } from 'react-router-dom'

import { api } from '../api/client'
import type { SpecVerification, VerificationItem, VerificationState } from '../api/managerTypes'
import type { Manual, SpecState, SpecVersion } from '../api/types'
import {
  ErrorNotice, LoadState, Section, Sha, StateBadge, SuccessNotice, When, WriteGate, useAction, useLoad,
} from '../components/common'
import { RowsEditor } from '../components/RowsEditor'
import { useSession } from '../state/session'
import {
  emptyAction, emptyElement, emptyRule, emptySpecForm, fromSpecJson, toSpecJson,
  type ActionRow, type ElementRow, type RuleRow, type SpecForm,
} from './specForm'

const STAGES: { state: SpecState | 'source_uploaded'; label: string }[] = [
  { state: 'source_uploaded', label: 'Manual uploaded' },
  { state: 'structured_spec_incomplete', label: 'Game details not finished' },
  { state: 'draft_complete_not_submitted', label: 'Finished, not sent for review' },
  { state: 'awaiting_human_review', label: 'Waiting for review' },
  { state: 'reviewed_approved', label: 'Approved' },
]

const PERIODS = ['auto', 'teleop', 'endgame'] as const

function SpecEditor({ season, manuals, base, onSaved }: {
  season: number; manuals: Manual[]; base: SpecVersion | null; onSaved: (saved: SpecVersion) => void
}) {
  const { actor } = useSession()
  const [form, setForm] = useState<SpecForm>(() => (base ? fromSpecJson(base.spec_json) : emptySpecForm()))
  const [manualId, setManualId] = useState<string>(() => String(base?.manual_id ?? manuals.at(-1)?.id ?? ''))
  const action = useAction()
  const set = (patch: Partial<SpecForm>) => setForm((f) => ({ ...f, ...patch }))
  const elementIds = form.field_elements.map((e) => e.element_id).filter(Boolean)

  const [prefill, setPrefill] = useState<string | null>(null)
  const fillFromWorksheet = () => action.run(async () => {
    const sheet = await api.gameSpecWorksheet(Number(manualId))
    setForm(fromSpecJson(sheet.spec_json as SpecVersion['spec_json']))
    setPrefill(`Filled in from manual ${manualId}: ${sheet.markers} values are marked UNVERIFIED and ` +
      `${sheet.needs_attention.length} rows need a closer look. Check every value on its page in the manual and replace each ` +
      'mark. It cannot be approved while any mark is left.')
  })

  const save = () => action.run(async () => {
    const saved = await api.saveSpec(season, {
      spec_json: toSpecJson(form), created_by: actor, manual_id: manualId ? Number(manualId) : null,
      based_on_id: base?.id ?? null,
    })
    onSaved(saved)
  }, 'Saved as a new version.')

  return (
    <form onSubmit={(e) => { e.preventDefault(); void save() }} className="spec-editor">
      <p className="muted small">
        {base ? `Starting from version ${base.version}. Saving creates a new version; version ${base.version} is kept unchanged.`
          : 'Starting from blank. Enter what the manual says and the section it comes from.'}
      </p>
      <div className="form-grid">
        <label>Game name<input value={form.game_name} onChange={(e) => set({ game_name: e.target.value })} aria-label="Spec game name" /></label>
        <label>Manual title<input value={form.manual_title} onChange={(e) => set({ manual_title: e.target.value })} aria-label="Manual title" /></label>
        <label>Manual version<input value={form.manual_version} onChange={(e) => set({ manual_version: e.target.value })} aria-label="Manual version" /></label>
        <label>
          Entered from manual
          <select value={manualId} onChange={(e) => setManualId(e.target.value)} aria-label="Entered from manual">
            <option value="">(not linked)</option>
            {manuals.map((m) => <option key={m.id} value={m.id}>#{m.id} {m.filename}</option>)}
          </select>
        </label>
        {manualId && (
          <button type="button" className="secondary" disabled={action.busy}
            onClick={() => void fillFromWorksheet()}>Fill in from this manual</button>
        )}
        <label>Auto (s)<input value={form.auto_seconds} inputMode="numeric" onChange={(e) => set({ auto_seconds: e.target.value })} aria-label="Auto seconds" /></label>
        <label>Teleop incl. endgame (s)<input value={form.teleop_seconds} inputMode="numeric" onChange={(e) => set({ teleop_seconds: e.target.value })} aria-label="Teleop seconds" /></label>
        <label>Endgame (s)<input value={form.endgame_seconds} inputMode="numeric" onChange={(e) => set({ endgame_seconds: e.target.value })} aria-label="Endgame seconds" /></label>
      </div>
      {prefill && <p className="notice notice-warn small" role="status">{prefill}</p>}
      <datalist id="element-ids">{elementIds.map((id) => <option key={id} value={id} />)}</datalist>
      <RowsEditor<ElementRow> label="Field elements" rows={form.field_elements} newRow={emptyElement}
        onChange={(rows) => set({ field_elements: rows })}
        columns={[
          { key: 'element_id', label: 'ID' }, { key: 'name', label: 'Name' },
          { key: 'count', label: 'Count', type: 'number', width: '5em' }, { key: 'element_type', label: 'Type' },
          { key: 'manual_section', label: 'Manual §' },
        ]} />
      <RowsEditor<ActionRow> label="Scoring actions" rows={form.scoring_actions} newRow={emptyAction}
        onChange={(rows) => set({ scoring_actions: rows })}
        columns={[
          { key: 'action_id', label: 'ID' }, { key: 'name', label: 'Name' },
          { key: 'period', label: 'Period', type: 'select', options: PERIODS },
          { key: 'points', label: 'Points', type: 'number', width: '5em' }, { key: 'unit', label: 'Unit' },
          { key: 'field_element_id', label: 'Element', list: 'element-ids' },
          { key: 'action_type', label: 'Action type' }, { key: 'manual_section', label: 'Manual §' },
        ]} />
      <RowsEditor<RuleRow> label="Ranking-point rules" rows={form.ranking_point_rules} newRow={emptyRule}
        onChange={(rows) => set({ ranking_point_rules: rows })}
        columns={[
          { key: 'rule_id', label: 'ID' }, { key: 'description', label: 'Description' },
          { key: 'ranking_points', label: 'RP', type: 'number', width: '5em' }, { key: 'manual_section', label: 'Manual §' },
        ]} />
      <button type="submit" disabled={action.busy}>Save as new version</button>
      <ErrorNotice error={action.error} />
      <SuccessNotice message={action.message} />
    </form>
  )
}

function VersionDetail({ spec, onChanged, onEdit }: { spec: SpecVersion; onChanged: () => void; onEdit: () => void }) {
  const { actor } = useSession()
  const [note, setNote] = useState('')
  const action = useAction()
  return (
    <div className="detail" data-testid="spec-detail">
      <h3>Version {spec.version} <StateBadge state={spec.status} /></h3>
      <dl className="facts">
        <dt>Entered by</dt><dd>{spec.created_by}, <When value={spec.created_at} /></dd>
        <dt>Complete</dt><dd>{spec.complete ? 'yes' : 'no'}</dd>
        <dt>Fingerprint (sha256)</dt><dd><Sha value={spec.spec_sha256} /></dd>
        <dt>Based on</dt><dd>{spec.based_on_id ? `#${spec.based_on_id}` : '—'}</dd>
        <dt>Manual</dt><dd>{spec.manual_id ? `#${spec.manual_id}` : 'not linked'}</dd>
        {spec.reviewed_by && <><dt>Reviewed</dt><dd>{spec.reviewed_by}, <When value={spec.reviewed_at} />{spec.review_note && `: “${spec.review_note}”`}</dd></>}
      </dl>
      {spec.validation_errors.length > 0 && (
        <div className="notice notice-warn">
          <strong>Still incomplete ({spec.validation_errors.length}):</strong>
          <ul>{spec.validation_errors.map((e, i) => <li key={i}><code>{e.field || '(spec)'}</code>: {e.message}</li>)}</ul>
        </div>
      )}
      <WriteGate>
        <div className="actions">
          <button type="button" className="secondary" onClick={onEdit}>Start a new version from this one</button>
          {spec.status === 'draft' && (
            <button type="button" disabled={!spec.complete || action.busy}
              title={spec.complete ? '' : 'Fill in everything before sending it for review'}
              onClick={() => void action.run(async () => { await api.submitSpec(spec.id); onChanged() }, 'Sent for review.')}>
              Send for review
            </button>
          )}
        </div>
        {spec.status === 'awaiting_review' && (
          <div className="review-box">
            <p className="small">
              Reviewing as <strong>{actor}</strong>. If you approve it, StratAI uses this version for {spec.season}
              instead of any earlier one.
            </p>
            <label>Review note<textarea value={note} onChange={(e) => setNote(e.target.value)} aria-label="Review note" /></label>
            <div className="actions">
              <button type="button" disabled={action.busy}
                onClick={() => void action.run(async () => { await api.reviewSpec(spec.id, { reviewer: actor, approve: true, note }); onChanged() }, 'Approved.')}>
                Approve
              </button>
              <button type="button" className="secondary" disabled={action.busy || !note.trim()}
                title={note.trim() ? '' : 'Write a note to say what to change'}
                onClick={() => void action.run(async () => { await api.reviewSpec(spec.id, { reviewer: actor, approve: false, note }); onChanged() }, 'Returned for changes.')}>
                Return for changes
              </button>
            </div>
          </div>
        )}
      </WriteGate>
      <ErrorNotice error={action.error} />
      <SuccessNotice message={action.message} />
      <VerificationPanel spec={spec} onChanged={onChanged} />
    </div>
  )
}

const STATE_TONE: Record<VerificationState, string> = {
  draft: 'draft', machine_verified: 'computed', needs_review: 'incomplete', rejected: 'missing',
  awaiting_review: 'awaiting_review', approved: 'approved', superseded: 'superseded',
}
const STATE_LABEL: Record<VerificationState, string> = {
  draft: 'draft (not checked)', machine_verified: 'checked by computer (not approved)', needs_review: 'needs review',
  rejected: 'sent back by the reviewer', awaiting_review: 'waiting for a person to review', approved: 'approved by a reviewer',
  superseded: 'replaced by a newer version',
}

export function VerificationBadge({ state }: { state: VerificationState }) {
  return <StateBadge state={STATE_TONE[state]} label={STATE_LABEL[state]} />
}

function Items({ title, items, manualId }: { title: string; items: VerificationItem[]; manualId: number | null }) {
  if (!items.length) return null
  return (
    <details open={title !== 'Matches the manual'}>
      <summary>{title} ({items.length})</summary>
      <ul className="small">{items.map((item, i) => (
        <li key={i}><code>{item.item}</code>
          {item.spec !== undefined && <> · spec {String(item.spec)}</>}
          {item.source !== undefined && <> · manual {String(item.source)}</>}
          {item.value !== undefined && <> · {String(item.value)}</>}
          {item.condition && <> · condition “{item.condition}”</>}
          {typeof item.text_cell === 'string' && <> · printed as text “{item.text_cell}”</>}
          {item.page && manualId && <> · <a href={`${api.manualFileUrl(manualId)}#page=${item.page}`} target="_blank"
            rel="noreferrer">p. {item.page}</a></>}
          {item.correction && <> · <strong>proposed correction: {String(item.correction.to)}</strong></>}
          {item.note && <span className="muted"> — {item.note}</span>}</li>
      ))}</ul>
    </details>
  )
}

function VerificationPanel({ spec, onChanged }: { spec: SpecVersion; onChanged: () => void }) {
  const { actor } = useSession()
  const data = useLoad<SpecVerification>(() => api.specVerification(spec.id), [spec.id])
  const [correct, setCorrect] = useState(false)
  const run = useAction()
  const report = data.data?.report
  return (
    <div className="card" aria-label="Automatic check">
      <h4>Automatic check {data.data && <VerificationBadge state={data.data.state} />}</h4>
      <p className="small muted">StratAI compares these values with the points tables in the manual. That does not approve them:
        a person still has to, and only approved details are used.</p>
      <LoadState loading={data.loading} error={data.error} />
      {!spec.manual_id && <p className="notice notice-warn small">This version is not linked to a manual, so it cannot be
        checked. Save a new version with “Entered from manual” set.</p>}
      {spec.manual_id && (
        <WriteGate>
          <div className="actions">
            <label className="check"><input type="checkbox" checked={correct} onChange={(e) => setCorrect(e.target.checked)} />
              save clear corrections as a new draft</label>
            <button type="button" className="secondary" disabled={run.busy}
              onClick={() => void run.run(async () => {
                const result = await api.verifySpec(spec.id, { requested_by: actor, apply_corrections: correct })
                await data.reload()
                onChanged() // the versions table's Verification column, and the corrected draft when one was saved
                return result
              }, 'Check saved.')}>Check against the manual</button>
          </div>
        </WriteGate>
      )}
      <ErrorNotice error={run.error} />
      <SuccessNotice message={run.message} />
      {report && (
        <>
          <p className="small">Match the manual: {report.counts.verified} · different: {report.counts.discrepancies} · unclear:{' '}
            {report.counts.ambiguous} · missing: {report.counts.missing} · for a person to decide:{' '}
            {report.counts.unsupported_interpretations}{report.markers_remaining && <> · <strong>UNVERIFIED marks remain</strong></>}</p>
          <Items title="Different from the manual" items={report.discrepancies} manualId={spec.manual_id} />
          <Items title="Unclear" items={report.ambiguous} manualId={spec.manual_id} />
          <Items title="Missing" items={report.missing} manualId={spec.manual_id} />
          <Items title="For a person to decide" items={report.unsupported_interpretations} manualId={spec.manual_id} />
          <Items title="Matches the manual" items={report.verified} manualId={spec.manual_id} />
        </>
      )}
    </div>
  )
}

export function GameSpecPage() {
  const { season } = useSession()
  const workflow = useLoad(() => api.workflow(season), [season])
  const manuals = useLoad(() => api.listManuals(season), [season])
  const specs = useLoad(() => api.listSpecs(season), [season])
  const states = useLoad(() => api.specVerificationStates(season), [season])
  const stateOf = new Map((states.data?.versions ?? []).map((v) => [v.spec_id, v.state]))
  const [selected, setSelected] = useState<number | null>(null)
  const [editing, setEditing] = useState<{ base: SpecVersion | null; key: number } | null>(null)
  const reloadAll = async () => {
    await Promise.all([workflow.reload(), manuals.reload(), specs.reload(), states.reload()])
  }
  const current = specs.data?.find((s) => s.id === selected) ?? null
  const state = workflow.data?.spec_state

  return (
    <>
      <PageHeader title="Game details" subtitle="What StratAI knows about this season's game." />
      <Section title={`${season} game details`}>
        <LoadState loading={workflow.loading && !workflow.data} error={workflow.error} />
        {workflow.data && (
          <>
            <ol className="stages" aria-label="Workflow state">
              {STAGES.map((s) => {
                const reached = s.state === 'source_uploaded' ? workflow.data!.source_uploaded : s.state === state
                return <li key={s.state} className={reached ? 'reached' : ''} aria-current={reached ? 'step' : undefined}>{s.label}</li>
              })}
            </ol>
            <p className="small">
              Now: <StateBadge state={workflow.data.spec_state} label={STAGES.find((s) => s.state === state)?.label ?? 'nothing entered yet'} />{' '}
              {workflow.data.approved_version !== null && <>· approved version {workflow.data.approved_version} </>}
              {workflow.data.entry_started_at && <>· started <When value={workflow.data.entry_started_at} /> (finish within 5 days)</>}
            </p>
            <p className="muted small">Uploading the manual is not enough: StratAI only uses game details that a person has checked and
              approved.</p>
          </>
        )}
      </Section>

      <Section title="Official manual">
        <LoadState loading={manuals.loading && !manuals.data} error={manuals.error} />
        {manuals.data && manuals.data.length === 0 && <p className="muted">No manual uploaded for {season}.</p>}
        {manuals.data && manuals.data.length > 0 && (
          <table className="grid">
            <thead><tr><th>#</th><th>File</th><th>Game</th><th>Size</th><th>Fingerprint</th><th>Uploaded</th></tr></thead>
            <tbody>
              {manuals.data.map((m) => (
                <tr key={m.id}>
                  <td>{m.id}</td>
                  <td><a href={api.manualFileUrl(m.id)}>{m.filename}</a></td>
                  <td>{m.game_name}</td>
                  <td>{(m.byte_size / 1024).toFixed(0)} KB</td>
                  <td><Sha value={m.content_sha256} /></td>
                  <td>{m.uploaded_by}, <When value={m.uploaded_at} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="small">Upload a manual on the <Link to="/manuals">Game manual</Link> page.</p>
      </Section>

      <Section title="Versions"
        actions={<WriteGate><button type="button" className="secondary" onClick={() => setEditing({ base: null, key: Date.now() })}>New blank version</button></WriteGate>}>
        <LoadState loading={specs.loading && !specs.data} error={specs.error} />
        {specs.data && specs.data.length === 0 && <p className="muted">Nothing entered yet.</p>}
        {specs.data && specs.data.length > 0 && (
          <table className="grid">
            <thead><tr><th>Version</th><th>Status</th><th>Automatic check</th><th>Complete</th><th>Entered by</th><th>Reviewed by</th><th>Fingerprint</th><th><span className="visually-hidden">Actions</span></th></tr></thead>
            <tbody>
              {[...specs.data].reverse().map((s) => (
                <tr key={s.id} className={s.id === selected ? 'selected' : ''}>
                  <td>{s.version}</td>
                  <td><StateBadge state={s.status} /></td>
                  <td>{stateOf.has(s.id) ? <VerificationBadge state={stateOf.get(s.id)!} /> : <span className="muted">…</span>}</td>
                  <td>{s.complete ? 'yes' : `no (${s.validation_errors.length})`}</td>
                  <td>{s.created_by}</td>
                  <td>{s.reviewed_by ?? '—'}</td>
                  <td><Sha value={s.spec_sha256} /></td>
                  <td><button type="button" className="link" onClick={() => setSelected(s.id)}>view</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {current && (
          <VersionDetail spec={current} onChanged={() => void reloadAll()}
            onEdit={() => setEditing({ base: current, key: Date.now() })} />
        )}
      </Section>

      {editing && (
        <Section title={editing.base ? `New version from version ${editing.base.version}` : 'New version'}
          actions={<button type="button" className="link" onClick={() => setEditing(null)}>close</button>}>
          <WriteGate>
            <SpecEditor key={editing.key} season={season} manuals={manuals.data ?? []} base={editing.base}
              onSaved={(saved) => { setSelected(saved.id); void reloadAll() }} />
          </WriteGate>
        </Section>
      )}
    </>
  )
}
