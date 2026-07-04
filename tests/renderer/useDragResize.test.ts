import { renderHook, act } from '@testing-library/react'
import { describe, it, expect, beforeEach } from 'vitest'
import { useDragResize } from '../../src/renderer/lib/useDragResize'

beforeEach(() => {
  localStorage.clear()
})

describe('useDragResize', () => {
  it('returns initial width', () => {
    const { result } = renderHook(() =>
      useDragResize({ min: 100, max: 500, initial: 250 })
    )
    expect(result.current.width).toBe(250)
  })

  it('returns stored width from localStorage if storageKey provided', () => {
    localStorage.setItem('testKey', '350')
    const { result } = renderHook(() =>
      useDragResize({ min: 100, max: 500, initial: 250, storageKey: 'testKey' })
    )
    expect(result.current.width).toBe(350)
  })

  it('clamps stored localStorage value to min', () => {
    localStorage.setItem('testKey', '50')
    const { result } = renderHook(() =>
      useDragResize({ min: 100, max: 500, initial: 250, storageKey: 'testKey' })
    )
    expect(result.current.width).toBe(100)
  })

  it('clamps stored localStorage value to max', () => {
    localStorage.setItem('testKey', '999')
    const { result } = renderHook(() =>
      useDragResize({ min: 100, max: 500, initial: 250, storageKey: 'testKey' })
    )
    expect(result.current.width).toBe(500)
  })

  it('onMouseDown + mousemove updates width (direction=right)', () => {
    const { result } = renderHook(() =>
      useDragResize({ min: 100, max: 500, initial: 250, direction: 'right' })
    )

    // Simulate mousedown
    act(() => {
      result.current.onMouseDown({ clientX: 200, preventDefault: () => {} } as unknown as React.MouseEvent)
    })

    // Simulate mousemove
    act(() => {
      window.dispatchEvent(new MouseEvent('mousemove', { clientX: 260 }))
    })

    expect(result.current.width).toBe(310) // 250 + (260-200) = 310
  })

  it('clamps to max on mousemove', () => {
    const { result } = renderHook(() =>
      useDragResize({ min: 100, max: 300, initial: 250, direction: 'right' })
    )

    act(() => {
      result.current.onMouseDown({ clientX: 200, preventDefault: () => {} } as unknown as React.MouseEvent)
    })

    act(() => {
      window.dispatchEvent(new MouseEvent('mousemove', { clientX: 500 }))
    })

    expect(result.current.width).toBe(300)
  })

  it('clamps to min on mousemove', () => {
    const { result } = renderHook(() =>
      useDragResize({ min: 100, max: 500, initial: 250, direction: 'right' })
    )

    act(() => {
      result.current.onMouseDown({ clientX: 200, preventDefault: () => {} } as unknown as React.MouseEvent)
    })

    act(() => {
      window.dispatchEvent(new MouseEvent('mousemove', { clientX: 0 }))
    })

    expect(result.current.width).toBe(100) // 250 + (0-200) = 50, clamped to 100
  })

  it('direction=left inverts delta', () => {
    const { result } = renderHook(() =>
      useDragResize({ min: 100, max: 500, initial: 250, direction: 'left' })
    )

    act(() => {
      result.current.onMouseDown({ clientX: 200, preventDefault: () => {} } as unknown as React.MouseEvent)
    })

    // Moving right with direction=left should decrease width
    act(() => {
      window.dispatchEvent(new MouseEvent('mousemove', { clientX: 260 }))
    })

    expect(result.current.width).toBe(190) // 250 + -(260-200) = 190
  })

  it('saves to localStorage on mouseup', () => {
    const { result } = renderHook(() =>
      useDragResize({ min: 100, max: 500, initial: 250, storageKey: 'testKey', direction: 'right' })
    )

    act(() => {
      result.current.onMouseDown({ clientX: 200, preventDefault: () => {} } as unknown as React.MouseEvent)
    })

    act(() => {
      window.dispatchEvent(new MouseEvent('mousemove', { clientX: 270 }))
    })

    act(() => {
      window.dispatchEvent(new MouseEvent('mouseup'))
    })

    expect(localStorage.getItem('testKey')).toBe('320') // 250 + 70 = 320
  })

  it('does not update width when not dragging', () => {
    const { result } = renderHook(() =>
      useDragResize({ min: 100, max: 500, initial: 250, direction: 'right' })
    )

    // Move without mousedown
    act(() => {
      window.dispatchEvent(new MouseEvent('mousemove', { clientX: 400 }))
    })

    expect(result.current.width).toBe(250)
  })
})
