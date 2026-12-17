import React, { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Activity, AudioLines, ChevronDown, ChevronLeft, ChevronRight, CircleHelp, Clock3, Download, FileAudio, FolderOpen, Guitar, Headphones, Layers3, Mic, Music2, Pause, Play, Plus, Radio, RotateCcw, SlidersHorizontal, Sparkles, Square, Upload, Volume2, WandSparkles, Waves, X } from 'lucide-react'
import './style.css'
import { StudioAudio, monitorPlan } from './studio-audio'
import { captureConstraints, defaultRecordingMode, type RecordingMode } from './capture-profile'

type BrowserAudioSession = EventTarget & {type: string; state: string}
const audioSession = () => (navigator as Navigator & {audioSession?: BrowserAudioSession}).audioSession
function routeAudio(session: BrowserAudioSession | undefined, type: string) {
  try { if (session) session.type = type } catch { /* The browser controls audio routing. */ }
}

const knownTracks = [
  ['lead', 'Lead Vocal', '#ff317d', Mic, 1],
  ['highs', 'Highs', '#f3a94d', AudioLines, .12],
  ['lows', 'Lows', '#a48bfa', AudioLines, .15],
  ['doubles', 'Doubles', '#5da4fa', Layers3, .24],
  ['harmonies', 'Harmonies', '#4bd5ae', Music2, .11],
  ['adlibs', 'Generated ad-libs', '#f581bd', Radio, .19],
  ['instrumental', 'Instrumental', '#e8cd65', Guitar, .62],
] as const
const trackRoles = ['Verse 1', 'Verse 2', 'Verse 3', 'Hook', 'Ad-libs'] as const
type TrackRole = typeof trackRoles[number]
type TrackLane = {id: string; label: TrackRole}
const layerOptions = [
  ['highs', 'Highs'], ['lows', 'Lows'], ['doubles', 'Doubles'],
  ['harmonies', 'Harmonies'], ['adlibs', 'Ad-libs'],
] as const
type GeneratedLayer = typeof layerOptions[number][0]
type Quality = {integrated_lufs: number | null; true_peak_dbtp: number | null; peak_adjustment_db: number}
const instrumental = knownTracks[6]
const styles = [
  ['Clean', 'Crisp & balanced', Activity],
  ['Warm', 'Rich & smooth', AudioLines],
  ['Atmospheric', 'Wide & spacious', Waves],
  ['Punchy', 'Bold & upfront', SlidersHorizontal],
] as const
type Style = typeof styles[number][0]
type Media = {url: string; peaks: number[]; duration: number; offset?: number; name?: string; raw_url?: string; suggested_gain?: number; processing?: {noise_floor_db?: number | null}; sync?: {method: string; correction_ms: number | null}}
type Channel = {track: string; gain: number; mute: boolean; solo: boolean}
type Version = {id: string; style: Style; master: Media; mp3: string; channels: Channel[]; instruction: string; quality?: Quality; generated_layers?: GeneratedLayer[]; layer_source?: string}
type Project = {id: string; title: string; style: Style; lanes?: TrackLane[]; sources: Record<string, Media>; tracks: Record<string, Media>; active: Version | null; versions: Version[]; mix_stale?: boolean; takes?: Record<string,Media[]>}
const jobStageLabels: Record<string, string> = {
  queued: 'Waiting for an audio worker…',
  cleaning: 'Cleaning vocals…',
  analyzing: 'Analyzing vocals…',
  planning: 'Planning production…',
  rendering: 'Processing tracks…',
  mixing: 'Mixing tracks…',
  mastering: 'Mastering your song…',
  verifying: 'Checking the audio…',
  encoding: 'Preparing WAV and MP3…',
  saving: 'Saving your version…',
  generating: 'Generating the instrumental…',
  importing: 'Importing the generated audio…',
}
const LATENCY_KEY = 'twnn-recording-latency-ms'
const RECORDING_MODE_KEY = 'twnn-recording-mode'
const clampLatency = (ms: number) => Math.max(-1000, Math.min(1000, Math.round(ms)))
const clock = (s: number) => `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(Math.floor(s % 60)).padStart(2, '0')}`
function arrangementTracks(project: Project | null) {
  const manual = (project?.lanes || []).map(({id, label}) =>
    [id, label, label === 'Hook' ? '#4bd5ae' : label === 'Ad-libs' ? '#f581bd' : '#ff317d', Mic, 1] as const)
  const existing = knownTracks.slice(0, 6).filter(([id]) => project?.sources[id] || project?.tracks[id])
  return [instrumental, ...existing, ...manual]
}
const starterChannels = (project: Project | null = null): Channel[] =>
  arrangementTracks(project).map(([track,,,,gain]) => ({track, gain:project?.sources[track]?.suggested_gain ?? gain, mute:false, solo:false}))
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

const Wave = React.memo(function Wave({peaks, color}: {peaks: number[]; color: string}) {
  return <svg viewBox={`0 0 ${peaks.length * 3} 50`} preserveAspectRatio="none" aria-hidden="true">
    {peaks.map((peak, i) => <rect key={i} fill={color} x={i * 3} y={25 - Math.max(1, peak*24)} width="1.8" height={Math.max(2, peak*48)} rx=".7"/>)}
  </svg>
})

