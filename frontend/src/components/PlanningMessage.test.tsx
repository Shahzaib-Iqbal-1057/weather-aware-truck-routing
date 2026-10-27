import { act, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { PlanningMessage } from './PlanningMessage'

describe('PlanningMessage', () => {
  afterEach(() => {
    vi.useRealTimers()
  })

  it('explains the wait once planning runs long', () => {
    vi.useFakeTimers()
    render(<PlanningMessage />)
    expect(screen.getByRole('status')).toHaveTextContent('Finding truck routes')

    act(() => {
      vi.advanceTimersByTime(8_000)
    })

    expect(screen.getByRole('status')).toHaveTextContent('can take about a minute')
  })
})
