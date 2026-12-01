import { ask, message } from '@tauri-apps/plugin-dialog'

type Ev = { type?: string; [k: string]: unknown }

function waitForEvent<T extends Ev>(type: string, send: () => Promise<void>, timeoutMs: number): Promise<T | null> {
  return new Promise((resolve, reject) => {
    let done = false
    const finish = (v: T | null) => {
      if (done) return
      done = true
      clearTimeout(timer)
      unsub()
      resolve(v)
    }
    const unsub = window.vid2scribe.onJobEvent((e: unknown) => {
      if ((e as Ev)?.type === type) finish(e as T)
    })
    const timer = setTimeout(() => finish(null), timeoutMs)
    send().catch(err => {
      if (done) return
      done = true
      clearTimeout(timer)
      unsub()
      reject(err)
    })
  })
}

export async function promptYtdlpUpdate(
  { checkTimeoutMs = 20_000, installTimeoutMs = 180_000 } = {},
): Promise<void> {
  try {
    const avail = await waitForEvent<{ type: string; latest: string }>(
      'ytdlp_update_available', () => window.vid2scribe.checkYtdlpUpdate(), checkTimeoutMs)
    if (!avail) return

    const yes = await ask(
      `A newer version of yt-dlp (${avail.latest}) is available. Video sites change often, and updating keeps downloads working. Update now?`,
      { title: 'yt-dlp Update Available', kind: 'info' },
    )
    if (!yes) return

    const result = await waitForEvent<{ type: string; ok: boolean; version: string; error: string }>(
      'ytdlp_update_result', () => window.vid2scribe.installYtdlpUpdate(avail.latest), installTimeoutMs)
    if (result?.ok) {
      await message(`yt-dlp updated to ${result.version}.`, { title: 'yt-dlp Updated', kind: 'info' })
    } else if (result === null) {
      await message('yt-dlp update is still running in the background. Restart Vid2Scribe in a few minutes.',
        { title: 'yt-dlp Update', kind: 'info' })
    } else {
      await message(`yt-dlp update failed: ${result.error}`,
        { title: 'yt-dlp Update Failed', kind: 'error' })
    }
  } catch {
    // Silent: update prompts must never break app startup
  }
}
