import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { ApiRequestError } from '../api/client'
import { measure, scoreRatingWin, unvalidatedWin, validatedWin } from '../test/dashboardFixtures'
import { axeViolations } from '../test/dashboard'
import { BarChart } from './charts'
import { epaSourceText, formatNumber, reasonText, strategyUnavailable } from './labels'
import { PredictionNote } from './PredictionNote'
import { Absent, CalibratedProbabilityView, MeasureValue, OddsView, RefusalNotice, ValidationBadge } from './display'

describe('probability display (P8-Q4)', () => {
  it('shows the served chance, naming the favored alliance, and keeps the served status on the element', () => {
    const { container, rerender } = render(<CalibratedProbabilityView value={validatedWin(0.6)} />)
    expect(screen.getByText('Red 60%')).toBeInTheDocument()
    expect(container.querySelector('.calibrated')).toHaveAttribute('data-status', 'approximately_calibrated_qualification')
    rerender(<CalibratedProbabilityView value={validatedWin(0.16)} />)
    expect(screen.getByText('Blue 84%')).toBeInTheDocument()
  })

  it('shows an unvalidated chance the same way, leaving how it was tested to the page note, but keeps its status', () => {
    const { container } = render(<CalibratedProbabilityView value={unvalidatedWin(0.7, 'playoff_scope')} />)
    expect(screen.getByText('Red 70%')).toBeInTheDocument()
    expect(container.querySelector('.calibrated')).toHaveAttribute('data-status', 'not_validated')
    expect(screen.queryByText(/Not proven yet|estimate/i)).toBeNull()
  })

  it('still says beside the number what is only true of that match: a team has barely played', () => {
    render(<CalibratedProbabilityView value={scoreRatingWin(0.7, true)} />)
    expect(screen.getByText(/Less certain: a team here has played fewer than 3 matches this season/)).toBeInTheDocument()
    expect(screen.queryByText(/not tested on the 2027 game/)).toBeNull()
  })

  it("gives our own chance when asked, never the favorite's", () => {
    render(<CalibratedProbabilityView value={scoreRatingWin(0.7)} ours="blue" />)
    expect(screen.getByText('30%')).toBeInTheDocument()
    expect(screen.getByText('our chance to win')).toBeInTheDocument()
    expect(screen.getByText('Red 70%')).toBeInTheDocument()
  })

  it('shows no number and a neutral bar shape for a match without a chance', () => {
    const none = { ...scoreRatingWin(0.7), unvalidated_value: null, unvalidated_reason: 'insufficient_data' }
    const { container } = render(<CalibratedProbabilityView value={none} />)
    expect(container).not.toHaveTextContent('%')
    expect(container.querySelector('.field-red')).toBeNull()
  })

  it('says once per page how the predictions were tested, with the 2026 figures only for the model they are about', () => {
    const { rerender } = render(<PredictionNote model="score_rating" evidence={['Server evidence.', 'Server evidence.']} />)
    expect(screen.getByText(/picked the winner in 81% of 2026 qualification matches, but are not tested on the 2027 game/)).toBeInTheDocument()
    expect(screen.getAllByText('Server evidence.')).toHaveLength(1)
    rerender(<PredictionNote model="win_prob_xgb_calibrated" />)
    expect(screen.queryByText(/81%/)).toBeNull()
  })

  it('shows strategy odds as the served display string, and none as "No odds" with the reason', () => {
    const { container, rerender } = render(<OddsView odds={{ display: '<5%', validation: { status: 'not_validated', reasons: ['p6_m10_gate_failed'] } }} />)
    expect(screen.getByText('<5%')).toBeInTheDocument()
    expect(container.querySelector('.odds')).toHaveAttribute('data-status', 'not_validated')
    rerender(<OddsView odds={{ display: null, validation: { status: 'not_validated', reasons: ['playoff_model_unavailable'] } }} />)
    expect(screen.getByText('No odds')).toBeInTheDocument()
    expect(screen.getByText(/does not cover playoff matches/)).toBeInTheDocument()
  })

  it('keeps validated_playoff_success and validated_playoff distinct (P7-D7)', () => {
    render(<>
      <ValidationBadge validation={{ status: 'validated_playoff_success' }} />
      <ValidationBadge validation={{ status: 'validated_playoff' }} />
    </>)
    const success = screen.getByText('Proven for playoffs') // distinct plain names, served label kept
    const match = screen.getByText('Proven for one playoff match')
    expect(success).toHaveAttribute('data-status', 'validated_playoff_success')
    expect(match).toHaveAttribute('data-status', 'validated_playoff')
    expect(success.getAttribute('title')).toMatch(/how far an alliance gets in the playoffs passed/)
    expect(match.getAttribute('title')).toMatch(/single playoff matches passed/)
  })

  it('shows an unknown label as plain words rather than mapping it to a known one', () => {
    render(<ValidationBadge validation={{ status: 'some_new_label' }} />)
    expect(screen.getByText('some new label')).toHaveAttribute('title', expect.stringMatching(/no explanation/))
  })
})

