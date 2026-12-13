import { describe, expect, it } from 'vitest'
import type { RouteTotals } from '../../api/types'
import { makeRoute } from '../../test/fixtures'
import { riskSummary } from './riskSummary'

function summary(totals: Partial<RouteTotals>) {
  return riskSummary(
    makeRoute({
      totals: {
        severe_mi: 0,
        high_mi: 0,
        no_travel_mi: 0,
        unknown_mi: 0,
        average_risk: 0,
        ...totals,
      },
    }),
  )
}

describe('riskSummary', () => {
  it('describes serious weather in plain words', () => {
    expect(summary({ severe_mi: 39.6, high_mi: 10.2 })).toBe(
      'Severe weather on 40 mi · High-risk weather on 10 mi',
    )
  })

  it('says when there is no serious weather', () => {
    expect(summary({ average_risk: 0.8 })).toBe('No serious weather')
  })

  it("doesn't call a No Travel route clear (the card warns about it separately)", () => {
    expect(summary({ no_travel_mi: 10, average_risk: 0.2 })).toBeNull()
  })

  it('mentions miles without a forecast', () => {
    expect(summary({ unknown_mi: 12.4 })).toBe('No serious weather · no forecast for 12 mi')
  })

  it('says when the route has no forecast at all', () => {
    expect(summary({ unknown_mi: 400, average_risk: null })).toBe('No forecast for this route')
  })
})
