# TWNN Studio progress

## 2026-12-11

Implemented the CPU recording-to-export workflow and deployed it to the authenticated Cloud preview on port 3000. Audio operations run on the server. The browser uploads source audio and plays rendered outputs. Production and remix jobs run in the background while the browser polls their status.

### Verification

| Check | Result |
|---|---|
| TypeScript and Vite production build | Passed |
| Docker CPU build and smoke test | Passed image build with the Cloud CA supplied as a BuildKit secret, then passed the Chromium workflow against the running non-root container with FFmpeg 5.1.9. The optional music image imported Librosa 0.11.0. |
| Chromium, 390 × 844 viewport with touch and emulated microphone | Passed capture, beat and reference import, production, seven waveforms, before-and-after playback, mute, solo, gain, remix, WAV and MP3 downloads, session isolation, version restore, reload and deletion |
| Playwright WebKit, 390 × 844 viewport with touch | Passed the same project, mixing and export flow using a real speech upload. This used Linux WebKit. |
| Original source integrity | The original WAV downloaded after production compared byte-for-byte with its upload |
| Actual production | Real speech plus a generated click track produced seven stems and a 12.0-second master. Librosa estimated 117.5 BPM for the 120 BPM click track. The validated plan used 64 ms and 128 ms echo taps, a 1–2 second beat cut and a measured reference target of −15.94 LUFS. |
| Beat without rhythmic transients | The initial Librosa run raised a type error. Fixed the empty-beat case and passed both browser smoke runs with the same fixture. |
| Qwen3 CPU planning | Official Qwen3-0.6B Q8 ran through llama.cpp b7100. A model-generated bright, dry, lead-only plan rendered a decodable 11.0-second master from the real speech fixture. |
| Qwen3 effects-only edits | An early test dropped the preset layers when the instruction asked only for ambience and a beat cut. The planner now keeps those layers unless the instruction addresses them. Chromium and WebKit then passed the full workflow with Qwen3 enabled in the preview. |
| Export inspection | FFprobe identified a stereo 48 kHz 24-bit PCM WAV and a 256 kbps MP3. The 14-second instrumental-only mix yielded a 14.000-second WAV and a 14.040-second MP3 with encoder padding. |
| Privacy and deletion | Fresh browser sessions received HTTP 404 for another session’s export. Deleting the project removed it from the session and cleared the files from the live volume. |
| Hosted preview | FastAPI served the production build on the configured owner-only HTTP portal. Physical iPhone verification is pending. |

### Reproduce the browser smoke check

Use Playwright installed in your test environment. Pass an authorized PCM WAV for the voice. Chromium uses it as the microphone fixture. WebKit uploads it.

```sh
ffmpeg -v error -f lavfi -i 'sine=frequency=110:duration=14' -af 'volume=0.32' /tmp/twnn-test-beat.wav
node tests/mobile-smoke.cjs chromium /path/to/voice.wav /tmp/twnn-test-beat.wav
node tests/mobile-smoke.cjs webkit /path/to/voice.wav /tmp/twnn-test-beat.wav
```

Set `TWNN_TEST_URL` to test a different listening address. The script prints the directory containing the downloaded exports and a mobile screenshot.

### Outstanding

- Physical iPhone Safari permission, live microphone capture and Files export.
- ACE-Step Base inference with authorized artist audio. This Cloud machine has no available GPU or configured ACE-Step service. Imported beats and the CPU workflow are available. Qwen3 needs further testing with the artist’s material and a wider range of creative instructions.
- Lead pitch correction, key-aware harmony, accompaniment aligned to vocal timing, source separation, neural denoising and spectral reference mastering. Current harmony uses a fixed fifth and reference production matches loudness.
- Listening sign-off with actual freestyles and singing. The current tests establish signal processing and playback using public speech and generated test signals.

### Git rollback points

- `51fbb0a` — Private recording, CPU production, mix and export.
- `20e0bff` — Docker packaging, provider adapters and verified mobile browser workflows.

## Railway and Supabase deployment preparation

- Published the source and Railway configuration to the owner's GitHub repository while preserving its initial README and history.
- Built and ran the Docker image with Railway's injected-port configuration. The health check answered on the configured port, the studio rejected unauthenticated access, and a request with the studio login loaded the frontend.
- The local authenticated API accepted an upload, produced 48 kHz 24-bit PCM audio, served the master, and deleted the project.
- The storage adapter passed upload, byte-for-byte restore and project removal against Boto3 protocol stubs. Live bucket verification remains pending an active Supabase project and storage credentials.
- Live Railway deployment remains pending owner authorization and selection of the Railway project.


## Parallel sprint baseline

- Railway Free is active. The existing deployment uses the CPU pipeline and the private Commander j storage bucket. The Codex integration branch has no production deployment.
- Published [ENGINE_CONTRACT.md](ENGINE_CONTRACT.md) with the current callable interfaces, project and job payloads, branch ownership, and rules for making compatible changes.
- Production, remix, and accompaniment jobs now report the current real stage. The mobile status label follows those updates. No audio-engine implementation was replaced.
- Added a reproducible CPU render and GitHub Actions workflow for the public repository. See [TEST_RESULTS.md](TEST_RESULTS.md) for completed checks and remaining verification.


## Review candidate

- Added opt-in highs, lows, doubles, harmonies and ad-libs from a selected take. Kept manual tracks as the default.
- Added requested CPU denoising, optional Librosa pitch and key estimates, and a key-informed interval choice when the median pitch fits the estimated instrumental scale.
- Masters store measured loudness and true peak. The app can apply one bounded attenuation pass when peak headroom is insufficient.
- Explicit style approval controls the default for new projects. ACE-Step requests can carry duration, tempo and key hints without transferring source audio.
- The candidate remains on the integration branch. Actual ACE-Step XL Base inference, specialized third-party engines, and physical iPhone behavior remain open.

The CPU review candidate ran optional DeepFilterNet cleanup, DASP-PyTorch lead EQ and compression, and Matchering reference mastering in one recorded-voice production test. These providers are independently installed and enabled. The standard app still installs the FFmpeg pipeline. The ACE-Step XL Base test requires available free inference hardware.

## DAW rebuild, 2026-12-17

Rebuilt selection and playback so selecting a source keeps the arrangement audible. Added timeline zoom, draggable vocal positioning, move to cursor, undo move, per-lane take history, optional monitoring of other vocals and live stem mixing. The first render uses the arrangement controls. A failed recording upload can be retried or downloaded while the page stays open. Previously overwritten takes without metadata cannot be reconstructed. No engine changes, new production dependencies or paid services.
