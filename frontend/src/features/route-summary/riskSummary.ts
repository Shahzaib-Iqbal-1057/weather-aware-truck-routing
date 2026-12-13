import type { RouteResult } from '../../api/types'

/**
 * The route's serious weather in a sentence, e.g. "Severe weather on 40 mi · High-risk weather on
 * 10 mi", or "No serious weather". No Travel has its own warning on the card, so it isn't repeated
 * here. Null when there's nothing to add to that warning.
 */
export function riskSummary(route: RouteResult): string | null {
  const { totals } = route
  if (totals.average_risk === null) return 'No forecast for this route'
  const parts = [
    totals.severe_mi >= 0.5 && `Severe weather on ${Math.round(totals.severe_mi)} mi`,
    totals.high_mi >= 0.5 && `High-risk weather on ${Math.round(totals.high_mi)} mi`,
  ].filter((part): part is string => Boolean(part))
  if (parts.length === 0 && totals.no_travel_mi < 0.5) parts.push('No serious weather')
  if (totals.unknown_mi >= 1) parts.push(`no forecast for ${Math.round(totals.unknown_mi)} mi`)
  return parts.length ? parts.join(' · ') : null
}