describe('absence', () => {
  it('renders a missing measurement as a dash with its reason, never 0', () => {
    const { container } = render(<MeasureValue measure={measure(null, 0, 'no_completed_matches_before_as_of')} />)
    expect(container.textContent).toContain('—')
    expect(container.textContent).toContain('no matches played yet')
    expect(container.querySelector('[data-reason]')?.getAttribute('data-reason')).toBe('no_completed_matches_before_as_of')
    expect(container.textContent).not.toMatch(/\b0\b/)
  })

  it('shows n and the SD with a present value', () => {
    render(<MeasureValue measure={{ value: 12.345, n: 7, uncertainty: { kind: 'sd', value: 2.5 }, absent_reason: null }} />)
    expect(screen.getByText('12.3')).toBeInTheDocument()
    expect(screen.getByText(/± 2.5 \(7 matches\)/)).toBeInTheDocument()
  })

  it('announces an absence to screen readers', () => {
    render(<Absent reason="why" />)
    expect(screen.getByText('not available')).toBeInTheDocument()
  })
})

describe('refusals (P8-Q5)', () => {
  it('explains a known refusal and keeps the code, status, message and request id visible', () => {
    render(<RefusalNotice what="Strategy" error={new ApiRequestError('model_not_loaded', 'No P6-M10 model', 404, 'req-9')} />)
    const notice = screen.getByRole('status')
    expect(within(notice).getByText(/Strategy: Prediction not available/)).toBeInTheDocument()
    expect(within(notice).getByText(/not installed on this server yet/)).toBeInTheDocument()
    expect(notice.textContent).toContain('model_not_loaded')
    expect(notice.textContent).toContain('No P6-M10 model')
    expect(notice.textContent).toContain('req-9')
  })

  it('treats a transport failure as an alert', () => {
    render(<RefusalNotice error={new ApiRequestError('network_error', 'unreachable', 0, null)} />)
    expect(screen.getByRole('alert')).toHaveTextContent('Cannot reach StratAI')
  })

  it('falls back to the server message for an unknown code', () => {
    render(<RefusalNotice error={new ApiRequestError('brand_new_code', 'The server explains it', 409, null)} />)
    expect(screen.getByRole('alert')).toHaveTextContent('The server explains it')
  })
})

