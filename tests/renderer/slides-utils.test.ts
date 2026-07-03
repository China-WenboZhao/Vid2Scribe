import { describe, it, expect } from 'vitest'
import {
  parseTimestampFromFilename,
  formatTimestamp,
  parseUserTimestamp,
  insertSlideInOrder,
} from '../../src/renderer/utils/slides'

describe('parseTimestampFromFilename', () => {
  it('parses standard lazy_ocr filename', () => {
    expect(parseTimestampFromFilename('slide_003_14.50s.png')).toBe(14.5)
  })

  it('parses filename with whole seconds', () => {
    expect(parseTimestampFromFilename('slide_001_0.00s.png')).toBe(0)
  })

  it('returns null for non-matching filenames', () => {
    expect(parseTimestampFromFilename('slide_added_145000.png')).toBeNull()
    expect(parseTimestampFromFilename('random.png')).toBeNull()
  })
})

describe('formatTimestamp', () => {
  it('formats seconds as m:ss', () => {
    expect(formatTimestamp(14.5)).toBe('0:14')
    expect(formatTimestamp(90)).toBe('1:30')
    expect(formatTimestamp(3661)).toBe('61:01')
  })

  it('handles zero', () => {
    expect(formatTimestamp(0)).toBe('0:00')
  })
})

describe('parseUserTimestamp', () => {
  it('parses mm:ss format', () => {
    expect(parseUserTimestamp('1:30')).toBe(90)
    expect(parseUserTimestamp('0:45')).toBe(45)
  })

  it('parses h:mm:ss format', () => {
    expect(parseUserTimestamp('1:01:30')).toBe(3690)
  })

  it('parses plain seconds', () => {
    expect(parseUserTimestamp('90')).toBe(90)
  })

  it('returns null for invalid input', () => {
    expect(parseUserTimestamp('')).toBeNull()
    expect(parseUserTimestamp('abc')).toBeNull()
    expect(parseUserTimestamp('-1')).toBeNull()
  })

  it('returns null for too many parts', () => {
    expect(parseUserTimestamp('1:2:3:4')).toBeNull()
  })

  it('handles whitespace trimming', () => {
    expect(parseUserTimestamp('  1:30  ')).toBe(90)
  })
})

describe('insertSlideInOrder', () => {
  it('inserts a new slide in timestamp order', () => {
    const slides = [
      { path: '/a.png', timestamp: 1.0, removed: false },
      { path: '/b.png', timestamp: 5.0, removed: false },
      { path: '/c.png', timestamp: 10.0, removed: false },
    ]
    const result = insertSlideInOrder(slides, { path: '/new.png', timestamp: 3.0, removed: false })
    expect(result.map(s => s.timestamp)).toEqual([1.0, 3.0, 5.0, 10.0])
  })

  it('inserts at beginning if timestamp is smallest', () => {
    const slides = [
      { path: '/b.png', timestamp: 5.0, removed: false },
    ]
    const result = insertSlideInOrder(slides, { path: '/a.png', timestamp: 0.5, removed: false })
    expect(result[0].path).toBe('/a.png')
  })

  it('inserts at end if timestamp is largest', () => {
    const slides = [
      { path: '/a.png', timestamp: 1.0, removed: false },
    ]
    const result = insertSlideInOrder(slides, { path: '/z.png', timestamp: 99.0, removed: false })
    expect(result[result.length - 1].path).toBe('/z.png')
  })
})
