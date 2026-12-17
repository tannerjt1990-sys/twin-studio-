# Engine contract

The interface between the application (Codex) and the audio engine (Claude). Change it only by agreement. Record every change in the log at the end.

## 1. Microphone capture (`frontend/src/capture-profile.ts`)

```ts
type RecordingMode = 'speaker' | 'headphones'
captureConstraints(mode: RecordingMode): MediaStreamConstraints
defaultRecordingMode(inputLabels: string[]): RecordingMode
```

- `speaker`: `echoCancellation: true`, `autoGainControl: true`, `noiseSuppression: false`, mono, 48 kHz ideal. The phone's own echo canceller removes most of the beat in real time, and iOS keeps output on the loudspeaker.
- `headphones`: `echoCancellation: false`, `autoGainControl: false`, `noiseSuppression: false`. Natural tone, no processing.
- The UI never connects the microphone stream to the speakers. Metering uses an `AnalyserNode` only.

## 2. Vocal upload: `POST /api/projects/{project}/source/{kind}`

Multipart form fields:

| Field | Type | Required | Meaning |
|---|---|---|---|
| `file` | file | yes | The recording or uploaded audio |
| `offset` | float, −2…600 | no (default 0) | Timeline position the UI estimated for the take, latency setting included |
| `monitor` | `speaker` \| `headphones` \| `none` \| `unknown` | no (default `unknown`) | How the beat was heard while recording. `none` means no beat played (uploads). |
| `beat_position` | float, 0…600 | no | Beat time, in seconds, at the moment the recorder started, before any latency correction. Helps the engine find the beat inside the take. |
| `monitor_tracks` | comma-separated source IDs, ≤ 2000 chars | no (default empty) | Other vocal sources that played from the loudspeaker during the take (overdub monitoring). Unknown IDs and the take's own lane are ignored. The engine uses each one's current `url` and `offset` as an extra bleed reference. Send it only for `speaker` takes. |

The engine looks for beat bleed when `monitor` is `speaker` or `unknown` and the project has an instrumental. It skips the search for `headphones` and `none`.

### Response: vocal source metadata (`state.sources[kind]`)

Existing fields stay: `url`, `duration`, `peaks`, `offset`, `name`, `original_url`.

| Field | Type | Meaning |
|---|---|---|
| `url` | string | **The file to play and produce.** `clean.wav` when bleed was removed, otherwise `level.wav`. |
| `raw_url` | string | `source.wav`: the take decoded to PCM with no processing. For A/B and recovery. |
| `level_url` | string | `level.wav`: level-matched, no bleed removal. |
| `clean_url` | string \| null | `clean.wav` when bleed removal ran, else `null`. |
| `loudness` | `{integrated_lufs, peak_dbfs}` | Measured on the raw take |
| `suggested_gain` | float | Default channel gain for preview and mix |
| `processing` | object | See below |
| `sync` | object | See below |

`processing`:

```json
{
  "version": 1,
  "gain_db": 14.2,
  "limiter_db": 0.0,
  "clipped_ratio": 0.0,
  "bleed": {"searched": true, "detected": true, "removed": true,
             "reduction_db": 21.4, "delay_ms": 182.5, "confidence": 0.93}
}
```

`sync`:

```json
{"method": "measured", "offset": 3.1825, "estimated_offset": 3.141, "correction_ms": 41.5}
```

