import { describe, it, expect } from 'vitest'
import { parseVid2ScribeUrl } from '../../src/main/protocol'

describe('parseVid2ScribeUrl', () => {
  it('parses a valid vid2scribe://file/ URL', () => {
    const result = parseVid2ScribeUrl('vid2scribe://file//tmp/jobs/abc/slide_001.png')
    expect(result).toBe('/tmp/jobs/abc/slide_001.png')
  })

  it('parses a URL with spaces encoded', () => {
    const result = parseVid2ScribeUrl('vid2scribe://file//tmp/my%20folder/video.mp4')
    expect(result).toBe('/tmp/my folder/video.mp4')
  })

  it('returns null for non-file URLs', () => {
    expect(parseVid2ScribeUrl('vid2scribe://other/stuff')).toBeNull()
  })

  it('returns null for invalid URLs', () => {
    expect(parseVid2ScribeUrl('not-a-url')).toBeNull()
  })
})
