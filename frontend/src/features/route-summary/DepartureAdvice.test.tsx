import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { DepartureOption, DepartureSuggestion, RiskLevelKey } from '../../api/types'
import { DepartureAdvice } from './DepartureAdvice'
import { describeOutcome } from './departureText'

const PLANNED_UTC = Date.parse('2026-12-10T20:00:00Z') // 2:00 PM CST

function options(levels: RiskLevelKey[], plannedIndex: number): DepartureOption[] {
  return levels.map((level, i) => ({
    offset_h: i - plannedIndex,
    departure_utc: new Date(PLANNED_UTC + (i - plannedIndex) * 3_600_000).toISOString(),
    route_id: 'A',
    level,
  }))
}

const SUGGESTION: DepartureSuggestion = {
  offset_h: 3,
  departure_utc: '2026-12-10T23:00:00Z',
  suggested: { route_id: 'B', no_travel_mi: 0, severe_mi: 0, high_mi: 0 },
  planned: { route_id: 'A', no_travel_mi: 0, severe_mi: 40, high_mi: 10 },
}

function renderAdvice(
  suggestion: DepartureSuggestion | null,
  levels: RiskLevelKey[],
  onUse = vi.fn(),
) {
  render(
    <DepartureAdvice
      options={options(levels, 1)}
      suggestion={suggestion}
      timeZone="America/Chicago"
      onUseDeparture={onUse}
    />,
  )
  return onUse
}

describe('DepartureAdvice', () => {
  it('suggests a safer departure, says what changes, and re-plans with it', () => {
    const onUse = renderAdvice(SUGGESTION, ['low', 'severe', 'high', 'moderate', 'low'])

    expect(
      screen.getByText(/Safer departure: leave Thu 5:00 PM CST \(3 h later\)/),
    ).toBeInTheDocument()
    expect(
      screen.getByText(
        /Route B then has no serious weather, instead of 40 miles of Severe weather and 10 miles of High-risk weather on Route A/,
      ),
    ).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Use this departure' }))
    expect(onUse).toHaveBeenCalledWith('2026-12-10T23:00:00Z')
  })

  it('shows one block per departure hour, marking the planned and suggested ones', () => {
    renderAdvice(SUGGESTION, ['low', 'severe', 'high', 'moderate', 'low'])

    const hours = within(screen.getByRole('list', { name: /by departure hour/ })).getAllByRole(
      'listitem',
    )
    expect(hours).toHaveLength(5)
    expect(hours[1]).toHaveTextContent('Leave Thu 2:00 PM CST: Severe on Route A (planned)')
    expect(hours[4]).toHaveTextContent('(suggested)')
  })

  it('says so when the planned departure is already clear', () => {
    renderAdvice(null, ['low', 'moderate', 'low'])
    expect(
      screen.getByText('No serious weather on your route at the planned time.'),
    ).toBeInTheDocument()
  })

  it('says so when no departure nearby is safer', () => {
    renderAdvice(null, ['severe', 'severe', 'severe'])
    expect(
      screen.getByText('No departure within a day of your plan has less serious weather.'),
    ).toBeInTheDocument()
  })

  it('shows nothing without departure options (no weather)', () => {
    const { container } = render(
      <DepartureAdvice options={[]} suggestion={null} timeZone="UTC" onUseDeparture={vi.fn()} />,
    )
    expect(container).toBeEmptyDOMElement()
  })
})

describe('describeOutcome', () => {
  it('rounds like the route cards, so both show the same miles', () => {
    // The route card shows Math.round(7.5) = 8 for 7.46 sent as 7.5.
    expect(describeOutcome({ route_id: 'A', no_travel_mi: 0, severe_mi: 0, high_mi: 7.5 })).toBe(
      '8 miles of High-risk weather',
    )
  })

  it('lists the serious weather in plain words, worst first', () => {
    expect(describeOutcome({ route_id: 'A', no_travel_mi: 5, severe_mi: 0, high_mi: 12 })).toBe(
      '5 miles too dangerous to drive in and 12 miles of High-risk weather',
    )
    expect(describeOutcome({ route_id: 'A', no_travel_mi: 1, severe_mi: 2, high_mi: 3 })).toBe(
      '1 mile too dangerous to drive in, 2 miles of Severe weather and 3 miles of High-risk weather',
    )
  })
})
