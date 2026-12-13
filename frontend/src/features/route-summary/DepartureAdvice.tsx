import type { DepartureOption, DepartureSuggestion } from '../../api/types'
import { formatClock } from '../../lib/format'
import { riskStyle } from '../../lib/risk'
import './DepartureAdvice.css'
import { describeOutcome, relativeHours } from './departureText'

interface DepartureAdviceProps {
  options: DepartureOption[]
  suggestion: DepartureSuggestion | null
  /** Times are shown on the departure city's clock. */
  timeZone: string
  /** Re-plans the trip leaving at this time (UTC ISO). */
  onUseDeparture: (departureUtc: string) => void
}

const SERIOUS = new Set(['high', 'severe', 'no_travel'])

/**
 * Best time to leave: a safer departure when the planned one runs into High or worse weather,
 * and a strip showing the weather on the safest route for each departure hour around the plan.
 */
export function DepartureAdvice({
  options,
  suggestion,
  timeZone,
  onUseDeparture,
}: DepartureAdviceProps) {
  if (options.length === 0) return null
  const planned = options.find((option) => option.offset_h === 0)
  const first = options[0]
  const last = options[options.length - 1]

  return (
    <section className="departure-advice" aria-labelledby="departure-heading">
      <h2 id="departure-heading">When to leave</h2>
      {suggestion ? (
        <div className="departure-advice__suggestion">
          <p className="departure-advice__headline">
            Safer departure: leave {formatClock(suggestion.departure_utc, timeZone)} (
            {relativeHours(suggestion.offset_h)})
          </p>
          <p className="departure-advice__detail">
            Route {suggestion.suggested.route_id} then has {describeOutcome(suggestion.suggested)},
            instead of {describeOutcome(suggestion.planned)} on Route {suggestion.planned.route_id}.
            You arrive {relativeHours(suggestion.offset_h)} too. This is estimated on today's
            routes; using it re-plans the trip to check.
          </p>
          <button
            type="button"
            className="departure-advice__use"
            onClick={() => onUseDeparture(suggestion.departure_utc)}
          >
            Use this departure
          </button>
        </div>
      ) : (
        <p className="departure-advice__note">
          {planned && SERIOUS.has(planned.level)
            ? 'No departure within a day of your plan avoids this weather better.'
            : 'Your planned departure avoids High or worse weather.'}
        </p>
      )}

      <ol className="departure-strip" aria-label="Weather on the route taken, by departure hour">
        {options.map((option) => {
          const style = riskStyle(option.level)
          const when = formatClock(option.departure_utc, timeZone)
          const label =
            option.level === 'unknown'
              ? `Leave ${when}: no forecast`
              : `Leave ${when}: ${style.label} on Route ${option.route_id}`
          const marks = [
            option.offset_h === 0 && 'departure-strip__hour--planned',
            option.offset_h === suggestion?.offset_h && 'departure-strip__hour--suggested',
          ].filter(Boolean)
          return (
            <li
              key={option.offset_h}
              className={['departure-strip__hour', ...marks].join(' ')}
              style={{ background: style.color }}
              title={label}
            >
              <span className="visually-hidden">
                {label}
                {option.offset_h === 0 && ' (planned)'}
                {option.offset_h === suggestion?.offset_h && ' (suggested)'}
              </span>
            </li>
          )
        })}
      </ol>
      <div className="departure-strip__labels" aria-hidden="true">
        <span>{formatClock(first.departure_utc, timeZone)}</span>
        <span>▲ planned{suggestion && ' · ◆ suggested'}</span>
        <span>{formatClock(last.departure_utc, timeZone)}</span>
      </div>
    </section>
  )
}
