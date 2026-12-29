import { describe, expect, it } from 'vitest'

import { emptyAction, emptySpecForm, fromSpecJson, toSpecJson, type SpecForm } from './specForm'

const fullForm: SpecForm = {
  game_name: 'Synthetic Game', manual_title: 'Synthetic Manual', manual_version: 'v1',
  auto_seconds: '15', teleop_seconds: '135', endgame_seconds: '20',
  scoring_actions: [{ action_id: 'a1', name: 'Score', period: 'teleop', points: '2', unit: 'piece', field_element_id: 'goal',
    action_type: 'score_piece', manual_section: '6.4' }],
  ranking_point_rules: [{ rule_id: 'rp1', description: 'Bonus', ranking_points: '1', manual_section: '7.1' }],
  field_elements: [{ element_id: 'goal', name: 'Goal', count: '2', element_type: 'goal', manual_section: '5.2' }],
}

describe('structured spec form', () => {
  it('omits blank fields instead of defaulting them', () => {
    const spec = toSpecJson({ ...emptySpecForm(), game_name: 'Only a name', scoring_actions: [emptyAction()] })
    expect(spec.game_name).toBe('Only a name')
    expect(spec.match_length).toEqual({})
    expect(spec.scoring_actions).toEqual([{ field_element_id: null }])
  })

  it('never sends the fields the server owns', () => {
    const spec = toSpecJson(fullForm) as unknown as Record<string, unknown>
    expect(spec).not.toHaveProperty('season')
    expect(spec.source).toEqual({ manual_title: 'Synthetic Manual', manual_version: 'v1' })
  })

  it('round-trips a stored version back into the editor', () => {
    expect(fromSpecJson(toSpecJson(fullForm) as unknown as Record<string, unknown>)).toEqual(fullForm)
    expect(toSpecJson(fullForm).scoring_actions[0].points).toBe(2)
  })
})
