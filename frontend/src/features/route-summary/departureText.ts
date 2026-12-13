import type { DepartureOutcome } from '../../api/types'

/** "40 mi Severe, 10 mi High", or "no High or worse weather". */
export function describeOutcome(outcome: DepartureOutcome): string {
  const parts = [
    outcome.no_travel_mi > 0 && `${outcome.no_travel_mi} mi No Travel`,
    outcome.severe_mi > 0 && `${outcome.severe_mi} mi Severe`,
    outcome.high_mi > 0 && `${outcome.high_mi} mi High`,
  ].filter(Boolean)
  return parts.length ? parts.join(', ') : 'no High or worse weather'
}

/** "3 h later" or "2 h earlier". */
export function relativeHours(offsetH: number): string {
  return offsetH > 0 ? `${offsetH} h later` : `${-offsetH} h earlier`
}
