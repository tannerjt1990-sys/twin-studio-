export type PreviewClip = {track: string; url: string; offset?: number}
export type PreviewChannel = {track: string; gain: number; mute: boolean; solo: boolean}
type ReadyClip = PreviewClip & {buffer: AudioBuffer}
type PlayingClip = {track: string; source: AudioBufferSourceNode; gain: GainNode}

export class StudioAudio {
  readonly context: AudioContext
  private buffers = new Map<string, Promise<AudioBuffer>>()
  private playing: PlayingClip[] = []

  constructor() {
    const Context = window.AudioContext ||
      (window as Window & {webkitAudioContext?: typeof AudioContext}).webkitAudioContext
    if (!Context) throw new Error('This browser does not support multitrack playback.')
    this.context = new Context()
  }

  resume() {
    return this.context.state === 'running' ? Promise.resolve() : this.context.resume()
  }

  decode(url: string) {
    const cached = this.buffers.get(url)
    if (cached) return cached
    const pending = fetch(url).then(response => {
      if (!response.ok) throw new Error('A track could not be loaded for playback.')
      return response.arrayBuffer()
    }).then(bytes => this.context.decodeAudioData(bytes)).catch(error => {
      this.buffers.delete(url)
      throw error
    })
    this.buffers.set(url, pending)
    return pending
  }

  async prepare(clips: PreviewClip[]): Promise<ReadyClip[]> {
    return Promise.all(clips.map(async clip => ({...clip, buffer: await this.decode(clip.url)})))
  }

  retain(urls: Iterable<string>) {
    const current = new Set(urls)
    this.buffers.forEach((_, url) => { if (!current.has(url)) this.buffers.delete(url) })
  }

  start(clips: ReadyClip[], position: number, channels: PreviewChannel[]) {
    this.stop()
    const start = this.context.currentTime + .02
    for (const clip of clips) {
      const relative = position - (clip.offset || 0)
      if (relative >= clip.buffer.duration) continue
      const gain = this.context.createGain()
      gain.gain.value = this.level(clip.track, channels)
      const source = this.context.createBufferSource()
      source.buffer = clip.buffer
      source.connect(gain).connect(this.context.destination)
      source.start(start + Math.max(0, -relative), Math.max(0, relative))
      this.playing.push({track:clip.track, source, gain})
    }
    return start
  }

  private level(track: string, channels: PreviewChannel[]) {
    const channel = channels.find(item => item.track === track)
    const solo = channels.some(item => item.solo)
    return channel?.mute || (solo && !channel?.solo) ? 0 : channel?.gain ?? 1
  }

  update(channels: PreviewChannel[]) {
    for (const {track, gain} of this.playing) {
      gain.gain.setTargetAtTime(this.level(track, channels), this.context.currentTime, .005)
    }
  }

  stop() {
    for (const {source, gain} of this.playing) {
      source.stop()
      source.disconnect()
      gain.disconnect()
    }
    this.playing = []
  }

  close() {
    this.stop()
    void this.context.close()
  }
}

// Only monitor material that is already on the timeline. Never feed the armed
// lane's old take back to the artist during a retake.
export function monitorPlan(clips: PreviewClip[], channels: PreviewChannel[], armed: string,
                            beatLevel: number | undefined, includeVocals: boolean) {
  const backing = clips.filter(clip => clip.track !== armed && (includeVocals || clip.track === 'instrumental'))
  const controls = channels.filter(channel => backing.some(clip => clip.track === channel.track))
  const solo = controls.some(channel => channel.solo)
  const audible = controls.filter(channel => !channel.mute && channel.gain > 0 && (!solo || channel.solo))
  return {
    clips: backing.filter(clip => audible.some(channel => channel.track === clip.track)),
    channels: audible.map(channel => channel.track === 'instrumental'
      ? {...channel, gain:Math.min(1, channel.gain / (beatLevel || channel.gain))}
      : channel),
  }
}
