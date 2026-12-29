// Who could defend or feed in one match (2026-12-29), from our own scouting. The server decides (workspaces/role_ideas.py);
// this only words it. No odds: nobody has measured how many points defending or feeding is worth.

import { roleIdeas, type RoleIdea } from '../auth/api'
import { useAuth } from '../auth/authState'
import { useLoad } from '../components/common'
import type { Side } from '../api/dashboard'
import { ValidationBadge } from '../dashboard/display'
import { PartUnavailable } from './EventParts'

const VERB = { defense: 'defend', feeding: 'feed' } as const
const NAME = { defense: 'Defense', feeding: 'Feeding' } as const

function whyNone(idea: RoleIdea, minRating: number): string {
  const verb = VERB[idea.role]
  switch (idea.missing) {
    case 'not_enough_scouting':
      return `We need at least two scouts' ratings of a robot's ${idea.role} first.`
        + (idea.watch_more.length ? ` Watch ${idea.watch_more.join(', ')}.` : '')
    case 'nobody_rated_high_enough': return `Our scouts rated none of these robots ${minRating} or higher at ${idea.role}.`
    case 'better_off_scoring': return `The robots here that can ${verb} are more useful scoring.`
    case 'only_robot_has_the_other_role': return `The only robot here that can ${verb} already has the other job.`
    default: return 'Scoring has no number yet for every robot in this match.'
  }
}

export function RoleIdeas({ matchKey, side, news = 0 }: { matchKey: string; side: Side; news?: number }) {
  const allowed = useAuth().can('scouting_view')
  const { data, error, loading, reload } = useLoad(async () => (allowed ? roleIdeas(matchKey, side) : null), [matchKey, side, news, allowed])
  if (!allowed) return null
  const current = data?.match_key === matchKey && data.side === side ? data : null // never another match's ideas
  const given = current?.ideas.filter((i) => i.team_number !== null) ?? []
  return (
    <section className="card" aria-labelledby="role-ideas-heading">
      <div className="card-head"><h2 id="role-ideas-heading">Defense and feeding ideas</h2>
        <ValidationBadge validation={{ status: 'not_validated' }} compact /></div>
      <p className="small muted">From our own scouts&apos; ratings, for the {side} alliance. They don&apos;t change the chance to win or
        the odds: nobody has measured how many points defending or feeding is worth.</p>
      {error != null && <PartUnavailable what="the ideas" error={error} retry={reload} />}
      {loading && !current && <p className="loading" role="status">Loading ideas…</p>}
      {current && (
        <ul>
          {current.ideas.map((i) => (
            <li key={i.role}><strong>{NAME[i.role]}:</strong>{' '}
              {i.team_number === null ? <span className="muted">no idea for this match. {whyNone(i, current.min_rating)}</span>
                : <>have <strong>{i.team_number}</strong> {VERB[i.role]} <strong>{i.target_team_number}</strong>, {i.role === 'defense'
                  ? 'their best scorer' : 'our best scorer'}.{' '}
                <span className="small muted">Our scouts rated {i.team_number}&apos;s {i.role} {i.rating} out of 5, from {i.reports} reports.</span></>}
            </li>
          ))}
        </ul>
      )}
      {given.length === 2 && <p className="small">Doing both leaves only one robot scoring.</p>}
    </section>
  )
}
