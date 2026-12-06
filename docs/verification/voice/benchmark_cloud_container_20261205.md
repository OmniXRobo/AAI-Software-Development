# Voice benchmark 2026-12-05T02:56:20+00:00

Hardware: Intel(R) Xeon(R) Processor @ 2.10GHz, 4 logical cores, 15.7 GB RAM, no NVIDIA GPU, Linux 6.18.44-fc-v1252 (#1 SMP PREEMPT_DYNAMIC @0)

GPU runtime: {"cuda_devices_ctranslate2": 0, "onnxruntime_providers": ["AzureExecutionProvider", "CPUExecutionProvider"]}

## Speech recognition (per model, per language)

| Engine | Model | Lang | Synthetic | Recordings | Audio s | WER | CER | RTF | Lang-ID ok | Load s | Peak RAM MB |
|---|---|---|---|---|---|---|---|---|---|---|---|
| sherpa_whisper | whisper-base | en | no | 4 | 39.2 | 0.051 | 0.013 | 0.069 | 4/4 | 0.897 | 1330.4 |
| sherpa_whisper | whisper-small | en | no | 4 | 39.2 | 0.030 | 0.002 | 0.217 | 4/4 | 2.007 | 2929.0 |
| sherpa_whisper | whisper-tiny | en | no | 4 | 39.2 | 0.051 | 0.013 | 0.039 | 4/4 | 0.626 | 879.5 |
| sherpa_whisper | whisper-turbo | en | no | 4 | 39.2 | 0.030 | 0.002 | 0.15 | 4/4 | 3.188 | 4164.1 |

## Speech synthesis

| Voice | Lang | Gender (declared) | Load s | First sentence s | Mean RTF | Peak RAM MB |
|---|---|---|---|---|---|---|
| ar_JO-kareem-medium | ar | male | 0.292 | 0.338 | 0.048 | 283.6 |
| en_US-amy-medium | en | female | 0.367 | 0.361 | 0.048 | 291.0 |
| en_US-lessac-medium | en | female | 0.323 | 0.256 | 0.043 | 241.0 |
| en_US-ryan-medium | en | male | 0.33 | 0.232 | 0.042 | 240.9 |

## Synthetic round trip (sherpa_whisper:whisper-small)

SYNTHETIC speech (TTS output). Intelligibility proxy only; not speech recognition accuracy and not a voice quality rating.

| Voice | Lang | WER | CER | Text heard |
|---|---|---|---|---|
| ar_JO-kareem-medium | ar | 0.000 | 0.000 | أكمل وكيل التطوير وحدة إنشاء الرحلات |
| ar_JO-kareem-medium | ar | 0.000 | 0.000 | يقوم وكيل الجودة حالياً بتنفيذ الإختبارات الآلية |
| ar_JO-kareem-medium | ar | 0.200 | 0.033 | الموافقة النهاية بانتظار شخص مخول |
| en_US-amy-medium | en | 0.000 | 0.000 | The development agent has completed the trip creation module. |
| en_US-amy-medium | en | 0.000 | 0.000 | The QA agent is currently executing automated tests on Spring Boot and SQL Server. |
| en_US-amy-medium | en | 0.000 | 0.000 | Final authorization is waiting for an authorized human approver. |
| en_US-lessac-medium | en | 0.000 | 0.000 | The development agent has completed the trip creation module. |
| en_US-lessac-medium | en | 0.000 | 0.000 | The QA agent is currently executing automated tests on Spring Boot and SQL Server. |
| en_US-lessac-medium | en | 0.000 | 0.000 | Final authorization is waiting for an authorized human approver. |
| en_US-ryan-medium | en | 0.000 | 0.000 | The development agent has completed the trip creation module. |
| en_US-ryan-medium | en | 0.000 | 0.000 | The QA agent is currently executing automated tests on Spring Boot and SQL Server. |
| en_US-ryan-medium | en | 0.000 | 0.000 | Final authorization is waiting for an authorized human approver. |

## Concurrency (one shared model instance)

| Engine | Model | Concurrent | Audio s each | p50 s | p95 s | Throughput audio-s/s |
|---|---|---|---|---|---|---|
| sherpa_whisper | whisper-base | 1 | 16.71 | 1.217 | 1.217 | 13.73 |
| sherpa_whisper | whisper-base | 2 | 16.71 | 1.967 | 1.981 | 16.77 |
| sherpa_whisper | whisper-base | 4 | 16.71 | 3.128 | 3.18 | 20.66 |
| sherpa_whisper | whisper-small | 1 | 16.71 | 4.351 | 4.351 | 3.84 |
| sherpa_whisper | whisper-small | 2 | 16.71 | 6.899 | 7.042 | 4.74 |
| sherpa_whisper | whisper-small | 4 | 16.71 | 11.359 | 11.48 | 5.82 |
| sherpa_whisper | whisper-tiny | 1 | 16.71 | 0.699 | 0.699 | 23.91 |
| sherpa_whisper | whisper-tiny | 2 | 16.71 | 1.066 | 1.116 | 29.55 |
| sherpa_whisper | whisper-tiny | 4 | 16.71 | 1.757 | 1.833 | 36.46 |
| sherpa_whisper | whisper-turbo | 1 | 16.71 | 2.616 | 2.616 | 6.39 |
| sherpa_whisper | whisper-turbo | 2 | 16.71 | 5.378 | 5.389 | 6.2 |
| sherpa_whisper | whisper-turbo | 4 | 16.71 | 9.371 | 9.635 | 6.94 |

## Notes

- STT engine faster_whisper not measured: no CTranslate2 Whisper model in /tmp/aai_home/models/whisper

## Recordings

- en_jfk.wav (en, recorded): Recorded human speech: J. F. Kennedy inaugural address 1961 (public domain), sample from the whisper.cpp repository
- en_libri_0.wav (en, recorded): Recorded human read speech: LibriSpeech test sample (CC BY 4.0), shipped with sherpa-onnx test_wavs
- en_libri_1.wav (en, recorded): Recorded human read speech: LibriSpeech test sample (CC BY 4.0), shipped with sherpa-onnx test_wavs
- en_libri_8k.wav (en, recorded): Recorded human read speech, 8 kHz telephone-band copy (LibriSpeech, CC BY 4.0)
