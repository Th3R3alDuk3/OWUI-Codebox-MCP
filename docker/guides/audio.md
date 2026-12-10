# Speech and audio

Everything below runs offline with sherpa-onnx and the models in
/opt/models. Recognition and diarization take 16 kHz mono, so convert other
input first: `ffmpeg -i input.m4a -ac 1 -ar 16000 input.wav`. Also installed:
librosa, pedalboard, noisereduce and pyloudnorm.

## Text-to-speech

Supertonic 3 speaks ar, bg, cs, da, de, el, en, es, et, fi, fr, hi, hr, hu,
id, it, ja, ko, lt, lv, nl, pl, pt, ro, ru, sk, sl, sv, tr, uk and vi.
Voices: `sid` 0–4 female, 5–9 male. Write decimals, numbers from 100 up,
units and symbols other than % as words; it misreads them otherwise.

```python
from os import cpu_count

import sherpa_onnx
import soundfile

M = "/opt/models/supertonic-3"
tts = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(
    model=sherpa_onnx.OfflineTtsModelConfig(
        supertonic=sherpa_onnx.OfflineTtsSupertonicModelConfig(
            duration_predictor=f"{M}/duration_predictor.int8.onnx",
            text_encoder=f"{M}/text_encoder.int8.onnx",
            vector_estimator=f"{M}/vector_estimator.int8.onnx",
            vocoder=f"{M}/vocoder.int8.onnx",
            tts_json=f"{M}/tts.json",
            unicode_indexer=f"{M}/unicode_indexer.bin",
            voice_style=f"{M}/voice.bin",
        ),
        num_threads=cpu_count(),
    ),
))


def say(text, path, lang="en", sid=5, speed=1.0):
    config = sherpa_onnx.GenerationConfig()
    config.sid = sid
    config.speed = speed  # above 1 is faster
    config.num_steps = 8  # 5 is faster and slightly rougher
    config.extra["lang"] = lang
    audio = tts.generate(text, config)
    soundfile.write(path, audio.samples, audio.sample_rate)
    return len(audio.samples) / audio.sample_rate  # seconds
```

Synthesis takes about a fifth of the audio's duration.

## Speech recognition

Parakeet TDT 0.6B v3 transcribes bg, cs, da, de, el, en, es, et, fi, fr, hr,
hu, it, lt, lv, mt, nl, pl, pt, ro, ru, sk, sl, sv and uk with punctuation
and detects the language itself. It needs 1 GiB of memory plus more for
longer input, so it gets the speech segments of a voice activity detector,
each at most 20 s:

```python
from os import cpu_count

import sherpa_onnx
import soundfile

P = "/opt/models/parakeet-v3"
asr = sherpa_onnx.OfflineRecognizer.from_transducer(
    encoder=f"{P}/encoder.int8.onnx",
    decoder=f"{P}/decoder.int8.onnx",
    joiner=f"{P}/joiner.int8.onnx",
    tokens=f"{P}/tokens.txt",
    model_type="nemo_transducer",
    num_threads=cpu_count(),
)
vad_config = sherpa_onnx.VadModelConfig()
vad_config.silero_vad.model = "/opt/models/silero-vad/silero_vad.onnx"
vad_config.silero_vad.max_speech_duration = 20
vad_config.sample_rate = 16000


def transcribe(path):
    samples, _ = soundfile.read(path, dtype="float32")
    vad = sherpa_onnx.VoiceActivityDetector(vad_config)
    window = vad_config.silero_vad.window_size
    segments = []  # (start, end, text), times in seconds
    for i in range(0, len(samples) + window, window):
        if i < len(samples):
            vad.accept_waveform(samples[i:i + window])
        else:
            vad.flush()
        while not vad.empty():
            stream = asr.create_stream()
            stream.accept_waveform(16000, vad.front.samples)
            asr.decode_stream(stream)
            start = vad.front.start / 16000
            end = start + len(vad.front.samples) / 16000
            segments.append((start, end, stream.result.text))
            vad.pop()
    return segments
```

Ten minutes of audio take about 50 s on 2 vCPUs. The segments' times suit
SRT subtitles.

## Who spoke when

```python
from os import cpu_count

import sherpa_onnx
import soundfile

diarizer = sherpa_onnx.OfflineSpeakerDiarization(
    sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(
                model="/opt/models/pyannote-segmentation-3/model.onnx"),
            num_threads=cpu_count(),
        ),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model="/opt/models/titanet-small/nemo_en_titanet_small.onnx",
            num_threads=cpu_count(),
        ),
        # The speaker count if known; otherwise a lower threshold finds more.
        clustering=sherpa_onnx.FastClusteringConfig(
            num_clusters=-1, threshold=0.5),
        min_duration_on=0.3,
        min_duration_off=0.5,
    ))
samples, _ = soundfile.read("input.wav", dtype="float32")
turns = [(turn.start, turn.end, turn.speaker)
         for turn in diarizer.process(samples).sort_by_start_time()]
```

It takes about a tenth of the audio's duration. For a transcript by speaker,
give each segment from `transcribe` the speaker whose turns overlap it most.
