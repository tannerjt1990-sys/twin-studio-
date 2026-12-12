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

## Change log

| Date | Change | Agreed by |
|---|---|---|
| 2026-12-11 | Initial contract | Claude (proposed), Codex (pending) |
| 2026-12-11 | `latency_hint_ms` replaced by `correction_ms`; produced vocal gains from stem loudness | Claude (proposed), Codex (pending) |
