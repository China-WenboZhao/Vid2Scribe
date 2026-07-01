import type { Stage, JobState } from '../../types'

const STAGES: Stage[] = ['download', 'extract', 'review', 'transcribe', 'generate']
const LABELS: Record<Stage, string> = {
  download: 'DL', extract: 'EXT', review: 'REV', transcribe: 'TRS', generate: 'GEN',
}

interface Props {
  completedStages: Stage[]
  currentStage: Stage | null
  jobState?: JobState
}

export function PipelineBar({ completedStages, currentStage, jobState }: Props) {
  const isWaiting = jobState === 'waiting'
  const isPaused = jobState === 'paused'
  const isNeedsReview = jobState === 'needs_review'
  const isError = jobState === 'error'

  return (
    <div data-testid="pipeline-bar" style={{ display: 'flex', marginTop: 5 }}>
      {STAGES.map((stage, i) => {
        const isDone = completedStages.includes(stage)
        const isCurrent = currentStage === stage
        const isWaitingStage = isCurrent && isWaiting
        const isPausedStage = isCurrent && isPaused
        const isNeedsReviewStage = isCurrent && isNeedsReview
        const isErrorStage = isCurrent && isError

        const barColor = isErrorStage
          ? 'var(--color-danger)'
          : isWaitingStage
          ? 'var(--color-purple)'
          : isPausedStage
          ? 'rgba(0, 113, 227, 0.4)'
          : isNeedsReviewStage
          ? 'var(--color-warning)'
          : isCurrent
          ? 'var(--color-accent)'
          : isDone
          ? 'var(--color-success)'
          : 'var(--color-surface-3)'

        const labelColor = isErrorStage
          ? 'var(--color-danger)'
          : isWaitingStage
          ? 'var(--color-purple)'
          : isPausedStage
          ? 'var(--color-text-disabled)'
          : isNeedsReviewStage
          ? 'var(--color-warning)'
          : isCurrent
          ? 'var(--color-accent)'
          : 'var(--color-text-disabled)'

        const spinnerSuffix = isCurrent && !isWaiting && !isPaused && !isNeedsReview && !isError ? '⟳' : ''

        return (
          <div key={stage} style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 2 }}>
            <div style={{
              width: '100%', height: 3,
              background: barColor,
              borderRadius: i === 0 ? '2px 0 0 2px' : i === STAGES.length - 1 ? '0 2px 2px 0' : 0,
            }} />
            <div style={{
              fontSize: 7,
              color: labelColor,
              fontWeight: isCurrent ? 700 : 400,
            }}>
              {LABELS[stage]}{spinnerSuffix}
            </div>
          </div>
        )
      })}
    </div>
  )
}
