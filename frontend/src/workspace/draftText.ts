// The live alliance page's served sentences, in everyday words. Only the wording changes: every number is the served one,
// and a sentence with no plain version here is shown exactly as served.

const REASONS: [RegExp, (...parts: string[]) => string][] = [
  [/^Projected alliance score (\S+) with teams (.+) \((fouls included|no fouls); not validated\)\.$/,
    (_, score, teams, fouls) => `Estimated alliance score: ${score} with teams ${teams} (${fouls === 'no fouls' ? 'fouls not counted' : 'fouls counted'}).`],
  [/^Estimated contribution (\S+) pts: (.+)\.$/, (_, points, parts) => `Adds about ${points} points: ${parts}.`],
  [/^Fills (\S+) of a (\S+)-pt (\w+) gap\.$/, (_, filled, gap, part) => `Covers ${filled} of the ${gap} points your alliance is short in ${part}.`],
  [/^Adds nothing to your (\w+) gap\.$/, (_, part) => `Does not help where your alliance is short in ${part}.`],
  [/^Your alliance has no gap against this event's playoff-level benchmark\.$/,
    () => 'Your alliance already scores at playoff level for this event in every part of the match.'],
  [/^Reliability (\S+), consistency (\S+) \(n = (\d+)\): counted at (\S+)×\.$/, (_, reliability, consistency, n, factor) =>
    `Reliability ${reliability} and consistency ${consistency} out of 100 over ${n} matches, so its points are counted at ${factor} times their value.`],
  [/^(Reliability|Consistency) absent \(.*\): not adjusted for it\.$/, (_, what) => `${what} is not known yet, so it is not taken into account.`],
  [/^Defense: no scouting\.$/, () => 'Defense: not counted. Open the team to see what our own scouts wrote.'],
  [/^Defense (\S+)\/5 from (\d+) observations \(descriptive; it does not change the ranking\)\.$/,
    (_, score, n) => `Defense: ${score} out of 5 from ${n} scouting reports. This does not change the order.`],
  [/^May decline \(projected captain of alliance (\d+)\)\.$/, (_, seed) => `May say no: it is likely to be captain of alliance ${seed}.`],
  [/^No qualification rank in the record\.$/, () => 'Its qualification rank is not known.'],
  [/^Ranked in the lower half, but its estimated contribution is (\d+) of (\d+) at this event;.*$/,
    (_, place, of) => `Ranked low, but number ${place} of ${of} here at adding points. Rank also depends on partners, schedule and ranking points.`],
]

/** One reason for (or against) a pick. */
export function plainReason(reason: string): string {
  for (const [pattern, say] of REASONS) {
    const found = pattern.exec(reason)
    if (found) return say(...found)
  }
  return reason
}

const MISSING: Record<string, string> = {
  roster_unavailable: 'The list of teams at this event is not loaded yet.',
  rankings_unavailable: 'The qualification rankings are not loaded yet.',
  rankings_not_final: 'The final qualification rankings are not loaded yet.',
  ruleset_unavailable: 'This season\'s alliance selection rules have not been approved in StratAI, so the rules typed in at the event are used.',
}

/** What the draft is missing: the served text is "code: detail". */
export function missingText(served: string): string {
  const code = served.split(':')[0]
  return Object.hasOwn(MISSING, code) ? MISSING[code] : served
}
