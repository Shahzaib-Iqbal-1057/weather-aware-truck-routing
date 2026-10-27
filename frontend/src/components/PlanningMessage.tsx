import { useEffect, useState } from 'react'
import { MapMessage } from './MapMessage'

// Most trips are planned within a few seconds. Long ones need more weather lookups than the free
// weather service allows per minute, so the server waits for the next minute's allowance.
const SLOW_AFTER_MS = 8_000

/** Shown while a trip is being planned; explains the wait if it runs long. */
export function PlanningMessage() {
  const [slow, setSlow] = useState(false)

  useEffect(() => {
    const timer = setTimeout(() => setSlow(true), SLOW_AFTER_MS)
    return () => clearTimeout(timer)
  }, [])

  return (
    <MapMessage busy title={slow ? 'Still checking the weather…' : undefined}>
      {slow
        ? 'Long trips need more weather lookups than the free weather service allows per minute, so this can take about a minute.'
        : 'Finding truck routes and checking the weather…'}
    </MapMessage>
  )
}
