import React, { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Activity, AudioLines, ChevronDown, ChevronLeft, ChevronRight, CircleHelp, Clock3, Download, FileAudio, FolderOpen, Guitar, Headphones, Layers3, Mic, Music2, Pause, Play, Plus, Radio, RotateCcw, SlidersHorizontal, Sparkles, Square, Upload, Volume2, WandSparkles, Waves, X } from 'lucide-react'
import './style.css'

const knownTracks = [
  ['lead', 'Lead Vocal', '#ff317d', Mic, 1],
  ['highs', 'Highs', '#f3a94d', AudioLines, .12],
  ['lows', 'Lows', '#a48bfa', AudioLines, .15],
  ['doubles', 'Doubles', '#5da4fa', Layers3, .24],
  ['harmonies', 'Harmonies', '#4bd5ae', Music2, .11],
  ['adlibs', 'Ad-libs', '#f581bd', Radio, .19],
  ['instrumental', 'Instrumental', '#e8cd65', Guitar, .62],
] as const
const trackRoles = ['Verse 1', 'Verse 2', 'Verse 3', 'Hook', 'Ad-libs'] as const
type TrackRole = typeof trackRoles[number]
type TrackLane = {id: string; label: TrackRole}
const instrumental = knownTracks[6]
const styles = [
  ['Clean', 'Crisp & balanced', Activity],
  ['Warm', 'Rich & smooth', AudioLines],
  ['Atmospheric', 'Wide & spacious', Waves],
  ['Punchy', 'Bold & upfront', SlidersHorizontal],
] as const
type Style = typeof styles[number][0]
type Media = {url: string; peaks: number[]; duration: number; offset?: number; name?: string}
type Channel = {track: string; gain: number; mute: boolean; solo: boolean}
type Version = {id: string; style: Style; master: Media; mp3: string; channels: Channel[]; instruction: string}
type Project = {id: string; title: string; style: Style; lanes?: TrackLane[]; sources: Record<string, Media>; tracks: Record<string, Media>; active: Version | null; versions: Version[]}
const clock = (s: number) => `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(Math.floor(s % 60)).padStart(2, '0')}`
function arrangementTracks(project: Project | null) {
  const manual = (project?.lanes || []).map(({id, label}) =>
    [id, label, label === 'Hook' ? '#4bd5ae' : label === 'Ad-libs' ? '#f581bd' : '#ff317d', Mic, 1] as const)
  const existing = knownTracks.slice(0, 6).filter(([id]) => project?.sources[id] || project?.tracks[id])
  return [instrumental, ...existing, ...manual]
}
const starterChannels = (project: Project | null = null): Channel[] =>
  arrangementTracks(project).map(([track,,,,gain]) => ({track, gain, mute:false, solo:false}))
async function api<T>(path: string, method = 'GET', body?: object | FormData): Promise<T> {
  const response = await fetch('/api' + path, {
    method, body: body instanceof FormData ? body : body ? JSON.stringify(body) : undefined,
    headers: body && !(body instanceof FormData) ? {'Content-Type':'application/json'} : undefined,
  })
  if (!response.ok) {
    const problem = await response.json().catch(() => null)
    throw new Error(typeof problem?.detail === 'string' ? problem.detail : 'The request could not be completed.')
  }
  return response.status === 204 ? undefined as T : response.json()
}

function Wave({peaks, color}: {peaks: number[]; color: string}) {
  return <svg viewBox={`0 0 ${peaks.length * 3} 50`} preserveAspectRatio="none" aria-hidden="true">
    {peaks.map((peak, i) => <rect key={i} fill={color} x={i * 3} y={25 - Math.max(1, peak*24)} width="1.8" height={Math.max(2, peak*48)} rx=".7"/>)}
  </svg>
}

