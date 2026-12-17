# TWNN Studio build plan

| Day | Dependency order | Current delivery |
|---|---|---|
| 1 | Private project storage, capture, ingest, playback | SQLite projects, immutable uploads, microphone and file ingest, audio playback and waveforms |
| 2 | CPU audio processing | FFmpeg and Rubber Band stems with validated track bounds, EQ, compression, delay, pitching and panning |
| 3 | Mix, master, verify and export | Volume, mute and solo, reference loudness, decode validation, WAV and MP3 |
| 4 | Analysis and executable production decisions | Phrase detection, duration, level and waveform analysis, optional beat tracking, local instruction parser, optional chat model adapter |
| 5 | Vocal layers, arrangement and automation | Opt-in highs, lows, doubles, harmonies, and ad-libs from the selected take. Independent mixer channels and saved versions. |
| 6 | ACE-Step and music LM | Optional accompaniment adapter. Run Base and a verified music LM on an owner-authorized model host before accepting outputs |
| 7 | End-to-end release | Railway Free deployment, Docker build and desktop browser automation at a mobile viewport. Physical iPhone Safari sign-off is pending. |

## Engine boundaries

| Engine | Implementation | Input and output |
|---|---|---|
| Recording | Browser MediaRecorder, FFmpeg ingest | Microphone container or upload → preserved bytes and playable PCM proxy |
| Analysis | CPU waveform and level analysis, optional Librosa | PCM → peak envelope, level, duration, vocal activity and instrumental tempo |
| Executive Producer | Local rules or configurable OpenAI-compatible endpoint | Analysis, style and artist instruction → validated production plan |
| Arrangement | CPU beat processing and optional ACE-Step adapter | Imported or generated instrumental → instrumental stem, timed cut |
| Vocal Production | FFmpeg and Rubber Band | Original vocal and plan → separate processed stems |
| Mixing | FFmpeg | Stems and channel settings → floating-point premaster |
| Mastering | FFmpeg | Premaster and optional loudness reference → 24-bit WAV and MP3 |
| Quality Control | FFprobe and FFmpeg | Master → duration and complete decode check |
| Musical Preference Memory | SQLite | Browser workspace → most recent successful style |

## Run the studio

```sh
docker compose up --build
```

Compose binds the studio to loopback. For remote use, put it behind an authenticated HTTPS reverse proxy and set `TWNN_SECURE_COOKIE=1` in the Compose environment. The managed Cloud preview uses the owner’s authenticated preview portal. Run a single application process with a persistent data volume. The app uses SQLite, process-local jobs and locks, and a private browser session cookie. Use the same browser profile to reopen projects. Deleting a project removes source files, generated stems, masters and project history from the live volume. Manage infrastructure backups separately.

To run without Docker:

```sh
python -m venv .venv
.venv/bin/pip install -r requirements.lock
npm --prefix frontend ci
npm --prefix frontend run build
.venv/bin/uvicorn backend.app:app --host 0.0.0.0 --port 3000
```

Use an FFmpeg build with FFprobe, libmp3lame and the Rubber Band filter. The app accepts takes up to 10 minutes and 100 MB.

## Enable optional providers

| Environment variables | Service |
|---|---|
| `TWNN_PRODUCER_URL`, `TWNN_PRODUCER_MODEL`, optional `TWNN_PRODUCER_TOKEN` | Owner-hosted OpenAI-compatible chat server, URL ending in `/v1`. The Qwen3-0.6B Q8 checkpoint ran with llama.cpp b7100. The server receives level and phrase metadata plus the artist’s instructions. An empty instruction uses the selected preset’s local production plan. |
| `TWNN_ACE_URL`, `TWNN_ACE_MODEL`, optional `TWNN_ACE_LM` and `TWNN_ACE_TOKEN` | Owner-hosted ACE-Step v1.5 HTTP service. Set the available Base model and music LM identifiers from the server. The adapter sends the accompaniment description and style. |

Set `TWNN_MUSICAL_ANALYSIS=1` with Compose to install and enable optional Librosa tempo detection for imported instrumentals. For a host installation, first run `.venv/bin/pip install -r requirements-music.lock`. The estimated tempo sets delay subdivisions when a beat grid is detected.

The optional CPU DSP providers run in separate processes. Use absolute paths on the FastAPI host. The default Docker image continues to use FFmpeg.

