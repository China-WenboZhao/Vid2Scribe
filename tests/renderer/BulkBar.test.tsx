import '@testing-library/jest-dom'
import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect, vi } from 'vitest'
import { BulkBar } from '../../src/renderer/components/ListPanel/BulkBar'
import type { Job } from '../../src/renderer/types'

const makeJob = (overrides: Partial<Job> = {}): Job => ({
  id: 'job-1', url: 'https://youtube.com/watch?v=abc', title: 'Test Video',
  state: 'done', currentStage: null, completedStages: ['download', 'extract', 'generate'],
  keyframes: [],
  createdAt: Date.now(), updatedAt: Date.now(), errorMessage: null, notesPath: null, stagePct: 0,
  ...overrides,
})

describe('BulkBar', () => {
  it('renders selected count', () => {
    render(
      <BulkBar
        selected={[makeJob({ id: 'j1' }), makeJob({ id: 'j2' })]}
        totalVisible={5}
        onDelete={vi.fn()}
        onExport={vi.fn()}
        onSelectAll={vi.fn()}
        onClear={vi.fn()}
      />
    )
    expect(screen.getByText('2 selected')).toBeInTheDocument()
  })

  it('shows Export button when all selected jobs are done', () => {
    render(
      <BulkBar
        selected={[makeJob({ state: 'done' }), makeJob({ state: 'done' })]}
        totalVisible={5}
        onDelete={vi.fn()}
        onExport={vi.fn()}
        onSelectAll={vi.fn()}
        onClear={vi.fn()}
      />
    )
    expect(screen.getByText('⬇ Export')).toBeInTheDocument()
  })

  it('hides Export button when not all selected are done', () => {
    render(
      <BulkBar
        selected={[makeJob({ state: 'done' }), makeJob({ state: 'running', currentStage: 'extract' })]}
        totalVisible={5}
        onDelete={vi.fn()}
        onExport={vi.fn()}
        onSelectAll={vi.fn()}
        onClear={vi.fn()}
      />
    )
    expect(screen.queryByText('⬇ Export')).not.toBeInTheDocument()
  })

  it('calls onDelete when Delete clicked', () => {
    const onDelete = vi.fn()
    render(
      <BulkBar
        selected={[makeJob()]}
        totalVisible={5}
        onDelete={onDelete}
        onExport={vi.fn()}
        onSelectAll={vi.fn()}
        onClear={vi.fn()}
      />
    )
    fireEvent.click(screen.getByText('🗑 Delete'))
    expect(onDelete).toHaveBeenCalledTimes(1)
  })

  it('calls onExport when Export clicked', () => {
    const onExport = vi.fn()
    render(
      <BulkBar
        selected={[makeJob({ state: 'done' })]}
        totalVisible={5}
        onDelete={vi.fn()}
        onExport={onExport}
        onSelectAll={vi.fn()}
        onClear={vi.fn()}
      />
    )
    fireEvent.click(screen.getByText('⬇ Export'))
    expect(onExport).toHaveBeenCalledTimes(1)
  })

  it('calls onSelectAll when checkbox clicked and selected.length < totalVisible', () => {
    const onSelectAll = vi.fn()
    const { container } = render(
      <BulkBar
        selected={[makeJob()]}
        totalVisible={5}
        onDelete={vi.fn()}
        onExport={vi.fn()}
        onSelectAll={onSelectAll}
        onClear={vi.fn()}
      />
    )
    // The checkbox is a 14x14 div with cursor pointer
    const checkbox = container.querySelector('div[style*="width: 14px"]') as HTMLElement
    expect(checkbox).not.toBeNull()
    fireEvent.click(checkbox)
    expect(onSelectAll).toHaveBeenCalledTimes(1)
  })

  it('calls onClear when checkbox clicked and selected.length >= totalVisible', () => {
    const onClear = vi.fn()
    const { container } = render(
      <BulkBar
        selected={[makeJob({ id: 'j1' }), makeJob({ id: 'j2' }), makeJob({ id: 'j3' })]}
        totalVisible={3}
        onDelete={vi.fn()}
        onExport={vi.fn()}
        onSelectAll={vi.fn()}
        onClear={onClear}
      />
    )
    const checkbox = container.querySelector('div[style*="width: 14px"]') as HTMLElement
    expect(checkbox).not.toBeNull()
    fireEvent.click(checkbox)
    expect(onClear).toHaveBeenCalledTimes(1)
  })

  it('calls onClear when close button (✕) clicked', () => {
    const onClear = vi.fn()
    render(
      <BulkBar
        selected={[makeJob()]}
        totalVisible={5}
        onDelete={vi.fn()}
        onExport={vi.fn()}
        onSelectAll={vi.fn()}
        onClear={onClear}
      />
    )
    fireEvent.click(screen.getByText('✕'))
    expect(onClear).toHaveBeenCalledTimes(1)
  })
})
