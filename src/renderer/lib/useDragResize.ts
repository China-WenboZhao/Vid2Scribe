import { useState, useRef, useEffect, useCallback } from 'react'

interface UseDragResizeOptions {
    min: number
    max: number
    initial: number
    storageKey?: string
    direction?: 'right' | 'left' // 'right' = dragging increases, 'left' = dragging decreases
}

export function useDragResize({ min, max, initial, storageKey, direction = 'right' }: UseDragResizeOptions) {
    const [width, setWidth] = useState(() => {
        if (storageKey) {
            const stored = localStorage.getItem(storageKey)
            if (stored) return Math.max(min, Math.min(max, parseInt(stored, 10)))
        }
        return initial
    })
    const dragging = useRef(false)
    const startX = useRef(0)
    const startWidth = useRef(width)
    const latestWidth = useRef(width)
    latestWidth.current = width

    const onMouseDown = useCallback((e: React.MouseEvent) => {
        e.preventDefault()
        dragging.current = true
        startX.current = e.clientX
        startWidth.current = latestWidth.current
        document.body.style.cursor = 'col-resize'
        document.body.style.userSelect = 'none'
    }, [])

    useEffect(() => {
        const onMove = (e: MouseEvent) => {
            if (!dragging.current) return
            const delta = e.clientX - startX.current
            const next = Math.max(min, Math.min(max,
                startWidth.current + (direction === 'right' ? delta : -delta)
            ))
            setWidth(next)
        }
        const onUp = () => {
            if (!dragging.current) return
            dragging.current = false
            document.body.style.cursor = ''
            document.body.style.userSelect = ''
            if (storageKey) {
                localStorage.setItem(storageKey, String(latestWidth.current))
            }
        }
        window.addEventListener('mousemove', onMove)
        window.addEventListener('mouseup', onUp)
        return () => {
            window.removeEventListener('mousemove', onMove)
            window.removeEventListener('mouseup', onUp)
        }
    }, [min, max, direction, storageKey])

    return { width, onMouseDown }
}
