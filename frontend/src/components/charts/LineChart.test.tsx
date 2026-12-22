import { describe, expect, it } from 'vitest'
import { render } from '@testing-library/react'
import { LineChart } from './LineChart'

describe('LineChart', () => {
  it('returns null when there are no finite values', () => {
    const { container } = render(<LineChart data={[]} labels={[]} color="#000" />)
    expect(container).toBeEmptyDOMElement()
  })

  it('renders an svg with the yLabel as accessible label', () => {
    const { getByLabelText } = render(
      <LineChart data={[1, 2, 3]} labels={['a', 'b', 'c']} color="#000" yLabel="FTP" />
    )
    expect(getByLabelText('FTP').tagName.toLowerCase()).toBe('svg')
  })

  it('falls back to a default aria-label when no yLabel is given', () => {
    const { getByLabelText } = render(
      <LineChart data={[1, 2]} labels={['a', 'b']} color="#000" />
    )
    expect(getByLabelText('Line chart')).toBeInTheDocument()
  })

  it('draws one point circle per data value for a single series', () => {
    const { container } = render(
      <LineChart data={[1, 2, 3, 4]} labels={['a', 'b', 'c', 'd']} color="#111" />
    )
    expect(container.querySelectorAll('circle')).toHaveLength(4)
    expect(container.querySelectorAll('polyline')).toHaveLength(1)
  })

  it('renders second and third series when provided', () => {
    const { container } = render(
      <LineChart
        data={[1, 2, 3]}
        data2={[2, 3, 4]}
        color2="#0f0"
        data3={[3, 4, 5]}
        color3="#00f"
        labels={['a', 'b', 'c']}
        color="#111"
      />
    )
    expect(container.querySelectorAll('polyline')).toHaveLength(3)
    // 3 points per series
    expect(container.querySelectorAll('circle')).toHaveLength(9)
  })

  it('draws a zero reference line when zeroLine is set and the range crosses zero', () => {
    const { container } = render(
      <LineChart data={[-5, 0, 8]} labels={['a', 'b', 'c']} color="#111" zeroLine />
    )
    const dashed = Array.from(container.querySelectorAll('line')).filter(
      (l) => l.getAttribute('stroke-dasharray') === '4 2'
    )
    expect(dashed).toHaveLength(1)
  })

  it('omits the zero line when all values are positive', () => {
    const { container } = render(
      <LineChart data={[3, 5, 8]} labels={['a', 'b', 'c']} color="#111" zeroLine />
    )
    const dashed = Array.from(container.querySelectorAll('line')).filter(
      (l) => l.getAttribute('stroke-dasharray') === '4 2'
    )
    expect(dashed).toHaveLength(0)
  })

  it('renders de-duplicated first/middle/last x-axis labels', () => {
    const { getByText } = render(
      <LineChart data={[1, 2, 3, 4, 5]} labels={['Jan', 'Feb', 'Mar', 'Apr', 'May']} color="#111" />
    )
    expect(getByText('Jan')).toBeInTheDocument()
    expect(getByText('Mar')).toBeInTheDocument() // middle of 5
    expect(getByText('May')).toBeInTheDocument()
    // The outer two point inwards, so the edge does not cut them off.
    expect(getByText('Jan')).toHaveAttribute('text-anchor', 'start')
    expect(getByText('May')).toHaveAttribute('text-anchor', 'end')
  })

  describe('by time (ai-trainer-ops#400)', () => {
    const DAY = 24 * 60 * 60 * 1000
    const chart = (days: number[], end: number) =>
      render(
        <LineChart
          data={days.map((_, i) => i + 1)}
          color="#111"
          timeAxis={{
            times: days.map((day) => day * DAY),
            end: end * DAY,
            breakAfter: 28 * DAY,
            formatTick: (time) => `day ${time / DAY}`,
          }}
        />
      )
    const xs = (container: HTMLElement) =>
      Array.from(container.querySelectorAll('circle')).map((c) => Number(c.getAttribute('cx')))

    it('places the points by date, up to the end of the axis', () => {
      const { container, getByText } = chart([0, 10, 90], 100)
      // 364 units wide from x = 28: a tenth of the span after a tenth of the time.
      const [first, second, third] = xs(container)
      expect(first).toBeCloseTo(28)
      expect(second).toBeCloseTo(64.4)
      expect(third).toBeCloseTo(355.6)
      expect(getByText('day 0')).toHaveAttribute('text-anchor', 'start')
      expect(getByText('day 50')).toHaveAttribute('text-anchor', 'middle')
      expect(getByText('day 100')).toHaveAttribute('text-anchor', 'end')
    })

    it('interrupts the line over a longer break, not over one at the limit', () => {
      const { container } = chart([0, 28, 57, 60], 60)
      const lines = Array.from(container.querySelectorAll('polyline')).map(
        (line) => line.getAttribute('points')!.split(' ').length
      )
      expect(lines).toEqual([2, 2])
      expect(container.querySelectorAll('circle')).toHaveLength(4)
    })

    it('draws rides that are all from today', () => {
      const { container } = chart([5, 5], 5)
      expect(xs(container)).toEqual([28, 28])
    })

    it('keeps a point after the end on the chart', () => {
      const { container } = chart([0, 10], 9)
      expect(xs(container)[1]).toBeCloseTo(392)
    })
  })
})
