#!/bin/sh
# Puts the models for the sandbox image into docker/models.
set -eu
cd "$(dirname "$0")"
mkdir -p models
cd models
mkdir -p supertonic-3 parakeet-v3 silero-vad pyannote-segmentation-3 titanet-small \
    isnet-general-use
url=https://github.com/k2-fsa/sherpa-onnx/releases/download

curl -fsSL "$url/tts-models/sherpa-onnx-supertonic-3-tts-int8-2026-05-11.tar.bz2" \
    | tar -xj --strip-components=1 -C supertonic-3
curl -fsSL "$url/asr-models/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8.tar.bz2" \
    | tar -xj --strip-components=1 --exclude='*/test_wavs' -C parakeet-v3
curl -fsSL -o silero-vad/silero_vad.onnx "$url/asr-models/silero_vad.onnx"
curl -fsSL "$url/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2" \
    | tar -xj --strip-components=1 -C pyannote-segmentation-3 --wildcards '*/model.onnx' '*/LICENSE'
curl -fsSL -o titanet-small/nemo_en_titanet_small.onnx \
    "$url/speaker-recongition-models/nemo_en_titanet_small.onnx"
curl -fsSL -o isnet-general-use/isnet-general-use.onnx \
    https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx
