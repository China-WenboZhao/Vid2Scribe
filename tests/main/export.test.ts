import { describe, it, expect, beforeEach, afterEach } from 'vitest'
import { mkdtempSync, rmSync, writeFileSync, readFileSync, existsSync } from 'fs'
import { join } from 'path'
import { tmpdir } from 'os'
import { exportMarkdown, readNotes, saveNotes } from '../../src/main/export'

let tmpDir: string

beforeEach(() => {
  tmpDir = mkdtempSync(join(tmpdir(), 'vid2scribe-export-test-'))
})

afterEach(() => {
  rmSync(tmpDir, { recursive: true })
})

describe('readNotes', () => {
  it('returns file content as string', () => {
    const notesPath = join(tmpDir, 'notes.md')
    writeFileSync(notesPath, '# My Notes\n\nHello world')
    expect(readNotes(notesPath)).toBe('# My Notes\n\nHello world')
  })

  it('returns empty string when file does not exist', () => {
    expect(readNotes(join(tmpDir, 'missing.md'))).toBe('')
  })
})

describe('saveNotes', () => {
  it('writes content to file atomically', () => {
    const notesPath = join(tmpDir, 'notes.md')
    saveNotes(notesPath, '# Updated\n\nNew content')
    expect(readFileSync(notesPath, 'utf-8')).toBe('# Updated\n\nNew content')
  })

  it('overwrites existing content', () => {
    const notesPath = join(tmpDir, 'notes.md')
    writeFileSync(notesPath, 'old content')
    saveNotes(notesPath, 'new content')
    expect(readFileSync(notesPath, 'utf-8')).toBe('new content')
  })
})

describe('exportMarkdown', () => {
  it('copies the notes file to the destination path', () => {
    const notesPath = join(tmpDir, 'notes.md')
    writeFileSync(notesPath, '# Notes')
    const destPath = join(tmpDir, 'exported.md')
    exportMarkdown(notesPath, destPath)
    expect(readFileSync(destPath, 'utf-8')).toBe('# Notes')
  })

  it('creates destination directory if it does not exist', () => {
    const notesPath = join(tmpDir, 'notes.md')
    writeFileSync(notesPath, '# Notes')
    const destPath = join(tmpDir, 'subdir', 'exported.md')
    exportMarkdown(notesPath, destPath)
    expect(existsSync(destPath)).toBe(true)
  })
})
