import { readFileSync, writeFileSync, copyFileSync, existsSync, mkdirSync, renameSync } from 'fs'
import { dirname } from 'path'

export function readNotes(notesPath: string): string {
  if (!existsSync(notesPath)) return ''
  return readFileSync(notesPath, 'utf-8')
}

export function saveNotes(notesPath: string, content: string): void {
  const tmp = notesPath + '.tmp'
  writeFileSync(tmp, content, 'utf-8')
  renameSync(tmp, notesPath)
}

export function exportMarkdown(notesPath: string, destPath: string): void {
  mkdirSync(dirname(destPath), { recursive: true })
  copyFileSync(notesPath, destPath)
}
