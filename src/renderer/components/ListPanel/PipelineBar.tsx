import React from 'react'
import type { Stage } from '../../types'

const STAGES: Stage[] = ['download', 'preprocess', 'extract', 'review', 'generate']
const LABELS: Record<Stage, string> = {
  download: 'DL', preprocess: 'PRE', extract: 'EXT', review: 'REV', generate: 'GEN',
}

const SHIMMER_STYLE = `
@keyframes v2s-shimmer {
  0%   { transform: translateX(-100%); }
  100% { transform: translateX(200%); }
}
`

interface Props {
  completedStages: Stage[]
  currentStage: Stage | null
  stagePct?: number
}

export function PipelineBar({ completedStages, currentStage, stagePct = 0 }: Props) {
  return (
    <div data-testid="pipeline-bar" style={{ display: 'flex', marginTop: 5 }}>
      <style>{SHIMMER_STYLE}</style>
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
              {isCurrent && stagePct > 0 && (
                <div style={{
                  position: 'absolute', left: 0, top: 0, bottom: 0,
                  width: `${stagePct}%`,
                  background: 'var(--color-accent)',
                  transition: 'width 0.3s ease',
                }} />
              )}
              {isCurrent && stagePct === 0 && (
                <div style={{
                  position: 'absolute', inset: 0,
                  background: 'var(--color-surface-3)',
                  overflow: 'hidden',
                }}>
                  <div style={{
                    position: 'absolute', top: 0, bottom: 0,
                    width: '50%',
                    background: 'linear-gradient(90deg, transparent, var(--color-accent), transparent)',
                    animation: 'v2s-shimmer 1.4s ease-in-out infinite',
                  }} />
                </div>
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
