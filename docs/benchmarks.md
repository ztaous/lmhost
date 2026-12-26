# Benchmarks

These measurements come from the [reference setup](../README.md#reference-setup) and are the basis for lmhost's defaults. Speeds are in tokens per second (tok/s): generation is the output speed, and prompt is the speed of reading the input.

## Summary

| Study | Question | Outcome |
|---|---|---|
| [1](#1-vulkan-and-rocm-model-in-vram) | Vulkan or ROCm for a model in VRAM? | Within 10 % of each other; ROCm chosen because of study 2 |
| [2](#2-expert-placement-on-llamacpp) | Best expert placement for Qwen4-35B-A3B on llama.cpp? | ROCm, 36 CPU layers, ubatch 2048: 26–28 tok/s |
| [3](#3-strata-and-llamacpp) | Strata or llama.cpp for Qwen4-35B-A3B? | Strata in mmap mode: 1.4× generation, 1.7× prompt speed |
| [4](#4-serving) | How does the model behave through the service? | 8–51 s first start; 2048 MiB cache limit; page cache preparation |
| [5](#5-context-size) | Can Strata serve 131,072 tokens of context? | Yes; int8 KV cache is the default |
| [6](#6-coding-agent-evals) | How well does it work as a coding agent? | 49 of 50 task runs passed; thinking off is 1.6× as fast |
| [7](#7-engine-updates) | Do engine updates change speed? | Up to 16 % faster prompts, generation within 2 % |
| [8](#8-a-dense-model-in-vram) | How does a dense 9B model compare? | Same speed with thinking off, more tool errors, less RAM and CPU |

## Reference system

| Part | Value |
|---|---|
| CPU | AMD Ryzen 5 5600, 6 cores, 12 threads |
| RAM | 32 GB DDR4 (31 GiB usable) |
| GPU | AMD Radeon RX 6600 XT (gfx1032), 8176 MiB VRAM, PCIe 3.0 x8, Resizable BAR on |
| Storage | NVMe SSD on PCIe 3.0 x4, btrfs |
| Software | Fedora Linux 45, ROCm 7.2 (Fedora packages), Mesa 26.2.8 RADV |
| Engines | llama.cpp b13597, b13683 and b13712; Strata v0.2.40 and v0.2.41 |
| Agent client | OpenCode 2.6.6 |

| Model file | Size (bytes) | SHA-256 |
|---|---|---|
| `Qwen4-35B-A3B-Q4_K_M.gguf` | 36,078,191,840 | `f471cd0986419792f35f7f8459f710490375c91eec7960a3a72bbde8fd50b88b` |
| `Qwen3.5-9B-UD-Q4_K_XL.gguf` (Unsloth) | 5,966,095,584 | `6f5d30666c2d8ae16a306e616d95341dcf3cc46810df84d7e6f5a7d1e4c1b293` |

Fedora's rocBLAS has no kernels for gfx1032. All ROCm builds therefore target gfx1030, which uses the same instruction set, and run with `HSA_OVERRIDE_GFX_VERSION=10.3.0`.

## Method

| Tool | Measures |
|---|---|
| [`benchmarks/scripts/llama-bench.sh`](../benchmarks/scripts/llama-bench.sh) | llama.cpp's `llama-bench` over a grid of settings |
| [`benchmarks/scripts/moe-sweep.py`](../benchmarks/scripts/moe-sweep.py) | `llama-bench` over expert placements, with peak VRAM and an optional RAM hold |
| [`python3 -m lmhost.bench`](../src/lmhost/bench.py) | Streamed chat requests at temperature 0: speed, long-context recall, tool calls, prompt cache reuse, peak VRAM, available RAM, disk reads |
| [`python3 -m lmhost.evals`](../src/lmhost/evals/) | OpenCode coding tasks in a sandbox |

Raw results are in [`benchmarks/results/`](../benchmarks/results/), one folder per study; [`summarize.py`](../benchmarks/scripts/summarize.py) and the `--summary` option of the Python modules print the tables from them ([development](development.md)). Each speed-test prompt starts with a random line, so the engines cannot reuse their prompt cache between requests.

Some studies use a RAM hold, which fills a given amount of RAM with random data to take it away from the page cache, as other programs do. zram cannot compress random data, so a hold takes more RAM than a desktop of the same nominal size.

## 1. Vulkan and ROCm, model in VRAM

**Question:** which GPU backend runs a model that fits in VRAM faster and more reliably?

**Setup:** Qwen3.5-9B on llama.cpp b13597, all layers on the GPU, over a grid of flash attention, batch sizes and KV cache formats. Each value is the range of means over the grid ([data](../benchmarks/results/backend-comparison/)).

| Test | Vulkan (RADV) | ROCm |
|---|---|---|
| Generation, 128 tokens | 39.4–41.0 | 38.3–39.9 |
| Generation at 8192 tokens of context | 37.8–39.5 | 36.6–38.0 when it completes |
| Prompt, 512 tokens | 710–734 | 730–758 |
| Prompt, 4096 tokens | 701–725 | 701–742 |

**Findings:**
- The settings change a result by up to 6 %, and Resizable BAR by less than 3 %.
- ROCm failed generation at 8192 tokens of context in 3 of 9 runs with a GPU memory access fault; Vulkan completed all 10.
- Through the service, on llama.cpp b13683, the same model completed every request on ROCm (study 8).

**Decision:** for a model in VRAM, the backends are within 10 % of each other, and Vulkan was more stable at 8192 tokens in this build. lmhost builds only ROCm, because ROCm is much faster with experts in RAM (study 2).

## 2. Expert placement on llama.cpp

**Question:** where should the experts of a model larger than VRAM go, and which backend runs that layout best?

**Setup:** Qwen4-35B-A3B Q4_K_M is a mixture-of-experts model: each token uses 8 of 256 experts per layer. Its 40 layers hold 18.2 GiB of routed experts, and a 13.1 GiB embedding table is read from disk on demand. All other tensors were on the GPU. `--n-cpu-moe N` ("CPU layers") keeps the experts of the first N layers in RAM and puts the rest in VRAM; a larger ubatch reads prompts faster but needs a larger GPU buffer ([data](../benchmarks/results/moe-placement/)).

Prompt speed (4096 tokens) at each ubatch and generation speed, as Vulkan / ROCm. A dash means the setting did not fit in VRAM.

| CPU layers | ubatch 512 | ubatch 1024 | ubatch 2048 | Generation |
|---|---|---|---|---|
| 40 (no experts in VRAM) | 216 / 258 | 341 / 385 | 510 / 547 | 21.2–21.3 / 24.6–26.3 |
| 36 | 229 / 290 | 358 / 426 | 535 / 575 | 21.2–22.1 / 26.7–27.8 |
| 34 | 237 / 302 | 376 / 442 | - / 591 | 22.6 / 28.3–28.6 |
| 32 | 254 / 315 | 391 / 457 | - / 606 | 23.1 / 29.1–29.4 |
| 30 | 265 / 329 | - / 475 | - / - | 24.1 / 29.9–30.4 |

**Findings:**
- ROCm generates 16–29 % faster and reads prompts 7–28 % faster.
- When a buffer does not fit, ROCm stops with an out-of-memory error, while Vulkan moves it to system memory without an error; in 2 of 4 such cases, prompt speed fell about 8×.
- At 36 CPU layers, peak VRAM was 7.0 GiB at 32,768 tokens of context, about 30 KiB per token.
- With 9 GiB of RAM held, generation was 7 % slower; with 13 GiB held, it fell to 16.5 tok/s as the experts were read from disk again.

**Decision:** ROCm, 36 CPU layers, ubatch 2048 and 32,768 tokens of context: 26.4–27.8 tok/s generation and 575 tok/s prompt. 34 CPU layers would need about 40 MiB more VRAM than the card has at that context.

## 3. Strata and llama.cpp

**Question:** does Strata run Qwen4-35B-A3B better than llama.cpp, and which of its expert modes suits a desktop machine?

**Setup:** [Strata](https://github.com/Niko1221/Strata) reads a converted model and keeps a cache of the most-used experts in VRAM. The other experts stay in RAM in one of two modes: arena mode copies all 18.2 GiB of them into RAM at load, and mmap mode reads them from the converted model through the page cache. The runs used Strata v0.2.40 and llama.cpp with the placement from study 2, at 32,768 tokens of context ([data](../benchmarks/results/strata/)).

| Engine | Generation | Prompt, 3850 tokens | Prompt, 28,000 tokens | Peak VRAM | Lowest available RAM |
|---|---|---|---|---|---|
| llama.cpp | 25–26 | 420–432 | 417–431 | 6.8 GiB | 19.2 GiB |
| Strata, arena | 37–42 | 735–746 | 743–752 | 7.6 GiB | 2.8 GiB |
| Strata, mmap | 34–39 | 716–726 | 728–757 | 7.7 GiB | 19.7 GiB |

**Findings:**
- Strata in mmap mode generates about 1.4× and reads prompts about 1.7× as fast as llama.cpp, and is at most 8 % slower than arena mode.
- Arena mode leaves too little RAM for a desktop; mmap mode leaves as much as llama.cpp.
- With 9 GiB of RAM held, Strata in mmap mode slowed to 9–28 tok/s but completed every request, while llama.cpp completed none.
- Both engines found codes hidden in a 28,000-token prompt, and gave correct answers to fixed questions, with differences only in format or wording.

**Decision:** Strata in mmap mode runs Qwen4-35B-A3B. llama.cpp runs all other models.

## 4. Serving

**Question:** how fast does the service start, and how should the engine caches and the page cache be managed?

**Setup:** requests through the service ([architecture](architecture.md#service-units)), with Strata v0.2.40 and llama.cpp. A 5,900-token prompt followed by 5 more turns tested the prompt cache ([data](../benchmarks/results/serving/)).

| Engine | First turn, time to first token | Later turns | Generation |
|---|---|---|---|
| Strata | 8.8–9.2 s | 0.25–0.33 s | 28–39 tok/s |
| llama.cpp | 13.5–14.4 s | 0.40–0.54 s | 23–26 tok/s |

**Findings:**
- The first request took 8 s for Strata with its file in the page cache, 22 s after a switch from llama.cpp, and 44–51 s for llama.cpp with a cold page cache.
- Both engines handled tool calls correctly in every run.
- Without a limit, each engine's cache can grow to 8 GiB; at 2048 MiB, the later turns stay as fast as above, and Strata keeps two 30,000-token conversations.
- Strata generated 15–20 tok/s when llama.cpp's model file filled the page cache, and 37–39 tok/s after that file was dropped and its own read once.

**Decision:** each engine gets 2048 MiB of cache RAM, and `lmhost serve` prepares the page cache before the engine starts.

## 5. Context size

**Question:** can Strata serve 131,072 tokens of context in 8 GB of VRAM, and with which KV cache format?

**Setup:** Strata v0.2.41 at 131,072 tokens of context, with prompts of about 121,000 tokens, once with an int8 and once with an fp16 KV cache ([data](../benchmarks/results/context/)).

| Test | int8 | fp16 |
|---|---|---|
| Codes hidden at 10, 50 and 90 % of the prompt | 3 of 3 found | 3 of 3 found |
| Long prompt | 804–821 tok/s (about 150 s) | 655–680 tok/s (about 180 s) |
| Generation after the long prompt | 33 tok/s | 29 tok/s |
| Generation, short prompt | 31–40 tok/s | 30–33 tok/s |
| Prompt, 4,096 tokens | 844–868 tok/s | 542–556 tok/s |

**Findings:**
- Both formats fit and found every hidden code.
- With int8, Strata kept part of the KV cache in RAM (up to 1.3 GiB) and had room for 2,050 experts in VRAM, against 733 with fp16, so the speed gap does not come from the format alone.

**Decision:** Strata runs with 131,072 tokens and an int8 KV cache by default (`strata.kv`), because OpenCode compacted a project review after a few files at 32,768. llama.cpp stays at 32,768 tokens, where it uses 7.0 GiB of VRAM.

## 6. Coding agent evals

**Question:** does the model complete small coding tasks through an agent, and what does thinking add?

**Setup:** 10 small Python tasks, such as fixing a failing test, renaming across files or answering a question about the code, each given to `opencode run` through the service and checked by a hidden script. Each run gets a fresh repository in a sandbox with no access to the checks ([data](../benchmarks/results/evals/)).

| Engine, thinking | Task runs passed | Median time per task | Mean turns | Largest context |
|---|---|---|---|---|
| Strata, on | 20/20 | 37 s | 5.7 | 12,955 |
| Strata, off | 19/20 | 23 s | 5.1 | 7,897 |
| llama.cpp, on | 10/10 | 45 s | 5.8 | 14,048 |

**Findings:**
- Thinking off is 1.6× as fast as thinking on, with about the same number of turns; its one failure is too few to show a difference in pass rate.
- Larger code bases and contexts above about 14,000 tokens were not tested.

**Decision:** the OpenCode entry offers both modes, and thinking off is the suggested choice for small tasks.

## 7. Engine updates

**Question:** how much do engine releases change speed?

**Setup:** each update's self-test, which measures the current and the new build in the same run ([update flow](architecture.md#update-flow)).

| Update | Test model | Generation | Prompt |
|---|---|---|---|
| llama.cpp b13597 → b13683 | Qwen4-35B-A3B | 26.9 → 27.0 tok/s | 434 → 466 tok/s |
| llama.cpp b13683 → b13712 | Qwen3.5-9B | 40.4 → 40.4 tok/s | 878 → 881 tok/s |
| Strata v0.2.40 → v0.2.41 | Qwen4-35B-A3B | 40.2 → 39.5 tok/s | 735 → 853 tok/s |

**Result:** all three updates met the 90 % rule.

## 8. A dense model in VRAM

**Question:** how does a small dense model that fits in VRAM compare with Qwen4-35B-A3B on Strata?

**Setup:** Qwen3.5-9B (6.0 GB) on llama.cpp b13683 through the service, added with `lmhost model add`, against Qwen4-35B-A3B on Strata on the same day. llama.cpp put all layers on the GPU ([data](../benchmarks/results/other-models/)).

| Test | Qwen3.5-9B, llama.cpp | Qwen4-35B-A3B, Strata |
|---|---|---|
| Generation | 38–40 tok/s | 30–40 tok/s |
| Prompt, 4,096 tokens | 864–871 tok/s | 853–858 tok/s |
| Evals, thinking off | 20/20, median 23 s per task | 20/20, median 22 s |
| Evals, thinking on | 20/20, median 64 s per task | 20/20, median 39 s |
| Tool errors in the evals (40 task runs) | 25, in 15 runs | 1, in 1 run |
| Peak VRAM, desktop included | 7.4 GiB | 7.7 GiB |
| Engine RAM after load | 0.8 GiB | 2.4 GiB |
| Page cache for full speed | 0.5 GiB | About 21 GiB |
| CPU while answering, of 12 threads | 17 % | 60 % |

The memory and CPU values are single samples taken during one request. The 9B model's tool errors were calls that OpenCode rejected; the model corrected them, and every run passed.

**Result:** with thinking off, the 9B model is as fast as Qwen4 on Strata on these small tasks, and it uses much less RAM and CPU. With thinking on, it takes 1.6× as long per task, and it makes more tool errors.