function App() {
  const [projects, setProjects] = useState<Project[]>([])
  const [project, setProject] = useState<Project | null>(null)
  const [style, setStyle] = useState<Style>('Clean')
  const [channels, setChannels] = useState(() => starterChannels())
  const [selected, setSelected] = useState('instrumental')
  const [mode, setMode] = useState<'Original'|'Produced'|'Track'>('Original')
  const [available, setAvailable] = useState(false)
  const [ready, setReady] = useState(false)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [prompt, setPrompt] = useState('')
  const [dirty, setDirty] = useState(false)
  const [drawer, setDrawer] = useState<'projects'|'help'|'tracks'|null>(null)
  const [recording, setRecording] = useState(false)
  const [elapsed, setElapsed] = useState(0)
  const [position, setPosition] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [exportOpen, setExportOpen] = useState(false)
  const [zoom, setZoom] = useState(1)
  const [rename, setRename] = useState(false)
  const [name, setName] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const audio = useRef<HTMLAudioElement>(null)
  const beatMonitor = useRef<HTMLAudioElement>(null)
  const recordingStart = useRef(0)
  const uploadTarget = useRef('')
  const scrubPointer = useRef<number | null>(null)
  const vocalFile = useRef<HTMLInputElement>(null)
  const beatFile = useRef<HTMLInputElement>(null)
  const referenceFile = useRef<HTMLInputElement>(null)
  const recorder = useRef<MediaRecorder | null>(null)
  const initial = useRef(false)
  const activeAction = useRef(false)
  const recordingStream = useRef<MediaStream | null>(null)
  const active = project?.active
  const tracks = arrangementTracks(project)
  const media = {...project?.sources, ...project?.tracks}
  const captureTrack = selected === 'lead' || project?.lanes?.some(lane => lane.id === selected) ? selected : null
  const captureLabel = tracks.find(track => track[0] === captureTrack)?.[1]
  const hasVocals = tracks.some(([id]) => id !== 'instrumental' && !!project?.sources[id])
  const beat = project?.sources.instrumental
  const current = mode === 'Produced' ? active?.master : mode === 'Track' ? media[selected]
    : project?.sources[selected] || beat
  const total = Math.max(0, ...tracks.map(([id]) => (media[id]?.offset || 0) + (media[id]?.duration || 0)), active?.master.duration || 0)
  const timelineDuration = Math.max(15, Math.ceil(Math.max(total, recording ? position : 0) / 5) * 5)

  function sync(next: Project) {
    setProject(next)
    setProjects(all => all.some(p => p.id === next.id) ? all.map(p => p.id === next.id ? next : p) : [next, ...all])
    setStyle(next.style)
    setDirty(false)
    setChannels(starterChannels(next).map(channel => next.active?.channels.find(c => c.track === channel.track) || channel))
    setSelected(previous => arrangementTracks(next).some(track => track[0] === previous) ? previous : 'instrumental')
    if (project?.id !== next.id) setPosition(0)
  }

  useEffect(() => {
    if (initial.current) return
    initial.current = true
    api<{accompaniment: boolean}>('/health').then(data => setAvailable(data.accompaniment)).catch(() => undefined)
    api<{projects: Project[]; style: Style}>('/projects').then(data => {
      setProjects(data.projects)
      if (data.projects.length) {
        sync(data.projects[0])
        if (data.projects[0].active) setMode('Produced')
      } else setStyle(data.style)
    }).catch(e => setError(e.message)).finally(() => setReady(true))
  }, [])
  useEffect(() => {
    if (!recording) return
    const start = Date.now()
    const timer = window.setInterval(() => {
      const seconds = (Date.now()-start)/1000
      setElapsed(seconds)
      if (!beatMonitor.current || beatMonitor.current.paused) setPosition(recordingStart.current + seconds)
      if (seconds >= 600 && recorder.current?.state === 'recording') recorder.current.stop()
    }, 200)
    return () => clearInterval(timer)
  }, [recording])
  useEffect(() => {
    setPlaying(false)
  }, [current?.url])
  useEffect(() => () => recordingStream.current?.getTracks().forEach(track => track.stop()), [])

  async function task(label: string, run: () => Promise<void>) {
    if (activeAction.current || !ready) return
    activeAction.current = true
    setBusy(label)
    setError('')
    try { await run() } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong.')
    } finally {
      activeAction.current = false
      setBusy('')
    }
  }

  async function getProject() {
    if (project) return project
    const next = await api<Project>('/projects', 'POST', {title:'Untitled Session'})
    sync(next)
    return next
  }

  const addTrack = (label: TrackRole) => task('Adding track…', async () => {
    const p = await getProject()
    const next = await api<Project>(`/projects/${p.id}/tracks`, 'POST', {label})
    sync(next)
    setSelected(next.lanes!.at(-1)!.id)
    setMode('Original')
    setDrawer(null)
  })

  function chooseVocalFile(track: string) {
    uploadTarget.current = track
    vocalFile.current?.click()
  }

  async function upload(kind: string, blob: Blob, filename: string, offset = 0) {
    await task(kind === 'reference' ? 'Importing reference…' : kind === 'instrumental' ? 'Importing instrumental…' : 'Importing vocal…', async () => {
      const p = await getProject()
      const form = new FormData()
      form.append('file', blob, filename)
      form.append('offset', String(offset))
      sync(await api<Project>(`/projects/${p.id}/source/${kind}`, 'POST', form))
      if (kind !== 'reference') {
        setMode(kind === 'instrumental' ? 'Track' : 'Original')
        setSelected(kind)
      }
    })
  }

  async function record() {
    if (recorder.current?.state === 'recording') {
      recorder.current.stop()
      return
    }
    if (activeAction.current || !captureTrack) return
    await task('Opening microphone…', async () => {
      if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
        throw new Error('Microphone recording requires HTTPS and a browser with MediaRecorder support.')
      }
      const monitor = beatMonitor.current
      const startAt = Math.min(600, position)
      if (beat && startAt >= beat.duration) throw new Error('Move the playhead earlier to record over the beat.')
      const session = (navigator as Navigator & {audioSession?: {type: string}}).audioSession
      const previousSession = session?.type
      let stream: MediaStream | undefined
      const release = () => {
        monitor?.pause()
        stream?.getTracks().forEach(track => track.stop())
        recordingStream.current = null
        if (session && previousSession) {
          try { session.type = previousSession } catch { /* Browser controls the routing. */ }
        }
        setRecording(false)
        recorder.current = null
      }
      try {
        audio.current?.pause()
        if (session) {
          try { session.type = 'play-and-record' } catch { /* Other browsers manage their audio session. */ }
        }
        // Claim the playback gesture before microphone permission can suspend the request.
        const monitorReady = beat && monitor ? monitor.play().then(() => true, () => false) : null
        if (beat && monitor) monitor.currentTime = startAt
        stream = await navigator.mediaDevices.getUserMedia({audio: {echoCancellation:false, noiseSuppression:false, autoGainControl:false}})
        recordingStream.current = stream
        const mime = ['audio/mp4','audio/webm;codecs=opus','audio/webm'].find(type => MediaRecorder.isTypeSupported(type))
        const device = new MediaRecorder(stream, mime ? {mimeType:mime} : undefined)
        if (beat && monitor) {
          if (!(await monitorReady) || monitor.paused) {
            await monitor.play().catch(() => { throw new Error('The beat couldn’t play. Tap Play to check it, then try recording again.') })
          }
          monitor.currentTime = startAt
        }
        const pieces: Blob[] = []
        device.ondataavailable = event => { if (event.data.size) pieces.push(event.data) }
        device.onerror = () => { release(); setError('The browser interrupted microphone recording.') }
        device.onstop = () => {
          release()
          if (pieces.length) {
            const type = device.mimeType || pieces[0].type
            void upload(captureTrack, new Blob(pieces, {type}), type.includes('mp4') ? 'Microphone Take.m4a' : 'Microphone Take.webm', startAt)
          }
        }
        recorder.current = device
        recordingStart.current = startAt
        device.start(1000)
        setPosition(startAt)
        setElapsed(0)
        setRecording(true)
      } catch (e) {
        release()
        throw e
      }
    })
  }

  async function waitForJob(p: Project, path: string, body: object) {
    const base = `/projects/${p.id}`
    const {job} = await api<{job:string}>(base+path,'POST',body)
    for (let i=0;i<210;i++) {
      await new Promise(resolve => window.setTimeout(resolve,3000))
      const status = await api<{status:string;error?:string;project?:Project}>(base+'/jobs/'+job)
      if (status.status === 'failed') throw new Error(status.error || 'Audio processing failed.')
      if (status.project) return status.project
    }
    throw new Error('Processing is taking longer than expected. Check your project again soon.')
  }

  const produce = () => task('Producing your song…', async () => {
    if (!project) return
    sync(await waitForJob(project, '/jobs/produce', {style, instruction:prompt}))
    setMode('Produced')
  })

  const generate = () => task('Generating instrumental…', async () => {
    const p = await getProject()
    sync(await waitForJob(p, '/generate', {style,description:prompt.trim() || 'A modern hip-hop backing track for a freestyle.'}))
    setSelected('instrumental')
    setMode('Track')
  })

  const mix = () => task('Rendering mix…', async () => {
    if (!project) return
    sync(await waitForJob(project, '/jobs/mix', {
      channels: channels.filter(c => project.tracks[c.track]),
    }))
    setMode('Produced')
  })

  function changeChannel(track: string, values: Partial<Channel>) {
    setChannels(previous => previous.map(c => c.track === track ? {...c, ...values} : c))
    setDirty(true)
  }

  function play() {
    if (!audio.current || !current) return
    if (!audio.current.paused) audio.current.pause()
    else {
      const relative = position - (current.offset || 0)
      audio.current.currentTime = relative < 0 || relative >= current.duration ? 0 : relative
      audio.current.play().catch(() => setError('Playback failed. Try playing the track again.'))
    }
  }

  function seek(time: number) {
    const target = Math.max(0, Math.min(time, timelineDuration))
    setPosition(target)
    if (audio.current && current) {
      const relative = target - (current.offset || 0)
      if (relative < 0 || relative > current.duration) audio.current.pause()
      audio.current.currentTime = Math.max(0, Math.min(relative, current.duration))
    }
  }

  function scrub(event: React.PointerEvent<HTMLDivElement>) {
    const bounds = event.currentTarget.getBoundingClientRect()
    seek((event.clientX - bounds.left) / bounds.width * timelineDuration)
  }

  const exportFiles = exportOpen && active && <div className="export-menu">
    <a href={active.master.url+'?download=true'} download="TWNN-master.wav">WAV <span>24-bit · 48 kHz</span></a>
    <a href={active.mp3+'?download=true'} download="TWNN-master.mp3">MP3 <span>256 kbps</span></a>
  </div>

  return <>
    <header className="topbar">
      <a className="brand" href="/" aria-label="TWNN Studio home"><span className="brand-icon"><AudioLines size={22}/></span><strong>TWNN<span> STUDIO</span></strong></a>
      <nav aria-label="Workspace">
        <button className="nav-active"><AudioLines size={16}/> Studio</button>
        <button disabled={recording || !!busy} onClick={() => {setDrawer('projects');setConfirmDelete(false)}}><FolderOpen size={16}/> Projects</button>
      </nav>
      <div className="header-end"><button className="icon-button help-button" aria-label="Help" onClick={() => setDrawer('help')}><CircleHelp size={19}/></button>
      <div className="export-wrap"><button className="export-button" disabled={!active || dirty || !!busy} onClick={() => setExportOpen(!exportOpen)}><Download size={16}/> Export <ChevronDown size={14}/></button>{exportFiles}</div></div>
    </header>

    <main className="workspace">
      <section className="editor" aria-label="Recording and arrangement">
        <div className="session-heading">
          <div className="session-copy"><div className="breadcrumb"><span className="live-dot"/> RECORDING WORKSPACE</div>
          {rename ? <form onSubmit={event => { event.preventDefault(); setRename(false); void task('Saving name…', async () => {
            const p = await getProject()
            sync(await api<Project>(`/projects/${p.id}`, 'PATCH', {title:name}))
          }) }}><input aria-label="Project name" autoFocus required maxLength={80} value={name} onChange={e => setName(e.target.value)}/><button>Save</button></form>
          : <h1><button disabled={!!busy || recording} onClick={() => {setName(project?.title || 'Untitled Session'); setRename(true)}}>{project?.title || 'Untitled Session'} <ChevronDown size={19}/></button></h1>}
          <p>Capture a take. Make it yours.</p></div>
          <span className="session-status"><span className="status-dot"/> {recording ? 'Recording' : busy || (project ? 'Saved' : 'Ready to record')}</span>
        </div>

        <div className="capture-panel" onDragOver={event => event.preventDefault()} onDrop={event => {
          event.preventDefault()
          const file = event.dataTransfer.files[0]
          if (file && !recording && !busy && captureTrack) void upload(captureTrack,file,file.name)
        }}>
          <div className="capture-copy"><div className="capture-mark"><Mic size={23}/></div><div><h2>{recording ? `Recording ${captureLabel} · ${clock(elapsed)}` : captureLabel || 'Record your vocals'}</h2><p>{recording && beat ? 'Playing the instrumental while you record.' : captureTrack ? 'Record or upload audio to this track.' : 'Add a vocal track to start recording.'}</p></div></div>
          <div className="capture-buttons">
            {captureTrack ? <>
              <button className={`record-button ${recording ? 'is-recording' : ''}`} disabled={!ready || !!busy} onClick={() => void record()}>{recording ? <Square size={14} fill="currentColor"/> : <span className="record-dot"/>}{recording ? 'Stop recording' : 'Record'}</button>
              <button className="subtle-button" disabled={!ready || recording || !!busy} onClick={() => chooseVocalFile(captureTrack)}><Upload size={16}/> Upload</button>
            </> : <button className="record-button" disabled={!ready || !!busy || recording} onClick={() => setDrawer('tracks')}><Plus size={16}/> Add vocal track</button>}
          </div>
          {hasVocals && <button className="producer-jump" onClick={() => document.getElementById('producer')?.scrollIntoView({behavior:'smooth',block:'start'})}><Sparkles size={14}/> Producer</button>}
        <div className="capture-decoration" aria-hidden="true">{Array.from({length:42}, (_, i) => <i key={i} style={{height: `${8+Math.abs(Math.sin(i*1.6)*Math.cos(i*.15))*80}px`}}/>)}</div>
          <input ref={vocalFile} type="file" hidden accept="audio/*,.m4a,.wav,.mp3,.webm,.flac,.ogg" onChange={e => {const file=e.target.files?.[0]; if (file && uploadTarget.current) void upload(uploadTarget.current,file,file.name);e.target.value=''}}/>
          <input ref={beatFile} type="file" hidden accept="audio/*,.m4a,.wav,.mp3,.webm,.flac,.ogg" onChange={e => {const file=e.target.files?.[0]; if (file) void upload('instrumental',file,file.name);e.target.value=''}}/>
        </div>

        <div className="arrangement">
          <div className="arrangement-head"><div><AudioLines size={18}/><h2>Arrangement</h2><span>{tracks.length} {tracks.length === 1 ? 'track' : 'tracks'}</span></div><div className="arrangement-actions">
            <button disabled={!ready || recording || !!busy} className="beat-button" onClick={() => beatFile.current?.click()}><Upload size={15}/> Import beat</button>
            <button disabled={!ready || recording || !!busy} className="beat-button" onClick={() => setDrawer('tracks')}><Plus size={16}/> Add track</button>
          </div></div>
          <div className="transport">
            <div className="play-controls"><button className="icon-button rewind" aria-label="Return to start" onClick={() => seek(0)} disabled={recording || !!busy}><RotateCcw size={15}/></button>
            <button className="play" aria-label={playing ? 'Pause' : 'Play'} disabled={!current || recording} onClick={play}>{playing ? <Pause size={17} fill="currentColor"/> : <Play size={16} fill="currentColor"/>}</button>
            <span className="time">{clock(position)} <i>/ {clock(total)}</i></span></div>
            <div className="ab-control" aria-label="Compare playback">
              <button className={mode==='Original' ? 'chosen' : ''} onClick={() => setMode('Original')}>Original</button>
              <button className={mode==='Produced' ? 'chosen' : ''} onClick={() => setMode('Produced')} disabled={!active}>Produced</button>
            </div>
          </div>
          <div className="scrub-bar"><input type="range" aria-label="Playhead position" min="0" max={timelineDuration} step="0.01" value={Math.min(position,timelineDuration)} disabled={recording || !!busy} onChange={event => seek(Number(event.target.value))}/></div>
          <div className="timeline" aria-label="Track timeline">
            <div className="track-labels">
              <div className="ruler-label">TRACKS</div>
              {tracks.map(([id,label,color,Icon]) => {
                const channel = channels.find(c=>c.track===id)!
                return <div key={id} className={`track-label ${selected===id ? 'selected' : ''}`} style={{'--track':color} as React.CSSProperties}>
                  <button className="track-select" disabled={recording || !!busy} aria-label={media[id] ? `Select ${label} for playback` : label} onClick={() => {setSelected(id); if (media[id]) setMode('Track')}}><span className="track-icon"><Icon size={15}/></span><span>{label}<small>{id === 'instrumental' ? 'BEAT' : id === 'lead' || id.startsWith('vocal-') ? 'VOCAL' : 'LAYER'}</small></span></button>
                  <div className="channel-buttons"><button aria-label={`Mute ${label}`} aria-pressed={channel.mute} disabled={!project?.tracks[id] || !!busy} onClick={() => changeChannel(id,{mute:!channel.mute})}>M</button><button aria-label={`Solo ${label}`} aria-pressed={channel.solo} disabled={!project?.tracks[id] || !!busy} onClick={() => changeChannel(id,{solo:!channel.solo})}>S</button></div>
                </div>
              })}
            </div>
            <div className="timeline-scroll">
              <div className="timeline-content" style={{width:`${zoom*100}%`}}>
                <div className="ruler" onPointerDown={event => {
                  if (recording || busy || event.button !== 0) return
                  scrubPointer.current = event.pointerId
                  event.currentTarget.setPointerCapture(event.pointerId)
                  scrub(event)
                }} onPointerMove={event => { if (scrubPointer.current === event.pointerId) scrub(event) }}
                  onLostPointerCapture={() => { scrubPointer.current = null }}>{Array.from({length:6},(_,i)=><span key={i}>{clock(timelineDuration*i/6)}</span>)}</div>
                {tracks.map(([id,label,color]) => {
                  const clip=media[id]
                  return <div className={`track-lane ${selected===id ? 'lane-selected' : ''}`} key={id}>
                    {clip ? <button className="clip" disabled={recording || !!busy} style={{marginLeft:`${(clip.offset || 0)/timelineDuration*100}%`,width:`${Math.min(100, clip.duration/timelineDuration*100)}%`, '--track':color} as React.CSSProperties} onClick={() => {setSelected(id);setMode('Track')}} aria-label={`Select ${label} clip`}><span>{clip.name || label}</span><Wave peaks={clip.peaks} color={color}/></button>
                      : (id==='lead' || id.startsWith('vocal-')) ? <button className="empty-clip" disabled={!ready || recording || !!busy} onClick={() => chooseVocalFile(id)} onDragOver={event => event.preventDefault()} onDrop={event => {
                        event.preventDefault()
                        const file = event.dataTransfer.files[0]
                        if (file && !recording && !busy) void upload(id,file,file.name)
                      }}><Mic size={13}/> Drop in a vocal take</button> : id==='instrumental' ? <button className="import-inline" disabled={!!busy || recording} onClick={() => beatFile.current?.click()}><Plus size={13}/> Add instrumental</button> : null}
                  </div>
                })}
                <div className="playhead" style={{left:`${position/timelineDuration*100}%`}}/>
              </div>
            </div>
          </div>
          <div className="arrangement-foot">
            <div className="track-gain"><Volume2 size={16}/><label htmlFor="gain">{tracks.find(t => t[0]===selected)?.[1]}</label>
            <input id="gain" aria-label="Selected track volume" type="range" min="0" max="2" step=".01" value={channels.find(c=>c.track===selected)?.gain ?? 1} disabled={!project?.tracks[selected] || !!busy} onChange={e => changeChannel(selected,{gain:Number(e.target.value)})}/>
            <span>{Math.round((channels.find(c=>c.track===selected)?.gain ?? 1)*100)}%</span>
            {dirty && <button className="apply-mix" disabled={!!busy} onClick={() => void mix()}>Apply mix</button>}</div>
            <div className="zoom"><button className="icon-button" aria-label="Zoom out" disabled={zoom<=1} onClick={() => setZoom(zoom-.5)}><ChevronLeft size={15}/></button><span>{zoom*100}%</span><button className="icon-button" aria-label="Zoom in" disabled={zoom>=3} onClick={() => setZoom(zoom+.5)}><ChevronRight size={15}/></button></div>
          </div>
        </div>
        <audio ref={audio} src={current?.url} preload="metadata" onTimeUpdate={e => {
          if (!e.currentTarget.paused && !recording) setPosition(e.currentTarget.currentTime + (current?.offset || 0))
        }} onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)} onEnded={() => setPlaying(false)}/>
        <audio ref={beatMonitor} src={beat?.url} preload="auto" onTimeUpdate={event => {
          if (recording && !event.currentTarget.paused) setPosition(event.currentTarget.currentTime)
        }}/>
      </section>

      <aside className="producer" id="producer">
        <div className="producer-title"><div className="producer-icon"><Sparkles size={21}/></div><div><h2>AI Producer</h2><p>Production controls</p></div></div>
        <div className="producer-body">
          <h3>Production style</h3>
          <div className="style-grid">{styles.map(([label,description,Icon]) => <button key={label} className={style===label ? 'style-selected' : ''} aria-pressed={style===label} onClick={() => setStyle(label)} disabled={!!busy}><Icon size={17}/><strong>{label}</strong><span>{description}</span></button>)}</div>
          <div className="section-rule"/>
          <label className="prompt-label" htmlFor="producer-prompt"><WandSparkles size={16}/> Producer instructions</label>
          <textarea id="producer-prompt" maxLength={800} value={prompt} onChange={e => setPrompt(e.target.value)} placeholder="Try “make the vocal brighter” or “more reverb, no doubles”" disabled={!!busy}/>
          <details className="producer-options"><summary>Reference & accompaniment</summary>
            <button className="subtle-button" disabled={!ready || !!busy || recording} onClick={() => referenceFile.current?.click()}><Upload size={14}/> {project?.sources.reference ? 'Replace reference' : 'Import reference'}</button>
            <input ref={referenceFile} type="file" hidden aria-label="Authorized reference recording" accept="audio/*,.m4a,.wav,.mp3,.flac" onChange={e => {const file=e.target.files?.[0]; if (file) void upload('reference',file,file.name); e.target.value=''}}/>
            <p>{project?.sources.reference ? project.sources.reference.name : 'Choose audio you have permission to use. The master will use its measured loudness as a guide.'}</p>
            {available && <button className="subtle-button" disabled={!ready || !!busy || recording} onClick={() => void generate()}><Music2 size={14}/> Generate instrumental</button>}
          </details>
          <button className="produce-button" disabled={!hasVocals || !!busy || recording} onClick={() => void produce()}><Sparkles size={18}/> {busy === 'Producing your song…' ? 'Producing…' : 'Produce My Song'}</button>
          <p className="produce-note"><Headphones size={13}/>{hasVocals ? 'Your original takes are preserved.' : 'Record or upload a vocal to get started.'}</p>
        </div>
        <section className="versions"><h3><Clock3 size={16}/> Version history</h3>
          {project?.versions.length ? <ul>{[...project.versions].reverse().map((version,i)=> <li key={version.id}><button disabled={!!busy || recording || version.id === active?.id} onClick={() => void task('Restoring version…', async () => {
            sync(await api<Project>(`/projects/${project.id}/restore/${version.id}`, 'POST'))
            setMode('Produced')
            setPrompt(version.instruction)
          })}><span>{version.style} mix · v{project.versions.length-i}</span><small>{version.id===active?.id ? 'Active' : 'Restore'}</small></button></li>)}</ul> : <p>Produced mixes will appear here.</p>}
        </section>
      </aside>
      {error && <div role="alert" className="toast"><span>{error}</span><button aria-label="Dismiss error" onClick={() => setError('')}><X size={18}/></button></div>}
    </main>

    {drawer && <div className="overlay" onClick={() => setDrawer(null)}><section role="dialog" aria-modal="true" aria-label={drawer==='projects' ? 'Projects' : drawer==='tracks' ? 'Add track' : 'Studio help'} onClick={e => e.stopPropagation()}>
      <div className="dialog-head"><h2>{drawer==='projects' ? 'Projects' : drawer==='tracks' ? 'Add track' : 'Studio help'}</h2><button className="icon-button" aria-label="Close dialog" onClick={() => setDrawer(null)}><X size={20}/></button></div>
      {drawer==='tracks' ? <ul className="project-list">{trackRoles.map(label =>
        <li key={label}><button disabled={!!busy || recording} onClick={() => void addTrack(label)}><Mic size={17}/>{label}<Plus size={16}/></button></li>
      )}</ul> : drawer==='projects' ? <>
        <button className="subtle-button" disabled={!!busy || recording} onClick={() => void task('Creating project…', async () => {sync(await api<Project>('/projects','POST',{title:'Untitled Session'}));setMode('Original');setPrompt('');setDrawer(null)})}><Plus size={16}/> New project</button>
        <ul className="project-list">{projects.map(p => <li key={p.id}><button disabled={!!busy} onClick={() => {sync(p);setMode(p.active ? 'Produced' : 'Original');setPrompt(p.active?.instruction || '');setDrawer(null)}}><FileAudio size={17}/>{p.title}<ChevronRight size={16}/></button></li>)}</ul>
        {project && <button className="delete" disabled={!!busy} onClick={() => {
          if (!confirmDelete) {setConfirmDelete(true);return}
          void task('Deleting project…',async () => {
            await api(`/projects/${project.id}`,'DELETE')
            setProjects(list => list.filter(p=>p.id!==project.id));setProject(null);setChannels(starterChannels());setSelected('instrumental');setPosition(0);setDirty(false);setMode('Original');setPrompt('');setDrawer(null)
          })
        }}>{confirmDelete ? `Permanently delete “${project.title}”` : 'Delete current project'}</button>}
      </> : <div className="help-copy"><p>Import a beat, add the vocal tracks you want, and drag the playhead to where you want to record. Select a vocal track before tapping Record. The beat plays while you record.</p><p>Choose a track to hear it by itself. Use M and S to mute or solo tracks, adjust volume, and apply the mix. Export the rendered master as WAV or MP3.</p><p>The local producer understands brightness, warmth, reverb, delay, and dry vocals.</p></div>}
    </section></div>}
  </>
}

createRoot(document.getElementById('root')!).render(<App/>)
