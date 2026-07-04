import { renderHook, act } from '@testing-library/react'
import { describe, it, expect, beforeEach } from 'vitest'
import { useDragResize } from '../../src/renderer/lib/useDragResize'

beforeEach(() => {
  localStorage.clear()
})

describe('useDragResize', () => {
  it('returns initial width', () => {
    const { result } = renderHook(() =>
      useDragResize({ min: 100, max: 500, initial: 200, storageKey: 'test-width', direction: 'right' })
    )
    expect(result.current.width).toBe(200)
  })

  it('reads stored width from localStorage', () => {
    localStorage.setItem('test-stored', '350')
    const { result } = renderHook(() =>
      useDragResize({ min: 100, max: 500, initial: 200, storageKey: 'test-stored', direction: 'right' })
    )
    expect(result.current.width).toBe(350)
  })

  it('clamps stored width to min/max', () => {
    localStorage.setItem('test-clamp', '9999')
    const { result } = renderHook(() =>
      useDragResize({ min: 100, max: 500, initial: 200, storageKey: 'test-clamp', direction: 'right' })
    )
    expect(result.current.width).toBe(500)
  })

  it('drag changes width and mouseup saves to localStorage', () => {
    const { result } = renderHook(() =>
      useDragResize({ min: 100, max: 500, initial: 200, storageKey: 'test-drag', direction: 'right' })
    )

    // Simulate mouseDown
    act(() => {
      result.current.onMouseDown({ clientX: 100, preventDefault() {} } as unknown as React.MouseEvent)
    })

    // Simulate mousemove
    act(() => {
      window.dispatchEvent(new MouseEvent('mousemove', { clientX: 150 }))
    })

    expect(result.current.width).toBe(250)

    // Simulate mouseup
    act(() => {
      window.dispatchEvent(new MouseEvent('mouseup'))
    })

    expect(localStorage.getItem('test-drag')).toBe('250')
  })

  it('mouseup without prior drag is no-op', () => {
    renderHook(() =>
      useDragResize({ min: 100, max: 500, initial: 200, storageKey: 'test-noop', direction: 'right' })
    )

    // Fire mouseup without mousedown
    act(() => {
      window.dispatchEvent(new MouseEvent('mouseup'))
    })

    expect(localStorage.getItem('test-noop')).toBeNull()
  })

  it('works with direction left (inverts delta)', () => {
    const { result } = renderHook(() =>
      useDragResize({ min: 100, max: 500, initial: 300, storageKey: 'test-left', direction: 'left' })
    )

    act(() => {
      result.current.onMouseDown({ clientX: 200, preventDefault() {} } as unknown as React.MouseEvent)
    })

    // Moving mouse right should DECREASE width in 'left' direction
    act(() => {
      window.dispatchEvent(new MouseEvent('mousemove', { clientX: 250 }))
    })

    expect(result.current.width).toBe(250)
  })

  it('works without storageKey', () => {
    const { result } = renderHook(() =>
      useDragResize({ min: 100, max: 500, initial: 200 })
    )

    act(() => {
      result.current.onMouseDown({ clientX: 100, preventDefault() {} } as unknown as React.MouseEvent)
    })

    act(() => {
      window.dispatchEvent(new MouseEvent('mousemove', { clientX: 150 }))
    })

    expect(result.current.width).toBe(250)

    // mouseup should not throw even without storageKey
    act(() => {
      window.dispatchEvent(new MouseEvent('mouseup'))
    })
  })
})
