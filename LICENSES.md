# Dependency and model review

Verified upstream repository metadata, API documentation and published model card metadata on 2026-12-11. Python versions are pinned in `requirements.lock` and `requirements-music.lock`, and frontend versions and integrity hashes are pinned in `frontend/package-lock.json`.

| Upstream | License | Integration and compatibility |
|---|---|---|
| [React](https://github.com/facebook/react), [Vite](https://github.com/vitejs/vite), [Lucide](https://github.com/lucide-icons/lucide) | MIT, MIT, ISC respectively | Browser UI, build and icons |
| [TypeScript](https://github.com/microsoft/TypeScript), [FastAPI](https://github.com/fastapi/fastapi), [Uvicorn](https://github.com/Kludex/uvicorn), [Pydantic](https://github.com/pydantic/pydantic), [SQLite](https://sqlite.org/copyright.html) | Apache-2.0, MIT, BSD-3-Clause, MIT, public domain respectively | Built and exercised on the Cloud host |
| [FFmpeg](https://ffmpeg.org/legal.html) | LGPL-2.1-or-later for the base project, GPL applies to builds using GPL parts | System executable and FFprobe. Cloud validated FFmpeg 7.1.5. The Docker smoke test used Debian Bookworm FFmpeg 5.1.9. |
| [Rubber Band](https://github.com/breakfastquay/rubberband) | GPL-2.0 or commercial license per upstream | FFmpeg `rubberband` filter. Tested formant-preserving octave and fifth shifts. |
| [ACE-Step 1.5](https://github.com/ace-step/ACE-Step-1.5/tree/ca1e85fe9430179831e6bc6be790c332190a3866) and [official API](https://github.com/ace-step/ACE-Step-1.5/blob/ca1e85fe9430179831e6bc6be790c332190a3866/docs/en/API.md) | MIT | Optional HTTP adapter. Upstream documents generation, reference conditioning and editing modes. The adapter uses instrumental text generation. Runtime validation pending. |
| [ACE-Step 1.5 Base](https://huggingface.co/ACE-Music/acestep-v15-base/tree/e432212fec32b8965a14ffa57ae653438d6abd14), [5 Hz LM 0.6B](https://huggingface.co/ACE-Music/acestep-5Hz-lm-0.6B/tree/148d8ea0225bdab342ee1ae3a354275ccd60ca80) | MIT per official cards | Public metadata and pinned model revisions verified. Weights and inference are external to the studio. |
| [ACE-Step 1.5 XL Base](https://huggingface.co/ACE-Music/acestep-v15-xl-base/tree/220c1166efbdd9583eafcb12eb160594bbfcb241) | MIT per official model card metadata | Public checkpoint inspected for the parallel sprint. Runtime compatibility, combined stack licensing and inference remain under review. |
| [DASP-PyTorch](https://github.com/csteinmetz1/dasp-pytorch/tree/c9ae0126e1c441979b93995da061503a0abdceff) | Apache-2.0 per upstream repository | DASP-PyTorch 0.0.1 verified for lead EQ and compression with PyTorch 2.7.1 CPU (BSD-3-Clause). The optional runtime is installed separately. |
| [Qwen3](https://github.com/QwenLM/Qwen3), [Qwen3-4B](https://huggingface.co/Qwen/Qwen3-4B/tree/1cfa9a7208912126459214e8b04321603b3df60c) and [Qwen3-0.6B GGUF](https://huggingface.co/Qwen/Qwen3-0.6B-GGUF/tree/23749fefcc72300e3a2ad315e1317431b06b590a) | Apache-2.0 for reviewed checkpoints | The 0.6B Q8 checkpoint was verified on CPU with the optional chat adapter. Weights and inference are external to the studio image. |
| [llama.cpp b7100](https://github.com/ggml-org/llama.cpp/releases/tag/b7100) | MIT | CPU chat server used for the Qwen3 smoke test and private Cloud preview. The binary is external to the studio image. |
| [Librosa](https://github.com/librosa/librosa) | ISC | Optional 0.11.0 CPU adapter for instrumental tempo and beat timestamps. Used to set vocal echo timing when a beat grid is detected. |
| [DeepFilterNet](https://github.com/Rikorose/DeepFilterNet) | MIT or Apache-2.0, including repository weights per README | The official v0.5.6 binary and embedded model were verified on the public spoken-voice fixture. The executable is installed separately. Freestyle listening tests remain open. |
| [Demucs](https://github.com/facebookresearch/demucs) | MIT for repository | Source separation. Archived upstream and model runtime compatibility require assessment. |
| [Pedalboard](https://github.com/spotify/pedalboard) | GPL-3.0 | Audio plugins and effects. Current processor uses FFmpeg filters and Rubber Band. |
| [Diff-MST](https://github.com/sai-soum/Diff-MST) | CC BY-NC-SA 4.0 per upstream LICENSE. Commercial use requires separate permission. | Research implementation of differentiable mixing style transfer. Weights and environment compatibility require validation. |
| [Matchering](https://github.com/sergree/matchering) | GPL-3.0 | Matchering 2.0.6 verified for optional reference mastering. The separately installed GPL-3.0 package runs as a subprocess and is excluded from the default image. The FFmpeg provider uses a bounded reference loudness target. |

Fixture used during verification was the JFK speech excerpt from [whisper.cpp](https://github.com/ggml-org/whisper.cpp/blob/master/samples/jfk.wav), plus a generated 110 Hz tone. The current sprint also synthesizes its own six-bar instrumental from seeded oscillators and drums. Test audio and artist recordings are excluded from the repository and container image.

[Boto3 and Botocore](https://github.com/boto/boto3) are Apache-2.0 components used by the optional server-side Supabase Storage adapter. Versions are pinned in `requirements.lock`.

## Audio engine additions (Claude, 2026-12-11)

| Upstream | License | Use |
|---|---|---|
| [NumPy 2.2.6](https://github.com/numpy/numpy) | BSD-3-Clause | Runtime dependency of `backend/vocal_cleanup.py` (loudness, limiter, bleed removal). Pinned in `requirements.lock`. |
| [espeak-ng](https://github.com/espeak-ng/espeak-ng) | GPL-3.0-or-later | Test-only. Generates synthetic speech for `tests/audio` fixtures. Not installed in the Docker image and not distributed with the studio. |
| [pytest](https://github.com/pytest-dev/pytest), [HTTPX](https://github.com/encode/httpx) | MIT, BSD-3-Clause | Test-only tools for `tests/audio`. |

The bleed remover, loudness meter (ITU-R BS.1770-4 K-weighting coefficients) and limiter are original code in this repository. No model weights are used.
