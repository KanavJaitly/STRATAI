import { dashboardApi } from '../../api/dashboard'
import { loadMatchVideo, matchVideoFile } from '../../auth/api'
import { useAuth } from '../../auth/authState'
import { ErrorNotice, LoadState, SuccessNotice, useAction, useLoad } from '../../components/common'
import { useSession } from '../../state/session'
import { useWriteAccess } from '../../state/useWriteAccess'
import { useResource } from '../../components/useResource'
import { PageHeader } from '../common'
import { ResourceView, When } from '../display'

/** System status (P8-M1 (g)): liveness and readiness exactly as the probes report them. */
export function StatusPage() {
  const health = useResource((signal) => dashboardApi.health(signal), 'health')
  const ready = useResource((signal) => dashboardApi.ready(signal), 'ready')
  const { access } = useSession()
  const { signedIn, can } = useAuth()
  useWriteAccess()
  return (
    <>
      <PageHeader title="System status" subtitle={"Is everything working?"} />
      <section className="card" aria-labelledby="liveness">
        <h2 id="liveness">Server</h2>
        <ResourceView resource={health} what="Server">
          {(h) => <p><span className={`badge badge-${h.status === 'ok' ? 'ok' : 'warn'}`}>{h.status === 'ok' ? 'Working' : h.status}</span></p>}
        </ResourceView>
      </section>
      <section className="card" aria-labelledby="readiness">
        <h2 id="readiness">Database</h2>
        <ResourceView resource={ready} what="Database">
          {(r) => (
            <>
              <p><span className={`badge badge-${r.status === 'ready' ? 'ok' : 'bad'}`}>{r.status === 'ready' ? 'Working' : r.status}</span></p>
              {r.status !== 'ready' && <dl className="facts">
                {Object.entries(r.checks).map(([name, value]) => <div key={name} className="fact-row"><dt>{name}</dt><dd>{value}</dd></div>)}
              </dl>}
            </>
          )}
        </ResourceView>
      </section>
      <section className="card" aria-labelledby="writes">
        <h2 id="writes">Saving changes</h2>
        <p>{access ? (access.writes_enabled ? (access.token_accepted ? 'You can save changes.' : 'Saving works, but not from this account.') : 'Saving is turned off on this server.') : 'Not known: the server did not answer.'}</p>
      </section>
      {signedIn && can('platform_inputs') && <MatchVideoLoader />}
      <section className="card" aria-labelledby="about">
        <h2 id="about">If a page says something is not available</h2>
        <p>This page only checks the server and the database. Each page says for itself when a prediction or some data
          is missing, and why. StratAI never fills a gap with a made-up number. Live alliance selection ranks teams with a
          simple rule, because the playoff predictions have not passed their accuracy check.</p>
      </section>
    </>
  )
}

/** Loading frcscout.app's match-video file (data/match_video.py): the numbers on team pages and the replay links. */
function MatchVideoLoader() {
  const file = useLoad(matchVideoFile, [])
  const action = useAction()
  const loaded = file.data?.loaded
  const load = async () => { if (await action.run(loadMatchVideo, 'Loaded the newest match video data.')) await file.reload() }
  return (
    <section className="card" aria-labelledby="video-data">
      <h2 id="video-data">Match video data</h2>
      <p>Numbers another project, <a href="https://frcscout.app/" target="_blank" rel="noopener">FRC Vision Scout</a>, measured from
        match videos. They appear on team pages, and its replays are linked from matches. They never change StratAI&apos;s ratings or predictions.</p>
      <LoadState loading={file.loading} error={file.error} />
      {file.data && <p>{loaded ? <>Loaded: {loaded.season} season, {loaded.teams.toLocaleString('en-US')} teams, measured <When value={loaded.measured_at} />.</>
        : 'Not loaded yet.'}</p>}
      <button type="button" onClick={load} disabled={action.busy || file.loading}>
        {action.busy ? 'Loading… this can take a minute' : loaded ? 'Get the newest data' : 'Load match video data'}</button>
      {action.error != null && <ErrorNotice error={action.error} />}
      {action.message && <SuccessNotice message={action.message} />}
    </section>
  )
}
