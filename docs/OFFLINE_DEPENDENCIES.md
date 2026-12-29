# Offline Dependencies

The master installer contains everything needed to install and start AAI without network access. Nothing is
downloaded at install time or run time. The dashboard uses no CDN (all CSS/JS/icons are local).

## Bundled Python packages (Windows build, from SBOM.json)

| Package | Version | License |
|---|---|---|
| fastapi | 0.165.0 | MIT |
| starlette | 1.10.0 | BSD-3-Clause |
| uvicorn | 0.55.0 | BSD-3-Clause |
| pydantic / pydantic_core | 2.14.4 / 2.50.5 | MIT |
| httpx / httpcore / h11 | 0.29.0 / 1.0.9 / 0.16.0 | BSD-3-Clause / BSD-3-Clause / MIT |
| anyio, idna, certifi | 4.16.0, 3.20, 2026.11.20 | MIT, BSD-3-Clause, MPL-2.0 |
| keyring (+ jaraco.*, more-itertools, pywin32-ctypes) | 25.7.0 | MIT / BSD-3-Clause |
| SecretStorage, jeepney, cryptography, cffi, pycparser (Linux keyring backend; harmless on Windows) | various | BSD/Apache/MIT |
| click, colorama | 8.5.1, 0.4.6 | BSD-3-Clause |
| annotated-doc, annotated-types, typing_extensions, typing-inspection | various | MIT / PSF-2.0 |
| opentelemetry-api | 1.45.3 | Apache-2.0 (API only; required by FastAPI/Starlette) |
| playwright (+ greenlet) | 1.65.3 (3.5.6) | Apache-2.0 (MIT/PSF). Includes its Node driver; **no browser is bundled** — it uses the installed Edge/Chrome |
| faster-whisper, ctranslate2, av, onnxruntime, tokenizers, huggingface_hub, numpy | 1.2.1, 4.9.1, 19.0.2, 1.32.0, 0.23.3, 2.5.0, 2.5.5 | MIT / MIT / BSD-3 / MIT / Apache-2.0 / Apache-2.0 / BSD-3. Offline voice input (about 90 MB of wheels). **The speech model is not bundled**: copy a faster-whisper model folder into `home/models/whisper/` |
| piper-tts (with espeak-ng data and the Arabic diacritizer model inside the wheel), onnxruntime | 1.8.0, 1.32.0 | GPL-3.0 (piper-tts; it bundles espeak-ng, GPL-3.0) / MIT. Offline spoken replies. **Voices are not bundled**: copy Piper voice files into `home/models/piper/`. Licence note: piper-tts is GPL-3.0; it is installed as a separate, unmodified package and called through its Python API. Legal review before redistribution outside the organisation |
| sherpa-onnx, sherpa-onnx-core | 2.0.3, 2.0.3 | Apache-2.0. Second offline speech-recognition engine (Whisper ONNX on CPU) for the Universal Voice Orchestrator; Windows wheels about 20 MB. **Models are not bundled**: copy `sherpa-onnx-whisper-<size>` folders into `home/models/sherpa-whisper/` |
| tzdata | 2026.6 | Apache-2.0. Time zones for stand-up schedules (Windows has no IANA database) |
| python-tds, oracledb, pg8000, PyMySQL | 1.17.1, 26.2.0, 1.31.7, 1.2.4 | MIT / Apache-2.0 or UPL / BSD-3 / MIT. Database connections; pure Python or self-contained (Oracle thin mode), no database client install |

## Bundled debuggers and code editor

| Part | Version | Licence | From |
|---|---|---|---|
| netcoredbg (Windows, 64-bit) | 3.2.0-1092 | MIT | the release on github.com/Samsung/netcoredbg |
| Xdebug (Windows, 64-bit, PHP 8.0 to 8.5) | 3.5.3 | Xdebug License 1.03. This product includes Xdebug software, freely available from https://xdebug.org/ | xdebug.org, checked against the SHA-256 published there |
| CodeMirror, Prettier and their packages | see `aai/web/static/vendor/LICENSES.txt` | MIT, Apache-2.0 | npm, built by `tools/editor_build` |

## Bundled runtime (Windows)

