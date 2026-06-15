import { protocol, app } from 'electron'
import { statSync, readFileSync } from 'fs'
import { lookup } from 'mime-types'
import { extname, resolve } from 'path'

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

    // Security: only serve files inside the app's userData directory
    const userDataDir = resolve(app.getPath('userData'))
    const resolvedPath = resolve(filePath)
    if (!resolvedPath.startsWith(userDataDir + '/')) {
      return new Response('Forbidden', { status: 403 })
    }

    try {
      const stat = statSync(resolvedPath)
      const mimeType = lookup(extname(resolvedPath)) || 'application/octet-stream'
      const rangeHeader = request.headers.get('range')

      if (rangeHeader) {
        // Range request — slice the buffer for video seeking
        const [, rangeStr] = rangeHeader.split('=')
        const [startStr, endStr] = rangeStr.split('-')
        const start = parseInt(startStr, 10)
        const end = endStr ? parseInt(endStr, 10) : stat.size - 1

        if (isNaN(start) || isNaN(end) || start > end) {
          return new Response('Bad Range', { status: 416 })
        }

        const buf = readFileSync(resolvedPath)
        const chunk = buf.slice(start, end + 1)
        return new Response(chunk, {
          status: 206,
          headers: {
            'Content-Type': mimeType,
            'Content-Range': `bytes ${start}-${end}/${stat.size}`,
            'Accept-Ranges': 'bytes',
            'Content-Length': String(chunk.length),
          },
        })
      }

      // Full file read
      const buf = readFileSync(resolvedPath)
      return new Response(buf, {
        status: 200,
        headers: {
          'Content-Type': mimeType,
          'Content-Length': String(stat.size),
          'Accept-Ranges': 'bytes',
        },
      })
    } catch {
      return new Response('Not found', { status: 404 })
    }
  })
}
