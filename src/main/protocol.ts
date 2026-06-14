import { protocol, net } from 'electron'
import { statSync } from 'fs'
import { lookup } from 'mime-types'
import { extname } from 'path'

export function parseVid2ScribeUrl(url: string): string | null {
  try {
    const parsed = new URL(url)
    if (parsed.protocol !== 'vid2scribe:') return null
    if (parsed.hostname !== 'file') return null
    // vid2scribe://file//absolute/path — the hostname consumes one slash,
    // leaving pathname as "//absolute/path". Strip one leading slash so we
    // get the correct absolute path.
    const pathname = parsed.pathname.startsWith('//')
      ? parsed.pathname.slice(1)
      : parsed.pathname
    return decodeURIComponent(pathname)
  } catch {
    return null
  }
}

export function registerFileProtocol(): void {
  protocol.handle('vid2scribe', (request) => {
    const filePath = parseVid2ScribeUrl(request.url)
    if (!filePath) {
      return new Response('Not found', { status: 404 })
    }
    try {
      const stat = statSync(filePath)
      const mimeType = lookup(extname(filePath)) || 'application/octet-stream'

      // Support Range requests so the <video> element can seek
      const rangeHeader = request.headers.get('range')
      if (rangeHeader) {
        const [, rangeStr] = rangeHeader.split('=')
        const [startStr, endStr] = rangeStr.split('-')
        const start = parseInt(startStr, 10)
        const end = endStr ? parseInt(endStr, 10) : stat.size - 1
        const chunkSize = end - start + 1

        return net.fetch(`file://${filePath}`, {
          headers: { Range: `bytes=${start}-${end}` },
        }).then(r => new Response(r.body, {
          status: 206,
          headers: {
            'Content-Range': `bytes ${start}-${end}/${stat.size}`,
            'Accept-Ranges': 'bytes',
            'Content-Length': String(chunkSize),
            'Content-Type': mimeType,
          },
        }))
      }

      return net.fetch(`file://${filePath}`)
    } catch {
      return new Response('Not found', { status: 404 })
    }
  })
}
