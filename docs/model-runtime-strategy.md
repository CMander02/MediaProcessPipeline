# Model Runtime Strategy

## Current ASR Runtime

The default `asr_provider` is `llama_cpp`. MPP starts its own llama-server process
for Qwen3-ASR GGUF with 8 concurrent audio requests by default. `sherpa_onnx` and
`siliconflow` remain selectable providers.

Configuration:

- `llama_cpp_binary_path`: shared llama.cpp server executable.
- `llama_asr_model_path`, `llama_asr_mmproj_path`: ASR GGUF and matching projector.
- `llama_asr_device` supports auto, cuda, metal and cpu.
- `llama_asr_concurrency`: 1–16, default 8.
- `llama_asr_max_new_tokens` defaults to 512. MPP retries truncated chunks in
  shorter intervals and reports an error if the remaining interval is too short.
- `llama_asr_timeout_sec`: per-request timeout, default 120 seconds.

The ASR binding mirrors the selected provider and model path. Audio is decoded
once to 16 kHz mono. Workers transcribe chunks and restore source order.
On CUDA devices with sufficient VRAM, MPP can keep the server resident between tasks.

Local providers share the existing `sherpa_chunk_strategy`, VAD and chunk
length settings. For Qwen3-ASR GGUF, both `auto` and `qwen_forced` use the
configured ForcedAligner. Use `vad` for chunk boundaries only. On Windows,
when there are more chunks than ASR slots, MPP can start importing the aligner
dependencies after the first usable transcript arrives. It waits for ASR to
finish before loading the aligner weights.

### Optional Qwen3-ASR DFlash decoding

DFlash only accelerates text decoding in the ASR server. It consumes additional
memory and may add startup time. Benchmark representative audio at your usual
concurrency. Short clips and heavily batched requests may see little benefit.

Use a server built for causal ASR DFlash with audio prefill and the draft's
separate vocabulary mapping. A generic server with a `draft-dflash` option
may lack this support. Match the main GGUF, audio projector and draft to the
same Qwen3-ASR size. The [0.6B draft](https://huggingface.co/wilsonzheng0327/Qwen3-ASR-0.6B-dflash)
uses 1024-wide embeddings and the [1.7B draft](https://huggingface.co/wilsonzheng0327/Qwen3-ASR-1.7B-dflash)
uses 2048. Convert the original Safetensors checkpoints to the ASR build's
GGUF format. Before starting the server, MPP checks the target and draft
embedding dimensions, the causal flag and a block size of eight in the GGUF
v3 headers. This check cannot verify the projector or the server build.

With the matching main model and projector already configured, apply a JSON
patch with `mpp config patch --from asr-dflash.json` while the daemon is running.
Replace the example paths with trusted local files.

```json
{
  "llama_asr_dflash_binary_path": "C:/models/asr-dflash/llama-server.exe",
  "llama_asr_dflash_model_path": "C:/models/asr-dflash/Qwen3-ASR-0.6B-dflash-BF16.gguf",
  "llama_asr_dflash_backend_path": "C:/models/llama.cpp/bin/ggml-cuda.dll"
}
```

Omit the backend path or set it to an empty string if the server bundles its
backend. A separate plugin must match the server build. MPP passes it only to
the ASR process. To switch back to the shared executable, patch
`{"llama_asr_dflash_model_path": ""}`. The default is off. Text and vision
models continue to use `llama_cpp_binary_path` throughout.

## Performance Evidence

On the 2026-09-21 local 333-chunk / 2735-second benchmark, Qwen3-ASR-0.6B Q8
with 8 llama.cpp slots took 36.0 seconds of inference; Transformers BF16 with
batch size 16 took 92.6 seconds. These exclude preparation and later pipeline
stages. See `agentspace/records/2026-09/2026-09-21-qwen-asr-parallel-benchmark.md`.

## Environment Isolation

Do not build a ComfyUI-style node ecosystem yet. The product has one stable
pipeline and a small set of ASR providers; full per-node Python environments would
add packaging, GPU ownership, observability, and recovery complexity before the
need is proven.

Use this staged approach instead:

1. Keep API-first runtime dependencies in the main `uv` environment.
2. Put provider-specific settings behind explicit provider namespaces.
3. If a backend needs incompatible dependencies, run it out-of-process behind a
   small HTTP/client adapter.
4. Only introduce plugin/node isolation after there are multiple production
   providers with incompatible dependencies that must coexist.

This matches the product goal: if a clearly better model appears, switch the
default provider deliberately rather than maintaining many speculative backends.

## Future Provider Checklist

When replacing Qwen3 or adding a temporary candidate, implement the same small
contract:

- `transcribe(audio_path, language=None, diarize=True, num_speakers=None)`
- `to_segments(result)`
- `to_srt(segments)`
- Optional diarization cache hooks if voiceprint reuse is needed
- Optional `release()` hook for VRAM cleanup

Add the provider only after deciding its dependency model:

- In-process: compatible with the main environment and GPU scheduler.
- Out-of-process: separate environment/server, called through an adapter.
