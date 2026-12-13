import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { RiskLegend } from './RiskLegend'

describe('RiskLegend', () => {
  it('names every risk level and says what it means for driving', () => {
    render(<RiskLegend />)
    const legend = screen.getByRole('region', { name: 'Risk levels' })
    const items = within(legend)
      .getAllByRole('listitem')
      .map((item) => item.textContent)
    expect(items).toEqual([
      'Low · normal driving',
      'Moderate · drive with care',
      'High · hazardous: slow down',
      'Severe · dangerous for trucks',
      "No Travel · don't drive",
      'Unknown · no forecast',
    ])
  })
})