describe('charts', () => {
  it('plots only served values, lists missing ones as missing, and has a text alternative', async () => {
    const { container } = render(<BarChart title="Alliance score" unit="points" points={[
      { label: 'Q1', value: 60 }, { label: 'Q2', value: null, note: 'not played' }, { label: 'Q3', value: 45 }]} />)
    expect(container.querySelectorAll('rect.chart-bar')).toHaveLength(2) // nothing drawn for the missing point
    expect(screen.getByRole('img')).toHaveAccessibleName(/2 values in points, from 45 to 60; 1 missing/)
    expect(screen.getByText(/none \(not played\)/)).toBeInTheDocument()
    expect(await axeViolations(container)).toEqual([])
  })

  it('says there is nothing to plot rather than drawing an empty chart', () => {
    const { container } = render(<BarChart title="T" unit="points" points={[{ label: 'a', value: null }]} />)
    expect(container.querySelector('svg')).toBeNull()
    expect(screen.getAllByText(/No values to plot/).length).toBeGreaterThan(0)
  })

describe('label explanations', () => {
  it('reveal the plain explanation inline on activation, not only as a tooltip', async () => {
    render(<ValidationBadge validation={{ status: 'validated_playoff_success' }} />)
    const badge = screen.getByRole('button', { name: 'Proven for playoffs' })
    expect(badge).toHaveAttribute('aria-expanded', 'false')
    expect(badge).toHaveAccessibleDescription(/.+/)
    await userEvent.click(badge)
    expect(badge).toHaveAttribute('aria-expanded', 'true')
    expect(document.querySelector('.label-explain')?.textContent).toBe(badge.getAttribute('title'))
  })
})

describe('absence reasons in plain words', () => {
  it('maps known reasons, keeps unknown ones verbatim (even object-prototype names), and keeps the raw reason', () => {
    expect(reasonText('withheld_no_prior_event')).toBe('no EPA yet: no finished earlier event to take it from')
    expect(reasonText('fewer_than_3_completed_matches_before_as_of')).toBe('fewer than 3 matches played yet')
    expect(reasonText('insufficient_data: fewer than 2 scouting observations')).toBe('needs at least 2 scouting reports')
    expect(reasonText('constructor')).toBe('constructor')
    expect(reasonText('m7_gate_failed')).toMatch(/only checked for qualification matches/)
    expect(reasonText('some_new_reason')).toBe('some new reason') // unknown: underscores as spaces
  })

  it('shows the plain explanation only, keeping the raw served code on the element (supersedes D1.7, 2026-10-28)', () => {
    const { container } = render(<Absent reason="no_prior_concluded_event_epa" />)
    const plain = screen.getByText('no EPA yet: no finished earlier event to take it from')
    expect(plain).toBeVisible()
    expect(container.textContent).not.toContain('no_prior_concluded_event_epa')
    expect(container.querySelector('[data-reason="no_prior_concluded_event_epa"]')).not.toBeNull()
    expect(container.querySelector('[title]')).toBeNull() // nothing depends on a tooltip
    expect(container.textContent).toContain('not available') // the absence itself is announced
  })

  it('shows a reason with no plain-word mapping as plain words, once', () => {
    const { container } = render(<Absent reason="some_new_reason" />)
    expect(screen.getByText('some new reason')).toBeVisible()
    expect(container.querySelector('code.reason-code')).toBeNull()
  })
})
})

describe('formatNumber', () => {
  it('never shows a rounded-away negative as -0', () => {
    expect(formatNumber(-0.004, 2)).toBe('0')
    expect(formatNumber(-0.02, 2)).toBe('-0.02')
  })
})

describe('strategyUnavailable', () => {
  it('names each team once instead of listing every missing input', () => {
    expect(strategyUnavailable(['missing_input:11:epa_auto', 'missing_input:11:epa_scale', 'missing_input:316:epa_auto',
      'missing_input:11:score_scale'])).toEqual([
      'No EPA to use yet for teams 11, 316.',
      'Too few matches have been played this season to compare scores.'])
    expect(strategyUnavailable(['playoff_model_unavailable'])).toHaveLength(1)
  })
})

it("never calls last season's EPA up to date at an event of a new game", () => {
  const epa = { epa_value_source: 'statbotics', source_event_key: '2026dal', epa_source_state: 'current' }
  expect(epaSourceText(epa, '2026mrcmp')).toBe('Statbotics, from event 2026dal, up to date')
  expect(epaSourceText(epa, '2027njfla')).toBe('Statbotics, from event 2026dal, the 2026 game, so not points in this one')
})