function App() {
  const [projects, setProjects] = useState<Project[]>([])
  const [project, setProject] = useState<Project | null>(null)
  const [approvedStyle, setApprovedStyle] = useState<Style | null>(null)
  const [style, setStyle] = useState<Style>('Clean')
  const [channels, setChannels] = useState(() => starterChannels())
  const [selected, setSelected] = useState('instrumental')
  const [mode, setMode] = useState<'Original'|'Produced'|'Track'|'Mixer'>('Original')
  const [available, setAvailable] = useState(false)
  const [ready, setReady] = useState(false)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [generatedLayers, setGeneratedLayers] = useState<GeneratedLayer[]>([])
  const [layerSource, setLayerSource] = useState('')
  const [prompt, setPrompt] = useState('')
  const [dirty, setDirty] = useState(false)
  const [drawer, setDrawer] = useState<'projects'|'help'|'tracks'|'settings'|null>(null)
  const [latency, setLatency] = useState(() => Number(localStorage.getItem(LATENCY_KEY)) || 0)
  const [latencyDraft, setLatencyDraft] = useState(String(latency))
  const [recordingMode, setRecordingMode] = useState<RecordingMode>(() =>
    localStorage.getItem(RECORDING_MODE_KEY) === 'headphones' ? 'headphones' : 'speaker')
  const [rawTrack, setRawTrack] = useState<string | null>(null)
  const [calibratedTake, setCalibratedTake] = useState<string | null>(null)
  const [inputLevel, setInputLevel] = useState(0)
  const [inputClipped, setInputClipped] = useState(false)
  const [recordingNotice, setRecordingNotice] = useState('')
  const [startingPreview, setStartingPreview] = useState(false)
  const [recording, setRecording] = useState(false)
  const [elapsed, setElapsed] = useState(0)
  const [position, setPosition] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [exportOpen, setExportOpen] = useState(false)
  const [overdub, setOverdub] = useState(false)
  const [retry, setRetry] = useState<{blob:Blob; name:string; project:string; save:()=>void} | null>(null)
  const [lastMove, setLastMove] = useState<{url:string; offset:number} | null>(null)
  const [dragStart, setDragStart] = useState<number | null>(null)
  const dragOrigin = useRef({x:0, seconds:0, scale:0})
  const timelineScroll = useRef<HTMLDivElement>(null)
  const [zoom, setZoom] = useState(1)
  const [rename, setRename] = useState(false)
  const [name, setName] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const audio = useRef<HTMLAudioElement>(null)
  const studioAudio = useRef<StudioAudio | null>(null)
  const preview = useRef<{clips: Awaited<ReturnType<StudioAudio['prepare']>>; time: number; position: number} | null>(null)
  const previewEpoch = useRef(0)
  const previewChannels = useRef<Channel[]>([])
  const previewGainEdits = useRef(new Set<string>())
  const recordMonitor = useRef<{time: number} | null>(null)
  const recordingStart = useRef(0)
  const uploadTarget = useRef('')
  const scrubPointer = useRef<number | null>(null)
  const vocalFile = useRef<HTMLInputElement>(null)
  const beatFile = useRef<HTMLInputElement>(null)
  const referenceFile = useRef<HTMLInputElement>(null)
  const recorder = useRef<MediaRecorder | null>(null)
  const routingTimer = useRef<number | undefined>(undefined)
  const initial = useRef(false)
  const activeAction = useRef(false)
  const recordingStream = useRef<MediaStream | null>(null)
  const active = project?.active
  const tracks = arrangementTracks(project)
  const media = {...project?.tracks, ...project?.sources}
  const captureTrack = selected === 'lead' || project?.lanes?.some(lane => lane.id === selected) ? selected : null
  const captureLabel = tracks.find(track => track[0] === captureTrack)?.[1]
  const hasVocals = tracks.some(([id]) => id !== 'instrumental' && !!project?.sources[id])
  const beat = project?.sources.instrumental
  const arrangement = tracks.flatMap(([track]) => {
    const source = project?.sources[track]
    return source ? [{track, ...source}] : []
  })
  const mixerMode = mode === 'Mixer'
  const multitrack = mode === 'Original' || mixerMode
  const playbackClips = mixerMode
    ? Object.entries(project?.tracks ?? {}).map(([track, source]) => ({track, ...source}))
    : arrangement
  const takes = project?.takes?.[selected] ?? []
  const arrangementEnd = Math.max(0, ...playbackClips.map(clip => clip.duration + (clip.offset || 0)))
  const selectedSource = project?.sources[selected]
  const selectedAudio = selectedSource || media[selected]
  const current = mode === 'Produced' ? active?.master : mode === 'Track' && selectedAudio ? {...selectedAudio, url:(rawTrack === selected && selectedAudio.raw_url) || selectedAudio.url} : undefined
  const canPlay = multitrack ? playbackClips.length > 0 : !!current
  function arrangementChannels(mixer: Channel[]) {
    return mixer.flatMap(channel => {
      const source = project?.sources[channel.track]
      if (!source) return []
      // A rendered stem has different loudness from its source. Keep explicit fader edits.
      const useSource = channel.track !== 'instrumental' && !previewGainEdits.current.has(channel.track)
      return [{...channel, gain:useSource ? source.suggested_gain ?? channel.gain : channel.gain}]
    })
  }
  previewChannels.current = mixerMode ? channels : arrangementChannels(channels)
  const selectedGain = (mode === 'Produced' ? undefined : previewChannels.current.find(c => c.track === selected)?.gain)
    ?? channels.find(c => c.track === selected)?.gain ?? 1
  const total = Math.max(0, ...tracks.map(([id]) => (media[id]?.offset || 0) + (media[id]?.duration || 0)), active?.master.duration || 0)
  const timelineDuration = Math.max(15, Math.ceil(Math.max(total, recording ? position : 0) / 5) * 5)

  function getStudioAudio() {
    return studioAudio.current ??= new StudioAudio()
  }

  function stopPlayback() {
    previewEpoch.current++
    preview.current = null
    studioAudio.current?.stop()
    audio.current?.pause()
    setPlaying(false)
    setStartingPreview(false)
  }

  function chooseLane(id: string) {
    setSelected(id)
    setRawTrack(null)
    if (!mixerMode && !project?.sources[id] && project?.tracks[id]) selectMode('Track')
    else if (!multitrack) selectMode('Original')
  }

  function selectMode(next: typeof mode) {
    stopPlayback()
    setMode(next)
  }

  function sync(next: Project, keepVocalLevels = false, newSource?: string) {
    stopPlayback()
    setProject(next)
    setRawTrack(null)
    setProjects(all => all.some(p => p.id === next.id) ? all.map(p => p.id === next.id ? next : p) : [next, ...all])
    setStyle(next.style)
    if (!keepVocalLevels || next.mix_stale) setDirty(false)
    if (!keepVocalLevels) previewGainEdits.current.clear()
    if (project?.id !== next.id) {
      studioAudio.current?.retain([])
      setRecordingNotice('')
    }
    if (newSource) previewGainEdits.current.delete(newSource)
    setChannels(previous => starterChannels(next).map(channel =>
      (keepVocalLevels ? (channel.track === newSource ? undefined : previous.find(c => c.track === channel.track)) :
        next.mix_stale ? undefined : next.active?.channels.find(c => c.track === channel.track)) || channel))
    setSelected(previous => arrangementTracks(next).some(track => track[0] === previous) ? previous : 'instrumental')
    if (project?.id !== next.id) {
      setPosition(0)
      setLastMove(null)
      setGeneratedLayers(next.active?.generated_layers ?? [])
      setLayerSource(next.active?.layer_source ?? '')
    }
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
    const devices = navigator.mediaDevices
    if (!devices?.enumerateDevices) return
    const detect = () => { void detectRecordingMode() }
    detect()
    devices.addEventListener('devicechange', detect)
    return () => devices.removeEventListener('devicechange', detect)
  }, [])

  async function detectRecordingMode() {
    const devices = await navigator.mediaDevices?.enumerateDevices().catch(() => [])
    if (!devices || localStorage.getItem(RECORDING_MODE_KEY)) return
    setRecordingMode(defaultRecordingMode(devices.filter(device => device.kind === 'audioinput').map(device => device.label)))
  }

  function saveLatency(value: number) {
    const bounded = clampLatency(value)
    localStorage.setItem(LATENCY_KEY, String(bounded))
    setLatency(bounded)
  }

  useEffect(() => {
    if (!recording) return
    const start = performance.now()
    const timer = window.setInterval(() => {
      const seconds = (performance.now()-start)/1000
      setElapsed(seconds)
      const monitor = recordMonitor.current
      const audioTime = studioAudio.current?.context.currentTime
      const elapsedOnBeat = monitor && audioTime !== undefined ? Math.max(0, audioTime - monitor.time) : seconds
      setPosition(recordingStart.current + elapsedOnBeat)
      if (seconds >= 600 && recorder.current?.state === 'recording') recorder.current.stop()
    }, 200)
    return () => clearInterval(timer)
  }, [recording])
  useEffect(() => {
    if (!multitrack || !playing) return
    let frame: number
    function tick() {
      const activePreview = preview.current
      if (!activePreview || !studioAudio.current) return
      const playhead = activePreview.position + Math.max(0, studioAudio.current.context.currentTime - activePreview.time)
      if (playhead >= arrangementEnd) {
        setPosition(arrangementEnd)
        stopPlayback()
        return
      }
      setPosition(playhead)
      frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [mode, playing, arrangementEnd])
  useEffect(() => {
    const view = timelineScroll.current
    if (!view || zoom <= 1 || (!playing && !recording)) return
    const x = view.scrollWidth * position / timelineDuration
    if (x < view.scrollLeft || x > view.scrollLeft + view.clientWidth - 12) {
      view.scrollLeft = Math.max(0, x - view.clientWidth * .2)
    }
  }, [playing, recording, position, timelineDuration, zoom])

  useEffect(() => () => {
    recordingStream.current?.getTracks().forEach(track => track.stop())
    studioAudio.current?.close()
  }, [])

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
    sync(next, true)
    setSelected(next.lanes!.at(-1)!.id)
    setMode('Original')
    setDrawer(null)
  })

  function chooseVocalFile(track: string) {
    uploadTarget.current = track
    vocalFile.current?.click()
  }

  async function upload(kind: string, blob: Blob, filename: string, offset = 0,
                        monitor: RecordingMode | 'none' = 'none', beatPosition?: number, partial = false, monitored: string[] = []) {
    await task(kind === 'reference' ? 'Importing reference…' : kind === 'instrumental' ? 'Importing instrumental…' : 'Importing vocal…', async () => {
      const p = await getProject()
      const form = new FormData()
      form.append('file', blob, filename)
      form.append('offset', String(offset))
      form.append('monitor', monitor)
      form.append('monitor_beat', String(beatPosition !== undefined))
      if (monitor === 'speaker' && monitored.length) form.append('monitor_tracks', monitored.join(','))
      if (beatPosition !== undefined) form.append('beat_position', String(beatPosition))
      let next: Project
      try {
        const path = `/source/${kind}`
        next = kind === 'instrumental' || kind === 'reference'
          ? await api<Project>(`/projects/${p.id}${path}`, 'POST', form)
          : await waitForJob(p, path + '?background=true', form)
      } catch (error) {
        if (monitor !== 'none') {
          setRetry({blob, name:filename, project:p.id, save:() => void upload(kind, blob, filename, offset, monitor, beatPosition, partial, monitored)})
        }
        throw error
      }
      if (monitor !== 'none') {
        setRetry(null)
        setPosition(recordingStart.current)
      }
      sync(next, true, kind)
      const floor = next.sources[kind]?.processing?.noise_floor_db
      const warn = monitor === 'headphones' && floor != null && floor > -20
      setRecordingNotice([
        partial && 'Recording interrupted. Partial take saved.',
        warn && 'This take sounds like the beat played out loud. Record in Speaker mode for cleanup.',
      ].filter(Boolean).join(' '))
      if (kind !== 'reference') {
        setMode('Original')
        setSelected(kind)
      }
    })
  }

  async function record() {
    if (recorder.current?.state === 'recording') {
      recorder.current.stop()
      return
    }
    if (recorder.current || activeAction.current || !captureTrack || retry) return
    await task('Opening microphone…', async () => {
      if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
        throw new Error('Microphone recording requires HTTPS and a browser with MediaRecorder support.')
      }
      const startAt = Math.min(600, position)
      const session = audioSession()
      const listenMode = recordingMode
      const backing = monitorPlan(arrangement, arrangementChannels(channels), captureTrack, beat?.suggested_gain, overdub)
      if (beat && startAt >= beat.duration && backing.clips.some(clip => clip.track === 'instrumental')) {
        throw new Error('Move the playhead earlier to record over the beat.')
      }
      const monitoringBeat = backing.clips.some(clip => clip.track === 'instrumental')
      setRecordingNotice('')
      let stream: MediaStream | undefined
      let disconnectInput = () => {}
      const release = () => {
        disconnectInput()
        studioAudio.current?.stop()
        recordMonitor.current = null
        stream?.getTracks().forEach(track => track.stop())
        recordingStream.current = null
        routeAudio(session, 'playback')
        routingTimer.current = window.setTimeout(() => routeAudio(session, 'auto'), 0)
        setRecording(false)
        recorder.current = null
      }
      try {
        stopPlayback()
        window.clearTimeout(routingTimer.current)
        routeAudio(session, 'play-and-record')
        const sound = getStudioAudio()
        const resumed = sound.resume()
        void resumed.catch(() => undefined)
        sound.retain(arrangement.map(clip => clip.url))
        const monitorReady = backing.clips.length
          ? Promise.all([resumed, sound.prepare(backing.clips)])
          : null
        // A failed decode is handled below after microphone permission resolves.
        void monitorReady?.catch(() => undefined)
        stream = await navigator.mediaDevices.getUserMedia(captureConstraints(listenMode))
        void detectRecordingMode()
        recordingStream.current = stream
        const mime = ['audio/mp4','audio/webm;codecs=opus','audio/webm'].find(type => MediaRecorder.isTypeSupported(type))
        const device = new MediaRecorder(stream, mime ? {mimeType:mime} : undefined)
        const decoded = monitorReady ? (await monitorReady)[1] : null
        await resumed
        await sound.resume()
        const pieces: Blob[] = []
        let savedOffset = startAt + latency / 1000
        device.ondataavailable = event => { if (event.data.size) pieces.push(event.data) }
        let beatPosition = monitoringBeat ? startAt : undefined
        let interrupted = false
        const interrupt = () => {
          interrupted = true
          if (device.state === 'recording') device.stop()
        }
        const checkSession = () => { if (session?.state === 'interrupted') interrupt() }
        const checkVisibility = () => { if (document.hidden) interrupt() }
        const inputs = stream.getAudioTracks()
        const mic = sound.context.createMediaStreamSource(stream)
        const analyser = sound.context.createAnalyser()
        // Keep the meter in the active render graph without feeding mic audio back.
        const silentOutput = sound.context.createGain()
        silentOutput.gain.value = 0
        mic.connect(analyser).connect(silentOutput).connect(sound.context.destination)
        const samples = new Float32Array(analyser.fftSize)
        let frame = 0
        let meterAt = -Infinity
        const meter = (now: number) => {
          if (now - meterAt >= 50) {
            meterAt = now
            analyser.getFloatTimeDomainData(samples)
            let peak = 0
            let energy = 0
            for (const sample of samples) {
              peak = Math.max(peak, Math.abs(sample))
              energy += sample * sample
            }
            setInputLevel(Math.min(1, 3 * Math.sqrt(energy / samples.length)))
            if (peak >= .98) setInputClipped(true)
          }
          frame = requestAnimationFrame(meter)
        }
        disconnectInput = () => {
          cancelAnimationFrame(frame)
          mic.disconnect()
          analyser.disconnect()
          silentOutput.disconnect()
          inputs.forEach(track => {
            track.removeEventListener('ended', interrupt)
            track.removeEventListener('mute', interrupt)
          })
          session?.removeEventListener('statechange', checkSession)
          document.removeEventListener('visibilitychange', checkVisibility)
        }
        inputs.forEach(track => {
          track.addEventListener('ended', interrupt)
          track.addEventListener('mute', interrupt)
        })
        session?.addEventListener('statechange', checkSession)
        document.addEventListener('visibilitychange', checkVisibility)
        device.onerror = () => { interrupted = true; interrupt() }
        device.onstart = () => {
          const monitor = recordMonitor.current
          if (!sound || !monitor) return
          const context = sound.context
          const outputDelay = (context.baseLatency || 0) + (context.outputLatency || 0)
          // Both timestamps use the context clock. Browser latency is an estimate of output only.
          const difference = context.currentTime - monitor.time
          if (monitoringBeat) beatPosition = Math.min(600, startAt + Math.max(0, difference))
          savedOffset += difference - outputDelay
        }
        let monitorStart = 0
        device.onstop = () => {
          const end = startAt + sound.context.currentTime - monitorStart
          const monitored = (decoded ?? []).filter(clip => clip.track !== 'instrumental'
            && (clip.offset ?? 0) < end && (clip.offset ?? 0) + clip.buffer.duration > startAt)
            .map(clip => clip.track)
          release()
          if (pieces.length) {
            const type = device.mimeType || pieces[0].type
            const offset = Math.min(600, Math.max(-2, savedOffset))
            if (interrupted) setRecordingNotice('Saving interrupted take…')
            void upload(captureTrack, new Blob(pieces, {type}), type.includes('mp4') ? 'Microphone Take.m4a' : 'Microphone Take.webm',
              offset, listenMode, beatPosition, interrupted, monitored)
          } else {
            setRecordingNotice('The microphone captured no audio. Try another take.')
          }
        }
        recorder.current = device
        recordingStart.current = startAt
        if (decoded) {
          const time = sound.start(decoded, startAt, backing.channels)
          monitorStart = time
          recordMonitor.current = {time}
        }
        if (document.hidden || inputs.some(track => track.readyState === 'ended')) {
          throw new Error('Microphone unavailable. Return to the studio and try again.')
        }
        device.start(1000)
        setInputLevel(0)
        setInputClipped(false)
        frame = requestAnimationFrame(meter)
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
      if (i) await new Promise(resolve => window.setTimeout(resolve,body instanceof FormData && i < 10 ? 350 : 3000))
      const status = await api<{status:string;stage?:string;error?:string;project?:Project}>(base+'/jobs/'+job)
      if (status.status === 'failed') throw new Error(status.error || 'Audio processing failed.')
      if (status.project) return status.project
      const label = status.stage && jobStageLabels[status.stage]
      if (label) setBusy(label)
    }
    throw new Error('Processing is taking longer than expected. Check your project again soon.')
  }

  function hasSignal(strip: Channel[]) {
    const anySolo = strip.some(channel => channel.solo)
    return strip.some(channel => !channel.mute && channel.gain > 0 && (!anySolo || channel.solo))
  }

  const produce = () => task('Producing your song…', async () => {
    if (!project) return
    stopPlayback()
    const strip = arrangementChannels(channels)
    if (!hasSignal(strip)) {
      throw new Error('Unmute a track and raise its volume before producing.')
    }
    sync(await waitForJob(project, '/jobs/produce', {
      style,
      instruction:prompt,
      arrangement:strip,
      generated_layers:generatedLayers,
      layer_source:generatedLayers.length && project.sources[layerSource] ? layerSource : undefined,
    }))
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
    stopPlayback()
    const stems = channels.filter(c => project.tracks[c.track])
    if (!hasSignal(stems)) throw new Error('Unmute a track and raise its volume before mixing.')
    sync(await waitForJob(project, '/jobs/mix', {
      channels: stems,
    }))
    setMode('Produced')
  })

  function changeChannel(track: string, values: Partial<Channel>) {
    if (values.gain !== undefined) previewGainEdits.current.add(track)
    const next = channels.map(channel => channel.track === track ? {...channel, ...values} : channel)
    setChannels(next)
    if (preview.current) studioAudio.current?.update(mixerMode ? next : arrangementChannels(next))
    if (mode === 'Produced') selectMode(project?.mix_stale ? 'Original' : 'Mixer')
    if (mode === 'Track') selectMode(project?.tracks[track] && !project.mix_stale ? 'Mixer' : 'Original')
    if (active && !project?.mix_stale) setDirty(true)
  }

  function editTake(take: Media, offset?: number, undo = false) {
    if (!project || !selectedSource || !captureTrack) return
    void task('Saving take…', async () => {
      const next = await api<Project>(`/projects/${project.id}/source/${captureTrack}/take`, 'PATCH', {
        current_url:selectedSource.url, take_url:take.url, offset,
      })
      setLastMove(undo || offset === undefined ? null : {url:selectedSource.url, offset:selectedSource.offset ?? 0})
      sync(next, true)
      setMode('Original')
      setPosition(Math.max(0, next.sources[captureTrack].offset ?? 0))
    })
  }

  const nudgeClip = (delta_ms: -10 | 10) => task('Moving clip…', async () => {
    if (!project || !captureTrack) return
    const next = await api<Project>(`/projects/${project.id}/source/${captureTrack}/offset`, 'PATCH', {delta_ms})
    if (selectedSource) setLastMove({url:selectedSource.url, offset:selectedSource.offset ?? 0})
    sync(next, true)
    setMode('Original')
  })

  async function play() {
    if (playing || startingPreview) {
      stopPlayback()
      return
    }
    if (multitrack) {
      if (!playbackClips.length) return
      if (!hasSignal(previewChannels.current)) {
        setError('All audible tracks are muted or turned down.')
        return
      }
      const request = ++previewEpoch.current
      setStartingPreview(true)
      try {
        const sound = getStudioAudio()
        sound.retain(playbackClips.map(clip => clip.url))
        const [, clips] = await Promise.all([sound.resume(), sound.prepare(playbackClips)])
        if (request !== previewEpoch.current) return
        const from = position >= arrangementEnd ? 0 : position
        preview.current = {clips, position:from, time:sound.start(clips, from, previewChannels.current)}
        setPosition(from)
        setPlaying(true)
      } catch {
        if (request === previewEpoch.current) setError('A track could not be loaded for playback.')
      } finally {
        if (request === previewEpoch.current) setStartingPreview(false)
      }
    } else if (audio.current && current) {
      const relative = position - (current.offset || 0)
      audio.current.currentTime = relative < 0 || relative >= current.duration ? Math.max(0, -(current.offset || 0)) : relative
      audio.current.play().catch(() => setError('Playback failed. Try playing the track again.'))
    }
  }

  function seek(time: number) {
    const target = Math.max(0, Math.min(time, timelineDuration))
    setPosition(target)
    const currentPreview = preview.current
    if (currentPreview && studioAudio.current) {
      if (target >= arrangementEnd) {
        stopPlayback()
      } else {
        const start = studioAudio.current.start(currentPreview.clips, target, previewChannels.current)
        preview.current = {...currentPreview, time:start, position:target}
      }
    } else if (startingPreview) {
      stopPlayback()
    } else if (audio.current && current) {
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

  const drawerTitle = drawer && {projects:'Projects', tracks:'Add track', help:'Studio help', settings:'Recording settings'}[drawer]

  return <>
    <header className="topbar">
      <a className="brand" href="/" aria-label="TWNN Studio home"><span className="brand-icon"><AudioLines size={22}/></span><strong>TWNN<span> STUDIO</span></strong></a>
      <nav aria-label="Workspace">
        <button className="nav-active"><AudioLines size={16}/> Studio</button>
        <button disabled={recording || !!busy} onClick={() => {setDrawer('projects');setConfirmDelete(false)}}><FolderOpen size={16}/> Projects</button>
      </nav>
      <div className="header-end"><button className="icon-button help-button" aria-label="Help" onClick={() => setDrawer('help')}><CircleHelp size={19}/></button>
      <div className="export-wrap"><button className="export-button" disabled={!active || recording || !!busy} onClick={() => setExportOpen(!exportOpen)}><Download size={16}/> Export <ChevronDown size={14}/></button>{exportFiles}</div></div>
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
</div>
          <span className="session-status" role="status"><span className="status-dot"/> {recording ? 'Recording' : busy || (project ? 'Saved' : 'Ready to record')}</span>
        </div>

        <div className="capture-panel" onDragOver={event => event.preventDefault()} onDrop={event => {
          event.preventDefault()
          const file = event.dataTransfer.files[0]
          if (file && !recording && !busy && captureTrack) void upload(captureTrack,file,file.name)
        }}>
          {retry && <div className="recovery" role="status">
            <span>Take held on this page. Save it before leaving.</span>
            {retry.project === project?.id && <button className="beat-button" disabled={!!busy} onClick={retry.save}>Retry save</button>}
            <button className="beat-button" onClick={() => {
              const file = URL.createObjectURL(retry.blob)
              const link = document.createElement('a')
              link.href = file
              link.download = retry.name
              link.click()
              window.setTimeout(() => URL.revokeObjectURL(file), 60000)
            }}>Download take</button>
            <button className="beat-button" onClick={() => {
              if (window.confirm('Discard this unsaved recording?')) {
                setRetry(null)
                setRecordingNotice('')
              }
            }}>Discard</button>
          </div>}
          {recordingNotice && <p role="status">{recordingNotice}</p>}
          {recording && <div className="input-meter">
            <meter aria-label="Microphone input level" min={0} max={1} value={inputLevel}/>
            {inputClipped && <span role="status">Clipping</span>}
          </div>}
          {captureTrack && !recording && <label className="capture-route">Recording mode
            <select value={recordingMode} disabled={!!busy} onChange={event => {
              const value = event.target.value
              if (value !== 'speaker' && value !== 'headphones') return
              localStorage.setItem(RECORDING_MODE_KEY, value)
              setRecordingMode(value)
            }}><option value="speaker">Speaker</option><option value="headphones">Headphones</option></select>
          </label>}
          {captureTrack && arrangement.some(clip => clip.track !== captureTrack && clip.track !== 'instrumental') &&
            <label className="overdub"><input type="checkbox" checked={overdub} disabled={recording || !!busy}
              onChange={event => setOverdub(event.target.checked)}/> Hear other vocals while recording
            </label>}
          <div className="capture-copy"><div className="capture-mark"><Mic size={23}/></div><div><h2>{recording ? `Recording ${captureLabel} · ${clock(elapsed)}` : captureLabel || 'Record your vocals'}</h2><p>{recording ? 'Tap Stop to save your take.' : captureTrack ? 'Record or upload audio to this track.' : 'Add a vocal track to start recording.'}</p></div></div>
          <div className="capture-buttons">
            {captureTrack ? <>
              <button className={`record-button ${recording ? 'is-recording' : ''}`} disabled={!ready || !!busy || !!retry} onClick={() => void record()}>{recording ? <Square size={14} fill="currentColor"/> : <span className="record-dot"/>}{recording ? 'Stop recording' : 'Record'}</button>
              <button className="subtle-button" disabled={!ready || recording || !!busy} onClick={() => chooseVocalFile(captureTrack)}><Upload size={16}/> Upload</button>
            </> : <button className="record-button" disabled={!ready || !!busy || recording} onClick={() => setDrawer('tracks')}><Plus size={16}/> Add vocal track</button>}
          </div>
          {hasVocals && <button className="producer-jump" onClick={() => document.getElementById('producer')?.scrollIntoView({behavior:'smooth',block:'start'})}><Sparkles size={14}/> Producer</button>}

          <input ref={vocalFile} type="file" hidden accept="audio/*,.m4a,.wav,.mp3,.webm,.flac,.ogg" onChange={e => {const file=e.target.files?.[0]; if (file && uploadTarget.current) void upload(uploadTarget.current,file,file.name);e.target.value=''}}/>
          <input ref={beatFile} type="file" hidden accept="audio/*,.m4a,.wav,.mp3,.webm,.flac,.ogg" onChange={e => {const file=e.target.files?.[0]; if (file) void upload('instrumental',file,file.name);e.target.value=''}}/>
        </div>

        <div className="arrangement">
          <div className="arrangement-head"><div><AudioLines size={18}/><h2>Arrangement</h2><span>{tracks.length} {tracks.length === 1 ? 'track' : 'tracks'}</span></div><div className="arrangement-actions">
            <button disabled={!ready || recording || !!busy} className="beat-button" onClick={() => beatFile.current?.click()}><Upload size={15}/> Import beat</button>
            <button disabled={!ready || recording || !!busy} className="beat-button" onClick={() => setDrawer('tracks')}><Plus size={16}/> Add track</button>
            <button disabled={recording || !!busy} className="icon-button settings-button" aria-label="Recording settings" onClick={() => {setLatencyDraft(String(latency));setDrawer('settings')}}><SlidersHorizontal size={16}/></button>
          </div></div>
          <div className="transport">
            <div className="play-controls"><button className="icon-button rewind" aria-label="Return to start" onClick={() => seek(0)} disabled={recording || !!busy}><RotateCcw size={15}/></button>
            <button className="play" aria-label={playing || startingPreview ? 'Pause' : 'Play'} disabled={!canPlay || recording || !!busy} onClick={() => void play()}>{playing || startingPreview ? <Pause size={17} fill="currentColor"/> : <Play size={16} fill="currentColor"/>}</button>
            <span className="time">{clock(position)}<small>.{String(Math.floor(position*100)%100).padStart(2,'0')}</small> <i>/ {clock(total)}</i></span></div>
            <div className="ab-control"  aria-label="Compare playback">
              <button className={mode==='Original' ? 'chosen' : ''} onClick={() => selectMode('Original')} disabled={recording || !!busy}>Arrangement</button>
              {active && !project?.mix_stale && <button className={mixerMode ? 'chosen' : ''} onClick={() => selectMode('Mixer')} disabled={recording || !!busy}>Mixer</button>}
              <button className={mode==='Produced' ? 'chosen' : ''} onClick={() => selectMode('Produced')} disabled={!active || recording || !!busy}>Produced</button>
            </div>
          </div>
          {mode === 'Track' && <div className="audition">Listening to {tracks.find(t=>t[0]===selected)?.[1]} only
            <button className="beat-button" onClick={() => selectMode('Original')} disabled={recording || !!busy}>Full arrangement</button></div>}
          <div className="scrub-bar"><input type="range" aria-label="Playhead position" min="0" max={timelineDuration} step="0.01" value={Math.min(position,timelineDuration)} disabled={recording || !!busy} onChange={event => seek(Number(event.target.value))}/></div>
          <div className="timeline" aria-label="Track timeline">
            <div className="track-labels">
              <div className="ruler-label">TRACKS</div>
              {tracks.map(([id,label,color,Icon]) => {
                const channel = channels.find(c=>c.track===id)!
                return <div key={id} className={`track-label ${selected===id ? 'selected' : ''}`} style={{'--track':color} as React.CSSProperties}>
                  <button className="track-select" disabled={recording || !!busy} aria-label={media[id] ? `Select ${label} for playback` : label} onClick={() => chooseLane(id)}><span className="track-icon"><Icon size={15}/></span><span>{label}<small>{id === 'instrumental' ? 'BEAT' : id === 'lead' || id.startsWith('vocal-') ? 'VOCAL' : 'LAYER'}</small></span></button>
                  <div className="channel-buttons"><button aria-label={`Mute ${label}`} aria-pressed={channel.mute} disabled={!media[id] || !!busy || recording} onClick={() => changeChannel(id,{mute:!channel.mute})}>M</button><button aria-label={`Solo ${label}`} aria-pressed={channel.solo} disabled={!media[id] || !!busy || recording} onClick={() => changeChannel(id,{solo:!channel.solo})}>S</button></div>
                </div>
              })}
            </div>
            <div className="timeline-scroll" ref={timelineScroll}>
              <div className="timeline-content" style={{width:`${zoom*100}%`}}>
                <div className="ruler" onPointerDown={event => {
                  if (recording || busy || event.button !== 0) return
                  scrubPointer.current = event.pointerId
                  event.currentTarget.setPointerCapture(event.pointerId)
                  scrub(event)
                }} onPointerMove={event => { if (scrubPointer.current === event.pointerId) scrub(event) }}
                  onLostPointerCapture={() => { scrubPointer.current = null }}>{Array.from({length:6},(_,i)=><span key={i}>{clock(timelineDuration*i/6)}</span>)}</div>
                {tracks.map(([id,label,color]) => {
                  const source = mixerMode ? project?.tracks[id] : media[id]
                  const movable = source && id === captureTrack && !mixerMode
                  const clip = movable && dragStart !== null ? {...source,offset:dragStart} : source
                  return <div className={`track-lane ${selected===id ? 'lane-selected' : ''}`} key={id}>
                    {movable && !recording && !busy && <button className="move-handle" aria-label="Drag vocal to move"
                      style={{left:Math.max(0,clip?.offset ?? 0)/timelineDuration*100+'%'}}
                      onPointerDown={event => {
                        if (event.button !== 0) return
                        stopPlayback()
                        event.currentTarget.setPointerCapture(event.pointerId)
                        const scale = timelineDuration / event.currentTarget.parentElement!.getBoundingClientRect().width
                        dragOrigin.current = {x:event.clientX,seconds:source.offset ?? 0,scale}
                        setDragStart(source.offset ?? 0)
                      }}
                      onPointerMove={event => {
                        if (!event.currentTarget.hasPointerCapture(event.pointerId)) return
                        const {x,seconds,scale} = dragOrigin.current
                        setDragStart(Math.min(600,Math.max(-2,.01-source.duration,seconds+(event.clientX-x)*scale)))
                      }}
                      onPointerUp={() => {
                        if (dragStart !== null && dragStart !== (source.offset ?? 0)) editTake(source, dragStart)
                        setDragStart(null)
                      }}
                      onLostPointerCapture={() => setDragStart(null)}
                      onClick={event => { if (event.detail === 0) editTake(source,position) }}>↔</button>}
                    {recording && id === captureTrack && <div className="live-region" style={{
                      left:recordingStart.current/timelineDuration*100+'%',
                      width:Math.max(0,position-recordingStart.current)/timelineDuration*100+'%',
                    }}/>}
                    {clip ? <button className="clip" disabled={recording || !!busy} style={{marginLeft:`${Math.max(0,clip.offset || 0)/timelineDuration*100}%`,width:`${Math.min(100, (clip.duration+Math.min(0,clip.offset || 0))/timelineDuration*100)}%`, '--track':color} as React.CSSProperties} onClick={() => chooseLane(id)} aria-label={`Select ${label} clip`}><span>{clip.name || label}</span><Wave peaks={clip.peaks} color={color}/></button>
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
            <input id="gain" aria-label="Selected track volume" type="range" min="0" max="2" step=".01" value={selectedGain} disabled={!media[selected] || !!busy || recording} onChange={e => changeChannel(selected,{gain:Number(e.target.value)})}/>
            <span>{Math.round((selectedGain)*100)}%</span>
            {dirty && !project?.mix_stale && <button className="apply-mix" disabled={recording || !!busy} onClick={() => void mix()}>Apply mix</button>}</div>
            <div className="zoom"><button className="icon-button" aria-label="Zoom out" disabled={zoom<=1} onClick={() => setZoom(Math.max(1,zoom/2))}><ChevronLeft size={15}/></button><span>{zoom*100}%</span><button className="icon-button" aria-label="Zoom in" disabled={zoom>=12} onClick={() => setZoom(Math.min(12,zoom*2))}><ChevronRight size={15}/></button></div>
          </div>
          {captureTrack && selectedSource && <div className="clip-nudge" role="group" aria-label="Nudge clip">
            {takes.length > 1 && <select aria-label="Active take" value={selectedSource.url} disabled={!!busy || recording}
              onChange={e => editTake(takes.find(t => t.url === e.target.value)!)}>
              {takes.map((take,i) => <option key={take.url} value={take.url}>Take {i+1} · {clock(take.duration)}</option>)}
            </select>}
            <button className="beat-button" disabled={!!busy || recording || position > 600} onClick={() => editTake(selectedSource,position)}>Move to cursor</button>
            {lastMove?.url === selectedSource.url && <button className="beat-button" disabled={recording || !!busy}
              onClick={() => editTake(selectedSource,lastMove.offset,true)}>Undo move</button>}
            <output aria-label="Clip start offset">{Math.round((dragStart ?? selectedSource.offset ?? 0) * 1000)} ms</output>
            <button className="beat-button" aria-label="Nudge clip earlier by 10 ms" disabled={!!busy || recording} onClick={() => void nudgeClip(-10)}>−10 ms</button>
            <button className="beat-button" aria-label="Nudge clip later by 10 ms" disabled={!!busy || recording} onClick={() => void nudgeClip(10)}>+10 ms</button>
          </div>}
        </div>
        {selectedSource?.raw_url && <div className="take-options">
          <button className="beat-button" disabled={recording || !!busy} aria-pressed={mode === 'Track' && rawTrack === selected} onClick={() => {
            selectMode('Track'); setRawTrack(selected)
          }}>Raw</button>
          <button className="beat-button" disabled={recording || !!busy} aria-pressed={mode === 'Track' && rawTrack !== selected} onClick={() => {
            selectMode('Track'); setRawTrack(null)
          }}>Cleaned</button>
          {selectedSource.sync?.method === 'measured' && <>
            <span>Synced from beat</span>
            {selectedSource.sync.correction_ms != null && <button className="beat-button" disabled={recording || !!busy || calibratedTake === selectedSource.url}
              onClick={() => {
                saveLatency(latency + (selectedSource.sync?.correction_ms ?? 0))
                setCalibratedTake(selectedSource.url)
                setRecordingNotice('Measured correction added to recording latency.')
              }}>Apply speaker-measured {Math.round(selectedSource.sync.correction_ms)} ms to latency</button>}
          </>}
        </div>}
        {project?.mix_stale && <p className="produce-note">Export uses your last mix. Produce again to include arrangement changes.</p>}
        <audio ref={audio} src={current?.url} preload="metadata" onTimeUpdate={e => {
          if (!multitrack && !e.currentTarget.paused && !recording) setPosition(e.currentTarget.currentTime + (current?.offset || 0))
        }} onPlay={() => {if (!multitrack) setPlaying(true)}} onPause={() => {if (!multitrack) setPlaying(false)}} onEnded={() => {if (!multitrack) setPlaying(false)}}/>
      </section>

      <aside className="producer" id="producer">
        <div className="producer-title"><div className="producer-icon"><Sparkles size={21}/></div><div><h2>AI Producer</h2><p>Production controls</p></div></div>
        <div className="producer-body">
          <h3>Production style</h3>
          <div className="style-grid">{styles.map(([label,description,Icon]) => <button key={label} className={style===label ? 'style-selected' : ''} aria-pressed={style===label} onClick={() => setStyle(label)} disabled={!!busy}><Icon size={17}/><strong>{label}</strong><span>{description}</span></button>)}</div>
          <div className="section-rule"/>
          <label className="prompt-label" htmlFor="producer-prompt"><WandSparkles size={16}/> Producer instructions</label>
          <textarea id="producer-prompt" maxLength={800} value={prompt} onChange={e => setPrompt(e.target.value)} placeholder="Try “brighter,” “darker,” “warmer,” “more reverb,” “dry,” or “drop the beat at 0:30.”" disabled={!!busy}/>
          <details className="producer-options"><summary>Reference & accompaniment</summary>
            <button className="subtle-button" disabled={!ready || !!busy || recording} onClick={() => referenceFile.current?.click()}><Upload size={14}/> {project?.sources.reference ? 'Replace reference' : 'Import reference'}</button>
            <input ref={referenceFile} type="file" hidden aria-label="Authorized reference recording" accept="audio/*,.m4a,.wav,.mp3,.flac" onChange={e => {const file=e.target.files?.[0]; if (file) void upload('reference',file,file.name); e.target.value=''}}/>
            <p>{project?.sources.reference ? project.sources.reference.name : 'Choose audio you have permission to use. The master will use its measured loudness as a guide.'}</p>
            {available && <button className="subtle-button" disabled={!ready || !!busy || recording} onClick={() => void generate()}><Music2 size={14}/> Generate instrumental</button>}
          </details>
          <details className="producer-options"><summary>Generated vocal layers</summary>
            <fieldset className="layer-options" disabled={!hasVocals || !!busy || recording}>
              <legend>Layers to add</legend>
              {layerOptions.map(([id, label]) => <label key={id}>
                <input type="checkbox" checked={generatedLayers.includes(id)} onChange={event => {
                  const checked = event.target.checked
                  setGeneratedLayers(previous => checked ? [...previous, id] : previous.filter(item => item !== id))
                }}/>{label}
              </label>)}
              {!!generatedLayers.length && <label className="layer-source">Source vocal
                <select value={project?.sources[layerSource] ? layerSource : ''} onChange={event => setLayerSource(event.target.value)}>
                  <option value="">First recorded vocal</option>
                  {tracks.filter(([id]) => id !== 'instrumental' && project?.sources[id]).map(([id, label]) =>
                    <option key={id} value={id}>{label}</option>)}
                </select>
              </label>}
            </fieldset>
          </details>
          <button className="produce-button" disabled={!hasVocals || !!busy || recording} onClick={() => void produce()}><Sparkles size={18}/> Produce My Song</button>
          {project && active && <div className="approval-action">
            {approvedStyle === active.style ? <span role="status">{approvedStyle} is your default style.</span>
              : <button className="subtle-button" disabled={!!busy || recording} onClick={() => void task('Saving your preference…', async () => {
                const result = await api<{style: Style}>(`/projects/${project.id}/versions/${active.id}/approve`, 'POST')
                setApprovedStyle(result.style)
              })}>Use this style in new projects</button>}
          </div>}
          {active?.quality && <p className="master-measurement">
            {active.quality.integrated_lufs === null ? 'Master loudness below measurement range'
              : `${active.quality.integrated_lufs.toFixed(1)} LUFS · ${active.quality.true_peak_dbtp?.toFixed(1) ?? '—'} dBTP`}
          </p>}
          <p className="produce-note"><Headphones size={13}/>{hasVocals ? 'Your original takes are preserved.' : 'Record or upload a vocal to get started.'}</p>
        </div>
        <section className="versions"><h3><Clock3 size={16}/> Version history</h3>
          {project?.versions.length ? <ul>{[...project.versions].reverse().map((version,i)=> <li key={version.id}><button disabled={!!busy || recording || version.id === active?.id} onClick={() => void task('Restoring version…', async () => {
            sync(await api<Project>(`/projects/${project.id}/restore/${version.id}`, 'POST'))
            setMode('Produced')
            setPrompt(version.instruction)
            setGeneratedLayers(version.generated_layers ?? [])
            setLayerSource(version.layer_source ?? '')
          })}><span>{version.style} mix · v{project.versions.length-i}</span><small>{version.id===active?.id ? 'Active' : 'Restore'}</small></button></li>)}</ul> : <p>Produced mixes will appear here.</p>}
        </section>
      </aside>
      {error && <div role="alert" className="toast"><span>{error}</span><button aria-label="Dismiss error" onClick={() => setError('')}><X size={18}/></button></div>}
    </main>

    {drawer && <div className="overlay" onClick={() => setDrawer(null)}><section role="dialog" aria-modal="true" aria-label={drawerTitle || undefined} onClick={e => e.stopPropagation()}>
      <div className="dialog-head"><h2>{drawerTitle}</h2><button className="icon-button" aria-label="Close dialog" onClick={() => setDrawer(null)}><X size={20}/></button></div>
      {drawer==='settings' ? <form className="record-settings" onSubmit={event => {
        event.preventDefault()
        saveLatency(Number(latencyDraft) || 0)
        setDrawer(null)
      }}>
        <label htmlFor="latency">Latency (ms)</label>
        <input id="latency" type="text" inputMode="text" pattern="-?[0-9]+" maxLength={5} required value={latencyDraft} onChange={event => setLatencyDraft(event.target.value)}/>
        <p>Negative moves new takes earlier. Positive moves them later.</p>
        <button className="record-button" type="submit">Save settings</button>
      </form> : drawer==='tracks' ? <ul className="project-list">{trackRoles.map(label =>
        <li key={label}><button disabled={!!busy || recording} onClick={() => void addTrack(label)}><Mic size={17}/>{label}<Plus size={16}/></button></li>
      )}</ul> : drawer==='projects' ? <>
        <button className="subtle-button" disabled={!!busy || recording} onClick={() => void task('Creating project…', async () => {sync(await api<Project>('/projects','POST',{title:'Untitled Session'}));setMode('Original');setPrompt('');setDrawer(null)})}><Plus size={16}/> New project</button>
        <ul className="project-list">{projects.map(p => <li key={p.id}><button disabled={!!busy} onClick={() => {sync(p);setMode(p.active ? 'Produced' : 'Original');setPrompt(p.active?.instruction || '');setDrawer(null)}}><FileAudio size={17}/>{p.title}<ChevronRight size={16}/></button></li>)}</ul>
        {project && <button className="delete" disabled={!!busy} onClick={() => {
          if (!confirmDelete) {setConfirmDelete(true);return}
          void task('Deleting project…',async () => {
            await api(`/projects/${project.id}`,'DELETE')
            stopPlayback();setProjects(list => list.filter(p=>p.id!==project.id));setProject(null);setGeneratedLayers([]);setLayerSource('');setChannels(starterChannels());setSelected('instrumental');setPosition(0);setDirty(false);setMode('Original');setPrompt('');setDrawer(null)
          })
        }}>{confirmDelete ? `Permanently delete “${project.title}”` : 'Delete current project'}</button>}
      </> : <div className="help-copy"><p>Import a beat, add the vocal tracks you want, and drag the playhead to where you want to record. Select a vocal track before tapping Record. The beat plays while you record.</p><p>Use Arrangement to hear your takes together before producing. Select a clip to adjust it. Tap S to solo it. Mixer previews produced tracks before you apply the mix. Mute, solo, and volume also work in the arrangement preview. Export the rendered master as WAV or MP3.</p><p>Try brighter, darker, warmer, more reverb, dry, or drop the beat at 0:30.</p></div>}
    </section></div>}
  </>
}

createRoot(document.getElementById('root')!).render(<App/>)
