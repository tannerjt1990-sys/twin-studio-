# TWNN Studio engine contract

Version 2 extends the integration baseline from `main` at `b971ce7`. Changes to signatures, job payloads, persisted project fields, or media formats go through a contract review before either branch depends on them.

## Ownership and branches

| Owner | Branch | Scope |
|---|---|---|
| Codex | `codex/application-integration` | `frontend/`, FastAPI routes and orchestration in `backend/app.py`, recording ingest integration, persistence, storage, tests and deployment |
| Claude | `claude/audio-engines` | Analysis, production planning, vocal processing, accompaniment, mixing, mastering and evaluation. The existing CPU and model adapters are the starting point in `backend/engines.py`, `backend/music_analysis.py`, and `backend/providers.py`. |

Branch from the reviewed shared baseline. If an engine needs a new application field or hook, propose the contract change first and let the owner of the calling code wire it in. Keep fixtures synthetic or appropriately licensed. Keep inference services optional and their addresses and credentials in the server environment.

## Current callable interfaces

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

## Application API

- `POST /api/projects` creates a workspace project. `POST /api/projects/{project}/tracks` adds a labeled vocal lane.
- `POST /api/projects/{project}/source/{track}` accepts multipart `file` and optional timeline `offset` in seconds. The returned project contains the authenticated URLs for source playback and original bytes. `PATCH /api/projects/{project}/source/{track}/offset` accepts a `delta_ms` of −10 or +10.
- `POST /api/projects/{project}/jobs/produce` takes `style` and `instruction`. `POST /api/projects/{project}/jobs/mix` takes the saved track IDs and mixer controls. `POST /api/projects/{project}/generate` takes `style` and an instrumental description when a provider is configured. Each returns HTTP 202 and `{"job":"<uuid>"}`.
- `GET /api/projects/{project}/jobs/{job}` returns `status` as `running`, `complete`, or `failed`, with `stage`, `error`, and `project`. `stage` reports the current or last real phase. Stages can finish between polls. Production uses `queued`, `analyzing`, `planning`, `rendering`, `mixing`, `mastering`, `verifying`, `encoding`, and `saving`. Remix begins at mixing after queuing. Generation uses `queued`, `generating`, `importing`, and `saving`. A completed job includes the project. Failed jobs include a user-facing error. Jobs remain process-local, while saved project versions and media persist.
- `POST /api/projects/{project}/restore/{version}` restores a saved snapshot. A version provides its playable master WAV and MP3 paths. Project authorization also gates individual stems and exports.

## Handoff acceptance

Provide a reproducible command, dependency and model revisions, license sources, fixture provenance, and playable input and output. Include duration, format, intelligibility or quality limits, and any genuine runtime blocker. Generation stays opt-in until a compatible provider has produced and passed verification on real audio. Keep the existing CPU pipeline available throughout integration.

## Version 2 additions

Production accepts optional generated_layers (up to five known roles) and layer_source (a recorded vocal track ID). When omitted, the request uses the first recorded vocal for analysis and adds no generated stems. Each generated stem includes its generated_from track ID and is independently playable and mixable. Completed versions may contain quality, analysis, generated_layers, and layer_source. The analysis can include first-12-second vocal pitch and voiced fraction when Librosa is enabled.

POST /api/projects/{project}/versions/{version}/approve remembers that version’s style for new projects. This does not preselect generated tracks. Mixer requests allow up to 23 channels, including optional stems.

## Optional CPU DSP providers

The render contract remains the same across providers. DeepFilterNet processes only a staged copy of the lead source when the plan requests noise reduction. DASP-PyTorch applies the plan's lead EQ and compression before the existing effects and clip delay. Matchering accepts the assembled mix and the project's authorized reference. The render response includes `mastering_provider` as `ffmpeg` or `matchering`. The quality stage measures the actual export in both cases. See [BUILD_PLAN.md](BUILD_PLAN.md) for the opt-in runtime configuration.