CPython 3.12.10 x64 from the official NuGet `python` package, extracted to `runtime/python`. Its SHA-256 is
recorded in SBOM.json. Linux packages use the system Python 3.11+.

The Microsoft C++ runtime 14.51.36231 (`msvcp140*.dll`, `vcruntime140*.dll`, `concrt140.dll`, taken from the
`msvc-runtime` wheel) is placed next to `python.exe`, with its licence in `VC_RUNTIME_LICENSE.txt`. Older runtimes
(14.0 to 14.3x, still common on servers) make onnxruntime and ctranslate2 fail to load or crash the process. The
build fails if any pinned requirement or any dependency in `pyproject.toml` has no wheel in the package.

## Voice models (not bundled; copied in or imported as a verified voice package)

| Model | Folder | Size | Licence (from the model card) | Measured here |
|---|---|---|---|---|
| Whisper tiny / base / small / large-v3-turbo, sherpa-onnx int8 ONNX | `models/sherpa-whisper/` | ~0.10 / 0.15 / 0.36 / 0.99 GB (int8 files) | MIT (OpenAI Whisper weights) | yes |
| faster-whisper CTranslate2 models | `models/whisper/` | 0.5–3 GB | MIT | no (not downloadable here) |
| Piper en_US-lessac-medium (female) | `models/piper/` | 63 MB | Blizzard 2013 licence (see model card) | yes |
| Piper en_US-amy-medium (female) | `models/piper/` | 63 MB | see model card URL | yes |
| Piper en_US-ryan-medium (male) | `models/piper/` | 63 MB | **CC BY-NC-SA 4.0 (non-commercial)** | yes |
| Piper ar_JO-kareem-medium (male) | `models/piper/` | 63 MB | see model card URL | yes |
| Arabic female Piper voice | — | — | does not exist publicly | — |
| Silero VAD v5 | `models/vad/silero_vad.onnx` | 2.2 MB | MIT | yes |

`aai voice-components --checksums` prints the SHA-256 of every installed model file. A voice package
(`voice_package.json` + files) carries the same checksums and is verified before import.

## Not bundled (by design)

Local LLM server and model weights (several GB each, organisation-approved sources), development tools (JDK,
.NET SDK, PHP, Node, Git), browsers. They are detected; the development tools can come from a package that you prepare (next part).

## The package for development and generated applications (2.0.0)

Prepared on an approved computer with the internet, installed without it. Step by step: [OFFLINE_DEPLOYMENT.md](OFFLINE_DEPLOYMENT.md).

| Kind | How |
|---|---|
| JDK, Maven, Gradle, Node.js, .NET SDK 8 and 10, PHP 8.3, Composer, JMeter | Exact versions from the publishers, checksum compared |
| Composer, npm, Maven, NuGet packages | The stores that a real build of the three generated applications filled, with everything they need |
| Python wheels | In AAI's own installer |
| Playwright | The npm package is included. The browser is the installed Edge or Chrome, so no browser file is needed |
| Gradle packages | Not collected: the generators use Maven |
| PostgreSQL, browsers, models | Not in the package. Carry their official installers; the page Technology shows what is missing |

Files: `TRANSFER_MANIFEST.json` (checksums), its signature, `PACKAGES.csv` (name, version, licence, known weaknesses). The steps of the preparation: exact versions, download, everything they need, manifest,
SHA-256, look-up in the OSV database (weaknesses and packages known as malware), licences, proof build without the network, signature. A step that could not run is written into the manifest as not executed.
AAI does not start a virus scanner. Let the scanner of your organisation check the medium.

Build of 25 December 2026 for all three technologies: 416 packages, no known weakness, all three applications built and tested without the network, and again from a fresh installation of the package.

## Reproducing the package

On an internet-connected build machine:

```
python installer/build_installer.py --target win_amd64 --python-version 3.12 --runtime-nupkg python.3.12.10.nupkg
python installer/build_installer.py --target manylinux2014_x86_64 --no-runtime
```

Each package includes `MANIFEST.json` (SHA-256 of every file), `SBOM.json`, and a `.zip.sha256` file next to the
zip. The installer verifies the manifest before installing.