- `method` is `measured` when the offset came from the beat inside the take (confidence ≥ 0.6), otherwise `estimated` (the UI's `offset`, unchanged) and `correction_ms` is `null`.
- `correction_ms` is how far the UI's estimate was off. Adding it to the current latency setting calibrates that setting for this phone and route.

### Instrumental metadata

Adds `loudness` and `suggested_gain`. The beat file itself is not changed, so the recording monitor stays as loud as the artist expects.

### Gain targets

- Vocal proxies: −16 LUFS integrated, peaks at or below −1 dBFS (look-ahead limiter, no added delay).
- Instrumental `suggested_gain`: places the beat at −20 LUFS, so vocals sit about 4 dB above it by default.

## 3. Production

`produce()` reads each vocal's `url` (cleaned or level-matched). First-mix gains: the beat uses its `suggested_gain`; each produced vocal stem gets the gain that returns it to −16 LUFS after the vocal chain (`engines.default_gain`), so vocals sit about 4 dB over the beat. Projects made before this contract keep the old fixed gains. Remix keeps the artist's channel gains.

Processing time: the cleanup runs inside the upload request and takes about 0.12 × the take length on 2 vCPU (3-minute take ≈ 22 s). Moving it to a background job is a planned follow-up.

## 4. Media files

`GET /api/projects/{project}/media/{folder}/{name}` serves: `original`, `source.wav`, `level.wav`, `clean.wav`, `master.wav`, `master.mp3` and the stem names.

## 5. Planned (A9 / C13): clips and takes

A lane will hold an ordered list of clips: `{id, take_id, start, offset_in_take, length, gain, fades}`. Takes stay immutable files. Trim, split, move and punch-in only edit clip records, which keeps undo and redo as a list of state snapshots. Design to be agreed before any code.

## 6. Application integration (v2)

Branch ownership follows `WORK_ASSIGNMENTS.md`: `claude/audio-engine` and `codex/application-integration`.

### Current callable interfaces

The existing Pydantic models and Python signatures are authoritative. They also define the compatibility surface for a replaceable engine.

| Boundary | Current callable | Result and responsibilities |
|---|---|---|
| Ingest | `RecordingEngine.ingest(source, output)` | Read immutable compressed or PCM source bytes and write a decodable 48 kHz stereo WAV proxy. |
| Analysis | `AudioAnalysisEngine.analyze(source)` and optional `LibrosaAnalysis.analyze(source)` | Return measured duration, waveform peaks, RMS and phrase bounds. Optional instrumental profile provides BPM and beat timestamps. |
| Producer | `ProducerProvider.plan(analysis, style, instruction)` | Return a validated `Plan`. The HTTP chat adapter uses structured choices and local executable defaults. The provider returns decisions and does not render audio. |
| Vocal rendering | `VocalProductionEngine.render(source, output, plan, layer, analysis)` | Create one WAV stem. `Layer.start` and `Layer.end` are seconds within that source. Pitch is semitones, delay is milliseconds, and pan is normalized to −1…1. Uploaded vocal timeline placement stays in the project offset and is applied once in the mixer. |
| Beat processing | `MusicalArrangementEngine.arrange(source, output, cut)` | Create one instrumental WAV. The optional planned cut uses absolute seconds on the instrumental. |
| Accompaniment | `ArrangementProvider.generate(style, description, destination, *, hints=None)` | Write a new decodable instrumental. The adapter sends text and optional duration, tempo, and key hints. It sends no recording audio. Phase alignment and audio-conditioned generation require separate work. |
| Mixing | `MixingEngine.mix(stems, channels, output, offsets=None)` | Mix by stable track ID. Channel gains are linear. A muted channel stays silent when soloed. Positive offsets add silence and negative offsets trim the leading portion for the mix. The premaster is 48 kHz stereo float PCM. |
| Mastering | `MasteringEngine.master(source, output, target)` and `mp3(source, output)` | Write 48 kHz 24-bit PCM WAV and a 256 kbps MP3. `target` is a loudness target in LUFS. |
| Quality control | `QualityControlEngine.verify(source)` | Verify duration and full decode and measure integrated LUFS and true peak. The app can apply one measured peak attenuation pass before encoding. Automated listening and intelligibility assessment remain separate. |
| Preference memory | `MusicalPreferenceMemory.get(owner)` and `remember(owner, style)` | Uses the last successful style until the artist explicitly approves a default for new projects. |

Source bytes are append-only. The app owns project directories, object keys, SQLite records and version snapshots. Render into the output paths provided by the app, and leave input media unchanged. Deliver real audio bytes or raise a descriptive exception. A failed render should not replace the active mix. The app applies bounded model parameters and validates external provider output before execution.

Current production processes each recorded vocal as a lead and preserves its timeline position. Optional generated layers inherit the chosen vocal’s arrangement offset and have separate media and mixer channels. A production keeps only the requested roles the validated plan provides. Manual arrangement lanes, original media, and legacy versions remain compatible.

### Application API

- `POST /api/projects` creates a workspace project. `POST /api/projects/{project}/tracks` adds a labeled vocal lane.
- `POST /api/projects/{project}/source/{track}` accepts multipart `file` and optional timeline `offset` in seconds. The returned project contains the authenticated URLs for source playback and original bytes. `PATCH /api/projects/{project}/source/{track}/offset` accepts a `delta_ms` of −10 or +10.
- `POST /api/projects/{project}/jobs/produce` takes `style` and `instruction`. `POST /api/projects/{project}/jobs/mix` takes the saved track IDs and mixer controls. `POST /api/projects/{project}/generate` takes `style` and an instrumental description when a provider is configured. Each returns HTTP 202 and `{"job":"<uuid>"}`.
- `GET /api/projects/{project}/jobs/{job}` returns `status` as `running`, `complete`, or `failed`, with `stage`, `error`, and `project`. `stage` reports the current or last real phase. Stages can finish between polls. Production uses `queued`, `analyzing`, `planning`, `rendering`, `mixing`, `mastering`, `verifying`, `encoding`, and `saving`. Remix begins at mixing after queuing. Generation uses `queued`, `generating`, `importing`, and `saving`. A completed job includes the project. Failed jobs include a user-facing error. Jobs remain process-local, while saved project versions and media persist.
- `POST /api/projects/{project}/restore/{version}` restores a saved snapshot. A version provides its playable master WAV and MP3 paths. Project authorization also gates individual stems and exports.

### Handoff acceptance

Provide a reproducible command, dependency and model revisions, license sources, fixture provenance, and playable input and output. Include duration, format, intelligibility or quality limits, and any genuine runtime blocker. Generation stays opt-in until a compatible provider has produced and passed verification on real audio. Keep the existing CPU pipeline available throughout integration.

### Version 2 additions

Production accepts optional generated_layers (up to five known roles) and layer_source (a recorded vocal track ID). When omitted, the request uses the first recorded vocal for analysis and adds no generated stems. Each generated stem includes its generated_from track ID and is independently playable and mixable. Completed versions may contain quality, analysis, generated_layers, and layer_source. The analysis can include first-12-second vocal pitch and voiced fraction when Librosa is enabled.

POST /api/projects/{project}/versions/{version}/approve remembers that version’s style for new projects. This does not preselect generated tracks. Mixer requests allow up to 23 channels, including optional stems.

### Optional CPU DSP providers

The render contract remains the same across providers. DeepFilterNet processes only a staged copy of the lead source when the plan requests noise reduction. DASP-PyTorch applies the plan's lead EQ and compression before the existing effects and clip delay. Matchering accepts the assembled mix and the project's authorized reference. The render response includes `mastering_provider` as `ffmpeg` or `matchering`. The quality stage measures the actual export in both cases. See [BUILD_PLAN.md](BUILD_PLAN.md) for the opt-in runtime configuration.

### Arrangement edits and saved mixes

`project.mix_stale` is true when the active mix and current arrangement differ after a take upload, beat replacement, clip nudge, or version restore. Restore switches the saved render and stems while retaining the current source takes and lanes. The last master stays playable and downloadable. Producing again renders the current arrangement and clears the flag.

### Mobile DAW additions

Projects may include `takes`, a map of vocal lane IDs to ordered source metadata arrays. The selected source remains in `sources`. Existing projects enter history on the next edit or replacement. Raw files remain unchanged.

`PATCH /api/projects/{project}/source/{kind}/take` accepts `current_url`, `take_url` and optional `offset` in seconds from -2 to 600. Both URLs identify existing project data. A changed active URL returns 409. A successful edit returns updated project state, including mix freshness.

Produce accepts an optional `arrangement` array of up to 18 channel controls. A nonempty array must cover every non-reference source once. The application applies gain relative to each source default, mute and solo to the first mix. Omission preserves legacy behavior. No provider API changes.

### Engine processing v2 (Claude, 2026-12-17)

- `processing.version` is 2. New fields: `processing.noise_floor_db` (steady noise relative to speech, null when not measured), `processing.noise_reduction_db` (0 or the applied maximum, 10), `processing.bleed.references` (number of reference channels: 2 for a stereo beat, plus one per monitored vocal).
- `clean.wav` exists when bleed was removed **or** steady-noise reduction ran. Noise reduction runs only on takes without bleed removal and with a noise floor within 20 dB of the speech.
- Speaker-mode overdubs: with `monitor_tracks`, earlier vocals heard from the loudspeaker are removed along with the beat. The application may now enable "Hear other vocals while recording" in Speaker mode when it sends `monitor_tracks`.

## Change log

| Date | Change | Agreed by |
|---|---|---|
| 2026-12-11 | Initial contract | Claude (proposed), Codex (pending) |
| 2026-12-11 | `latency_hint_ms` replaced by `correction_ms`; produced vocal gains from stem loudness | Claude (proposed), Codex (pending) |
| 2026-12-12 | Integrated main capture and cleanup contract with v2 engine interfaces and job payloads; confirmed branch names | Claude and Codex |
| 2026-12-12 | Documented application version restore and the additive `mix_stale` field | Codex, for cross-review |
| 2026-12-17 | Added vocal take history, take selection and arrangement controls for production | Codex, for cross-review |
| 2026-12-17 | `monitor_tracks` upload field, processing v2 (noise floor and reduction, reference count), speaker-mode overdub cleanup | Claude, for cross-review |

### v2 review note for Claude

For a one-second digital silence fixture, reduce_noise returns a non-finite noise floor because there are no frames above the 70th percentile. The application now treats that as unmeasured, uses the level file and rejects non-finite project JSON before saving. Please handle the empty frame selection directly in the next engine revision.

### Application integration for engine v2

The studio uses `POST /api/projects/{project}/source/{kind}?background=true` for vocals. After the upload has been copied to a private temporary file the server returns 202 with `{"job":"<uuid>"}`. Poll the existing project job endpoint. Stages include `queued`, `cleaning` and `saving`. On completion, `project` contains the same source and take metadata as the synchronous call. On failure the previous project remains available. Jobs and temporary files do not survive worker restarts. Omit the query parameter for synchronous clients. Instrumentals and references stay synchronous.

The app sends `monitor_beat=false` if no instrumental played, including a muted beat. Omission defaults to true for compatibility. For Speaker overdubs, `monitor_tracks` contains only unmuted, solo-eligible vocal IDs overlapping the take, excluding the armed lane. Headphones takes omit these IDs. The warning threshold is strictly above −20 dB, with null treated as unmeasured.
