import { useState, useEffect } from 'react'
import { listen } from '@tauri-apps/api/event'

interface Props {
  onComplete: () => void
}

interface DownloadProgress {
  model: string
  status: string
  pct: number
}

export function SetupPage({ onComplete }: Props) {
  const [status, setStatus] = useState<'checking' | 'downloading' | 'done' | 'error'>('checking')
  const [currentModel, setCurrentModel] = useState('')
  const [error, setError] = useState('')
  const [onnxDone, setOnnxDone] = useState(false)
  const [whisperDone, setWhisperDone] = useState(false)

  useEffect(() => {
    const unlisten = listen<DownloadProgress>('model-download-progress', (e) => {
      const { model, status: s } = e.payload
      setCurrentModel(model === 'onnx' ? 'Slide Classifier' : 'Speech-to-Text (Whisper)')
      if (s === 'done') {
        if (model === 'onnx') setOnnxDone(true)
        if (model === 'whisper') setWhisperDone(true)
      }
    })

    checkAndDownload()

    return () => { unlisten.then(f => f()) }
  }, [])

  useEffect(() => {
    if (onnxDone && whisperDone) {
      setStatus('done')
    }
  }, [onnxDone, whisperDone])

  const checkAndDownload = async () => {
    try {
      const result = await window.vid2scribe.checkModelsReady()
      if (result.ready) {
        setStatus('done')
        return
      }
      if (result.onnx) setOnnxDone(true)
      if (result.whisper) setWhisperDone(true)

      setStatus('downloading')
      await window.vid2scribe.downloadModels()
      setStatus('done')
    } catch (err) {
      setError(String(err))
      setStatus('error')
    }
  }

  if (status === 'checking') {
    return (
      <div style={containerStyle}>
        <div style={cardStyle}>
          <h1 style={titleStyle}>Vid2Scribe</h1>
          <p style={subtitleStyle}>Checking setup...</p>
        </div>
      </div>
    )
  }

  if (status === 'error') {
    return (
      <div style={containerStyle}>
        <div style={cardStyle}>
          <h1 style={titleStyle}>Setup Failed</h1>
          <p style={{ ...subtitleStyle, color: '#dc2626' }}>{error}</p>
          <button onClick={checkAndDownload} style={buttonStyle}>
            Retry
          </button>
        </div>
      </div>
    )
  }

  return (
    <div style={containerStyle}>
      <div style={cardStyle}>
        <h1 style={titleStyle}>Vid2Scribe</h1>

        {status === 'downloading' ? (
          <>
            <p style={subtitleStyle}>Downloading models for first-time setup...</p>
            <div style={{ width: '100%', marginTop: 20 }}>
              <ModelRow label="Slide Classifier" done={onnxDone} active={currentModel === 'Slide Classifier'} />
              <ModelRow label="Speech-to-Text (Whisper)" done={whisperDone} active={currentModel === 'Speech-to-Text (Whisper)'} />
            </div>
            <p style={{ fontSize: 12, color: '#888', marginTop: 16 }}>This only happens once. Models are stored locally.</p>
          </>
        ) : (
          <>
            <p style={subtitleStyle}>Setup complete!</p>
            <button onClick={onComplete} style={buttonStyle}>
              Continue
            </button>
          </>
        )}
      </div>
    </div>
  )
}

function ModelRow({ label, done, active }: { label: string; done: boolean; active: boolean }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '8px 0' }}>
      <span style={{ fontSize: 16 }}>
        {done ? '✓' : active ? '⏳' : '○'}
      </span>
      <span style={{ fontSize: 14, color: done ? '#16a34a' : active ? '#1a1a1a' : '#888' }}>
        {label}
      </span>
      {active && !done && <span style={{ fontSize: 12, color: '#888' }}>downloading...</span>}
    </div>
  )
}

const containerStyle: React.CSSProperties = {
  display: 'flex', alignItems: 'center', justifyContent: 'center',
  height: '100vh', background: '#f9fafb',
}

const cardStyle: React.CSSProperties = {
  background: 'white', borderRadius: 16, padding: '40px 48px',
  boxShadow: '0 4px 24px rgba(0,0,0,0.08)', textAlign: 'center',
  maxWidth: 420, width: '100%',
}

const titleStyle: React.CSSProperties = {
  fontSize: 24, fontWeight: 700, margin: 0, color: '#1a1a1a',
}

const subtitleStyle: React.CSSProperties = {
  fontSize: 14, color: '#666', marginTop: 8,
}

const buttonStyle: React.CSSProperties = {
  marginTop: 20, padding: '10px 28px', fontSize: 14, fontWeight: 600,
  background: '#2563eb', color: 'white', border: 'none',
  borderRadius: 8, cursor: 'pointer',
}
