# Arabic Voice Benchmarks

Status: 2026-12-05. This page states what has and has not been verified for Arabic. Nothing here is estimated.

## Arabic speech recognition

| Question | Status | Evidence |
|---|---|---|
| Whisper models accept Arabic and detect it | Verified on synthetic speech | whisper-small transcribed Piper Arabic sentences (WER 0, 0, 0.20) and detected Arabic; a browser conversation turn with a synthetic Arabic question was transcribed as "مرحبا ما هي حالة المشارع اليوم؟" (one word wrong) and answered in Arabic |
| Accuracy on real Arabic speakers (MSA) | **Not measured** | No recorded Arabic human speech with reference text was available offline in the build environment |
| Gulf Arabic | **Not measured** | Same; needs recordings of your users |
| Arabic sentences with English technical terms | **Not measured** | Same; the terminology dictionary and review list are implemented and tested on text |
| Long Arabic dictation (10–30 min) | Logic verified, **audio not** | Chunking, context prompt and recovery are tested with scripted engines; the browser dictation was verified with real English speech |

Recommended model for Arabic on CPU: **whisper-small or whisper-turbo** (Whisper's tiny/base models are known to
be much weaker on Arabic; on this machine small runs at real-time factor 0.22 and turbo at 0.15). Confirm with your
own recordings using `aai voice-benchmark` before deciding.

## Arabic speech synthesis

| Voice | Gender | Status | Notes |
|---|---|---|---|
| Piper `ar_JO-kareem-medium` | male | Installed and measured | First sentence 0.34 s, RTF 0.048, 284 MB. Licence: see the model card URL (arabicttstrain dataset); legal review needed |
| Piper `ar_JO-kareem-low` | male | Exists upstream, not measured | |
| Arabic **female** Piper voice | female | **Not available** | The public Piper voice set has no Arabic female voice. AAI therefore does not claim one |
| Windows "Hoda" (Arabic speech pack, offline) | female | Not verified | Used automatically by the browser fallback when installed and when no Piper voice of that gender exists. Needs a Windows 11 PC to verify |

Voice quality (pronunciation, naturalness) of kareem was **not rated by human listeners**. Sample files are produced
by the benchmark utility.

## What to run on the target PC

1. Record 10–20 Arabic sentences per speaker (MSA and Gulf), including sentences with "Spring Boot", "SQL Server",
   "TFS" and similar, with exact reference text.
2. `aai voice-benchmark --audio-dir <folder>` with whisper-small and whisper-turbo installed (and a faster-whisper
   model if available).
3. Install the Windows Arabic speech pack if a female Arabic voice is required, or provide a custom Arabic female
   Piper voice through an offline voice package.
4. Record the results in VOICE_TEST_RESULTS.md (acceptance tests 2, 3, 9, 12, 13).
