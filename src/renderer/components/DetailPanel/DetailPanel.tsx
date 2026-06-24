import { useJobsStore } from '../../store/jobs'
import { EmptyState } from './EmptyState'
import { SpinnerView } from './SpinnerView'
import { SlidesReviewView } from './SlidesReviewView'
import { NotesEditorView } from './NotesEditorView'
import { ErrorView } from './ErrorView'

export function DetailPanel() {
  const { jobs, selectedJobId } = useJobsStore()
  const job = jobs.find(j => j.id === selectedJobId)

  if (!job) return (
    <div style={{ flex: 1, display: 'flex', flexDirection: 'column', background: 'var(--color-surface)', overflow: 'hidden' }}>
      <EmptyState />
    </div>
  )

  return (
    <div style={{ flex: 1, display: 'flex', flexDirection: 'column', background: 'var(--color-surface)', overflow: 'hidden' }}>
      {['running', 'waiting', 'paused'].includes(job.state) && (
        <SpinnerView job={job} />
      )}
      {job.state === 'error' && (
        <ErrorView job={job} />
      )}
      {job.state === 'needs_review' && (
        <SlidesReviewView job={job} />
      )}
      {job.state === 'done' && (
        <NotesEditorView job={job} />
      )}
    </div>
  )
}
