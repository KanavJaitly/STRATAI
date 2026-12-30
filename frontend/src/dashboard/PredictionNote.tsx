// The one line each page with predictions carries (Sven, 2026-12-30): said once per page instead of beside every number.
// The figures are the ones measured in docs/ml_models.md section 14; the server's own evidence text is shown with them.

import { SCORE_RATING } from './labels'

const HOW = [
  'Win chances and rankings come from match scores alone. They get better as an event goes on.',
  'They were checked on 14,807 qualification matches of 2026, after that season had ended. The favorite won 80% of them, and 74% when a team had played fewer than 3 matches.',
  'They have never been tested on the 2027 game, or passed a check for playoff matches.',
  'Strategy odds come from a separate model that did not pass its accuracy check. Nobody has measured how much a plan changes a result.',
  'Defense and feeding come only from scouting, never from scores.',
]

export function PredictionNote({ model, evidence }: { /** The model that made this page's numbers, once known. */ model?: string | null;
  /** The server's own account of how they were checked. */ evidence?: (string | null | undefined)[] }) {
  const said = [...new Set((evidence ?? []).filter((e): e is string => !!e))]
  const scores = model === SCORE_RATING
  return (
    <details className="prediction-note no-print-fold">
      <summary><span>Predictions are estimates, not promises.{' '}
        {scores && 'They picked the winner in 80% of 2026 qualification matches, but are '}
        {scores ? 'not tested on the 2027 game.' : 'They have not been tested on the 2027 game.'}</span>{' '}
        <span className="more-link">How we tested them</span></summary>
      <ul>
        {(scores ? HOW : HOW.slice(3)).map((line) => <li key={line}>{line}</li>)}
        {said.map((line) => <li key={line}>{line}</li>)}
      </ul>
    </details>
  )
}
