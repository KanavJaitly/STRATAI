// A link to frcscout.app's page for a match: its video with every robot tracked (Sven, 2026-12-30). That site does not allow
// being shown inside another, so it opens in a new tab. Nothing is shown for a match it has no page for.

export function ReplayLink({ matchKey, name, className, children }: { matchKey: string; name: string; className?: string; children: string }) {
  return <a className={className} href={`https://frcscout.app/match/${encodeURIComponent(matchKey)}/play`} target="_blank" rel="noopener"
    aria-label={`${children}: ${name}, on frcscout.app (new tab)`}>{children}</a>
}
