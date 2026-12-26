# Depth profile reruns (2026-12-22)

The scripted ROCm `depth` run failed during the generation test at 8192 tokens of context (`2026-12-22-hip-Qwen3.5-9B-UD-Q4_K_XL-depth.md`). These reruns repeat its f16 pass by hand on both backends to measure how often the failure occurs.

Test names: pp512 processes a 512-token prompt. tg128 generates 128 tokens. "At 8192" means with 8192 tokens of context already in the KV cache (stored attention context).

Command (llama.cpp b13597, commit cbaade7; ROCm adds `HSA_OVERRIDE_GFX_VERSION=10.3.0`):

```
llama-bench -m Qwen3.5-9B-UD-Q4_K_XL.gguf -ngl 99 -r 3 \
  -ctk f16 -ctv f16 -fa on -p 512 -n 128 -d 0,8192 -b 2048 -ub 512 -o jsonl
```

## ROCm

Results in tokens per second. "Fault" means the process stopped with `Memory access fault by GPU node-1 ... Reason: Page not present or supervisor privilege.` during tg128 at 8192. The raw output of these runs was not saved.

| Run | HIP graphs | pp512 | tg128 | pp512 at 8192 | tg128 at 8192 |
|---|---|---|---|---|---|
| 1 | on | 754.8 | 39.7 | 676.3 | fault |
| 2 | on | 753.6 | 39.5 | 663.8 | 36.6 |
| 3 | on | 740.7 | 38.3 | 679.7 | 38.0 |
| 4 | off (`GGML_CUDA_DISABLE_GRAPHS=1`) | 757.6 | 39.7 | 681.5 | 37.8 |
| 5 | off | 755.0 | 39.7 | 678.3 | fault |
| 6 | off | 753.1 | 39.6 | 674.5 | 37.8 |
| 7 | off | 754.7 | 39.8 | 668.7 | 37.0 |
| 8 | off | 738.0 | 38.8 | 680.6 | 38.0 |

With the scripted run, the fault occurred in 3 of 9 runs. The build has HIP graphs compiled in (`GGML_HIP_GRAPHS=ON`).

Six single runs (`-r 1`) of a 32-token generation test did not fail: at 4096, 6144 and 8192 tokens of context with flash attention on and f16; at 8192 with flash attention off; at 8192 with q8_0; and at 8192 with HIP graphs off.

## Vulkan

Nine reruns, raw output in `2026-12-22-vulkan-depth-reruns.jsonl`. All nine completed.

| Test | Range of means (tok/s) |
|---|---|
| pp512 | 709.7–733.4 |
| tg128 | 39.4–40.9 |
| pp512 at 8192 | 624.3–645.4 |
| tg128 at 8192 | 37.8–39.1 |
