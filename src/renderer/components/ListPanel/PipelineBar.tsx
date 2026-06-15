import React from 'react'
import type { Stage } from '../../types'

const STAGES: Stage[] = ['download', 'preprocess', 'extract', 'review', 'generate']
const LABELS: Record<Stage, string> = {
  download: 'DL', preprocess: 'PRE', extract: 'EXT', review: 'REV', generate: 'GEN',
}

interface Props {
  completedStages: Stage[]
  currentStage: Stage | null
  stagePct?: number
}

export function PipelineBar({ completedStages, currentStage, stagePct = 0 }: Props) {
  return (
    <div data-testid="pipeline-bar" style={{ display: 'flex', marginTop: 5 }}>
      {STAGES.map((stage, i) => {
        const isDone = completedStages.includes(stage)
        const isCurrent = currentStage === stage

        return (
          <div key={stage} style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 2 }}>
            <div style={{
              width: '100%', height: 3,
              background: isDone ? 'var(--color-success)' : 'var(--color-surface-3)',
              borderRadius: i === 0 ? '2px 0 0 2px' : i === STAGES.length - 1 ? '0 2px 2px 0' : 0,
              position: 'relative', overflow: 'hidden',
            }}>
              {isCurrent && (
                <div style={{
                  position: 'absolute', left: 0, top: 0, bottom: 0,
                  width: stagePct > 0 ? `${stagePct}%` : '100%',
                  background: 'var(--color-accent)',
                  transition: 'width 0.3s ease',
                  opacity: stagePct > 0 ? 1 : 0.6,
                }} />
              )}
            </div>
            <div style={{
              fontSize: 7,
              color: isCurrent ? 'var(--color-accent)' : 'var(--color-text-disabled)',
              fontWeight: isCurrent ? 700 : 400,
            }}>
              {LABELS[stage]}{isCurrent ? '⟳' : ''}
            </div>
          </div>
        )
      })}
    </div>
  )
}
