// The six skills in words, shared by the skills graph and the match brief.

import type { SkillName, TeamSkill } from '../auth/api'

export const SKILLS: { skill: SkillName; label: string }[] = [{ skill: 'scoring', label: 'Scoring' }, { skill: 'auto', label: 'Auto' },
  { skill: 'endgame', label: 'Endgame' }, { skill: 'defense', label: 'Defense' }, { skill: 'feeding', label: 'Feeding' },
  { skill: 'consistency', label: 'Consistency' }]

export const MISSING: Record<NonNullable<TeamSkill['missing']>, string> = { no_value: 'no number yet',
  too_few_reports: 'needs 2 scouting ratings', too_few_teams: 'too few teams to compare', not_scouted: 'not scouted yet',
  scouting_not_visible_to_you: 'needs scouting you cannot open' }

export type Skills = Record<SkillName, TeamSkill>

/** The robot that scores most (by the served standing), or null while any of the three has no number: naming the best of
 * a half-known alliance would be a guess. Ties go to the lower team number, as in workspaces/role_ideas.py. */
export function bestScorer(teams: number[], skills: Map<number, Skills>): { team: number; standing: number } | null {
  const known = teams.map((team) => ({ team, standing: skills.get(team)?.scoring.standing ?? null }))
  if (known.length === 0 || known.some((k) => k.standing === null)) return null
  return (known as { team: number; standing: number }[]).sort((a, b) => b.standing - a.standing || a.team - b.team)[0]
}