- `TWNN_DEEPFILTER_BINARY` points to the executable from [DeepFilterNet v0.5.6](https://github.com/Rikorose/DeepFilterNet/releases/tag/v0.5.6). The tested Linux x86-64 musl binary has SHA-256 `70775e251eee44c0f2451a1e833326cf8bcbbe304d3e7cd12851e6fce72ef7da`. Its embedded model is used unless `TWNN_DEEPFILTER_MODEL` is set. It runs when the plan requests noise reduction.
- `TWNN_DASP_PYTHON` points to the Python executable in a separate virtual environment. Install with `pip install --extra-index-url https://download.pytorch.org/whl/cpu -r requirements-dasp.lock`. It runs lead presence EQ and compression.
- `TWNN_MATCHERING_PYTHON` points to the Python executable in a separate virtual environment. Install with `pip install -r requirements-matchering.lock`. It runs when the project has a reference the owner is authorized to use.

The CPU studio runs on its own. Generation has its own worker and imports the result as an instrumental source. The generation flow uses text conditioning. Tempo and key alignment to a freestyle require further implementation and verification.

## Release checks still required

- Complete a microphone permission, recording, playback and export pass on a physical iPhone in Safari via HTTPS.
- Run ACE-Step Base with real authorized studio material on a suitable model host. Confirm accompaniment output, alignment, processing time and artist approval by listening. Verify Qwen3 planning across the artist’s creative instructions.
- Verify musical quality on freestyle and sung material, including timing, harmonic fit, changes across sections and reference matching.
- Expand the analysis for tempo, key, and pitch tracking before enabling lead pitch correction. Evaluate the remaining production libraries against the CPU outputs where they can improve quality.

## Railway and Supabase Storage

Create a Railway service from the `twin-studio-` GitHub repository. Railway builds the checked-in Dockerfile, uses its injected `PORT` and checks `/api/health`.

- Attach one Railway volume at `/app/data`, where SQLite keeps projects and the render engine keeps its working audio. Use one replica. Set `RAILWAY_RUN_UID=0` if needed for Railway's root-owned volume.
- Set `TWNN_SECURE_COOKIE=1` and a strong `TWNN_ACCESS_PASSWORD` in Railway Variables before generating an HTTPS domain. Sign in with username `studio` and the password you set. The app requires this password in a Railway environment.
- In the selected active Supabase project, create a **private** Storage bucket for the studio. Leave object versioning off if you want deletion to remove stored copies immediately. Enable S3 compatibility and create server-side S3 access keys in Storage settings.
- Add `TWNN_STORAGE_BUCKET`, `TWNN_STORAGE_ENDPOINT`, `TWNN_STORAGE_REGION`, `TWNN_STORAGE_ACCESS_KEY_ID` and `TWNN_STORAGE_SECRET_ACCESS_KEY` to Railway Variables. Use the project’s S3 endpoint ending in `/storage/v1/s3`. Keep credentials sealed and outside Git and chat.
- Verify live storage by uploading a short test recording, producing a mix, and checking for its objects under `studio/<project-id>/` in Supabase. Delete the test project and check that the objects are removed.

The server writes original takes, stems and masters to the private bucket when configured. It serves audio through the existing project ownership checks and restores missing local audio from the bucket. The bucket is not a backup of the SQLite database. Existing local media is copied only when explicitly migrated or produced again. With no model server configured, the cloud app uses its CPU production presets.

[Railway volumes](https://docs.railway.com/volumes) · [Supabase S3 credentials](https://supabase.com/docs/guides/storage/s3/authentication)

### Bucket-scoped broker

The Commander j deployment can use the `twnn-studio-storage` Supabase Edge Function instead of sharing project-wide S3 keys with Railway. Replace the digest placeholder in the function source at deployment with the SHA-256 digest of a random 32-byte base64url token. Store the original token as a sealed `TWNN_STORAGE_BROKER_TOKEN` and the function URL as `TWNN_STORAGE_BROKER_URL` in Railway. The function accepts only that bearer token, can access only the private studio bucket and studio media paths, and returns signed URLs for direct file transfers. The raw secret belongs only in Railway's server environment. Supabase Free's file-size and storage limits apply.

## User-added arrangement tracks

Instrumental is the first lane. The artist adds vocal lanes from Verse 1, Verse 2, Verse 3, Hook, and Ad-libs. Recording uses the selected vocal lane and starts at the current playhead position. When a beat is imported, Web Audio monitors it while MediaRecorder captures the microphone. The mix uses each recording’s saved timeline position. Saved versions made before this change retain their original stems and remain available for playback or restore.


## Parallel sprint

The [shared engine contract](ENGINE_CONTRACT.md) assigns Codex the application and integration boundary and Claude the audio engines. `main` is the stable deployed line. Keep each agent’s changes on its own feature branch and agree on a contract change before either branch depends on it.

The first shared checkpoint is an automatically produced vocal-and-beat mix through the running application. The CPU render and downloadable evidence are covered in [TEST_RESULTS.md](TEST_RESULTS.md). After that, integrate richer producer controls and artist-approved layers against the contract. Keep ACE-Step deployment opt-in until an actual free inference run passes. No additional spend is authorized.


## Review candidate

The review branch includes CPU cleanup, optional Librosa pitch and key estimates, opt-in generated vocal layers, and saved loudness and true-peak measurements. An artist can approve a style as the default for new projects. The ACE-Step adapter can use available tempo, key, and target-duration hints. Phase alignment and a verified free XL Base inference run remain open. The stable Railway release is on main.

## Mobile DAW rebuild

Use the shared Web Audio clock for arrangement, overdub monitoring and stem audition. Keep rendered masters separate for comparison and export. Review take switching, clip moves, failure recovery and the mixer on the integration branch. Verify speaker and wired-headphone routing, interruptions and timing on physical iOS before declaring device acceptance.
