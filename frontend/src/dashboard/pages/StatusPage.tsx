import { dashboardApi } from '../../api/dashboard'
import { useSession } from '../../state/session'
import { useWriteAccess } from '../../state/useWriteAccess'
import { useResource } from '../../components/useResource'
import { PageHeader } from '../common'
import { ResourceView } from '../display'

/** System status (P8-M1 (g)): liveness and readiness exactly as the probes report them. */
export function StatusPage() {
  const health = useResource((signal) => dashboardApi.health(signal), 'health')
  const ready = useResource((signal) => dashboardApi.ready(signal), 'ready')
  const { access } = useSession()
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
      <section className="card" aria-labelledby="about">
        <h2 id="about">If a page says something is not available</h2>
        <p>This page only checks the server and the database. Each page says for itself when a prediction or some data
          is missing, and why. StratAI never fills a gap with a made-up number. Live alliance selection ranks teams with a
          simple rule, because the playoff predictions have not passed their accuracy check.</p>
      </section>
    </>
  )
}
