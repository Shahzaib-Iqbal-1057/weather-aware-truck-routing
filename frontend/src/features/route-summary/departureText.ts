import type { DepartureOutcome } from '../../api/types'

/**
 * A departure's serious weather in plain words: "40 miles of Severe weather and 10 miles of
 * High-risk weather", or "no serious weather".
 */
export function describeOutcome(outcome: DepartureOutcome): string {
  const parts = [
    outcome.no_travel_mi >= 0.5 && `${miles(outcome.no_travel_mi)} too dangerous to drive in`,
    outcome.severe_mi >= 0.5 && `${miles(outcome.severe_mi)} of Severe weather`,
    outcome.high_mi >= 0.5 && `${miles(outcome.high_mi)} of High-risk weather`,
  ].filter((part): part is string => Boolean(part))
  if (parts.length === 0) return 'no serious weather'
  return parts.length === 1
    ? parts[0]
    : `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}`
}

/** Whole miles, rounded the same way as the route cards. */
function miles(value: number): string {
  const count = Math.round(value)
  return count === 1 ? '1 mile' : `${count} miles`
}

/** "3 h later" or "2 h earlier". */
export function relativeHours(offsetH: number): string {
  return offsetH > 0 ? `${offsetH} h later` : `${-offsetH} h earlier`
}
