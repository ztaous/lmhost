# Benchmarks

These measurements come from the [reference setup](../README.md#reference-setup) and are the basis for lmhost's defaults. Speeds are in tokens per second (tok/s): generation is the output speed, and prompt is the speed of reading the input.

## Summary

| Study | Question | Outcome |
|---|---|---|
| [Vulkan and ROCm](#vulkan-and-rocm-model-in-vram) | Vulkan or ROCm for a model in VRAM? | ROCm generates about a third faster; with Qwen3.5-9B, its build stopped with a GPU fault in every block, Vulkan never |
| [Context size](#context-size) | Can Strata serve 131,072 tokens of context, and in which KV cache format? | Yes; fp16 reads short prompts 2 % faster, and int8 stays the default |
| [Coding agent evals](#coding-agent-evals) | How well does it work as a coding agent? | 72 % of trials passed with thinking off, 88 % with thinking on |
| [Resource use](#resource-use) | Do memory protection or CPU weights keep the engine fast next to other programs? | No; lmhost sets neither |
| [Engine updates](#engine-updates) | Do engine updates change speed? | Up to 16 % faster prompts, generation within 2 % |
| [Expert placement](#expert-placement-on-llamacpp) | Best expert placement for Qwen4-35B-A3B on llama.cpp? | ROCm, 36 CPU layers, ubatch 2048: 26–28 tok/s |
| [Strata and llama.cpp](#strata-and-llamacpp) | Strata or llama.cpp for Qwen4-35B-A3B? | Strata in mmap mode: 1.4× generation, 1.7× prompt speed |
| [Serving](#serving) | How fast does the service start, and how large should the engine caches be? | First request in 8–51 s; 2048 MiB of cache RAM per engine |
| [A dense model in VRAM](#a-dense-model-in-vram) | How does a dense 9B model compare? | Same speed with thinking off, more tool errors, less RAM and CPU |

The first four studies ran on the current builds, llama.cpp b13712 and Strata v0.2.44. The other five ran on earlier builds, and still explain the defaults they set or record each update's self-test.

## Reference system

| Part | Value |
|---|---|
| CPU | AMD Ryzen 5 5600, 6 cores, 12 threads |
| RAM | 32 GB DDR4 (31 GiB usable) |
| GPU | AMD Radeon RX 6600 XT (gfx1032), 8176 MiB VRAM, PCIe 3.0 x8, Resizable BAR on |
| Storage | NVMe SSD on PCIe 3.0 x4, btrfs |
| Software | Fedora Linux 45, kernel 7.3, ROCm 7.2 (Fedora packages), Mesa 26.2.8 RADV, swap on zram only |
| Engines | llama.cpp b13597, b13683 and b13712 (ROCm; b13712 also Vulkan); Strata v0.2.40, v0.2.41 and v0.2.44 |
| Agent client | OpenCode 2.6.7 |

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
| [`python3 -m lmhost.study`](../src/lmhost/study.py) | The speed test over variants of the settings, in alternating order |
| [`python3 -m lmhost.report`](../src/lmhost/report.py) | Tables from a study's results |

Raw results are in [`benchmarks/results/`](../benchmarks/results/), one folder per study; [`summarize.py`](../benchmarks/scripts/summarize.py) and the `--summary` option of the Python modules print the tables from them ([development](development.md)). Each speed-test prompt starts with a random line, so the engines cannot reuse their prompt cache between requests.

### How a study runs

1. One unrecorded run of the first variant reads the model data from disk, so the first block does not run slower than the others.
2. Each block measures every variant once, and every second block reverses their order, so a slow change in temperature or system load affects all variants alike.
3. Before each run, the study reads the model's files into the page cache and starts the engine on a spare port while the service is stopped.
4. The first row of each result file records the conditions of the run: lmhost commit, settings, engine build, model file, kernel, ROCm and Mesa versions, GPU clock and temperature, free RAM and load.

Some studies place another program next to the engine:

| Load | Effect |
|---|---|
| Random RAM hold | Takes a given amount of RAM from the page cache, filled with random data that zram cannot compress |
| Compressible RAM hold | The same, with data that compresses like idle program memory |
| Re-access probe | Reads 64 MiB of the hold again every 10 s and records the time it takes (the re-access time) |
| CPU load | Runs a given number of busy processes and records their throughput |

### Statistics

| Value | Reported as |
|---|---|
| Speed | The median, with a 95 % interval of the mean; in a study, each block's mean is one value |
| Speed change | Faster or slower only when the two intervals do not overlap and the change exceeds three times the larger coefficient of variation of the two; otherwise within noise |
| Eval pass rate | The share of trials passed, with a 95 % interval from a bootstrap over tasks, since the trials of one task are not independent |
| Eval comparison | The paired difference in pass rate over the tasks two runs share |

### Noise

Two A/A studies measured each engine with the same settings as two variants, over 4 blocks. The coefficient of variation of the block means was below 1 % for Strata and below 0.4 % for llama.cpp (Qwen3.5-9B, [data](../benchmarks/results/aa-llama/)). The 10 % margin of the update self-test ([engine updates](#engine-updates)) is well above this noise.

<!-- report benchmarks/results/aa-strata -->
| Metric | Variant | Median | 95 % interval | Blocks | Against a |
|---|---|--:|---|--:|---|
| Generation tok/s | a | 38.4 | 37.9 to 38.9 | 4 | - |
| Generation tok/s | b | 38.1 | 37.6 to 38.7 | 4 | within noise |
| Prompt tok/s, 4,096 tokens | a | 849 | 841 to 860 | 4 | - |
| Prompt tok/s, 4,096 tokens | b | 850 | 839 to 864 | 4 | within noise |

| Variant | Peak VRAM MiB | Lowest free RAM MiB | Disk reads MiB per block | Needle | Tools |
|---|--:|--:|--:|--:|--:|
| a | 7,786 | 23,704 | 47 | - | - |
| b | 7,786 | 23,809 | 43 | - | - |
<!-- end report -->

## Current setup

### Vulkan and ROCm, model in VRAM

**Question:** which GPU backend runs a model that fits in VRAM faster and more reliably?

**Setup:** Qwen3.5-9B on llama.cpp b13712, built once for ROCm and once for Vulkan, with all layers on the GPU and 32,768 tokens of context. The study ran the full speed test, including a 30,000-token prompt, a needle search, tool calls and a six-turn conversation, over 3 blocks ([data](../benchmarks/results/llama-backend/)).

<!-- report benchmarks/results/llama-backend -->
| Metric | Variant | Median | 95 % interval | Blocks | Against rocm |
|---|---|--:|---|--:|---|
| Generation tok/s | rocm | 40.4 | 40.4 to 40.5 | 3 | - |
| Generation tok/s | vulkan | 30.3 | 29.8 to 30.8 | 3 | slower |
| Prompt tok/s, 4,096 tokens | rocm | 867 | 861 to 871 | 3 | - |
| Prompt tok/s, 4,096 tokens | vulkan | 667 | 659 to 674 | 3 | slower |
| Prompt tok/s, full context | rocm | 731 | 730 to 732 | 3 | - |
| Prompt tok/s, full context | vulkan | 566 | 565 to 567 | 3 | slower |
| Generation tok/s, full context | rocm | 34.4 | 34.4 to 34.5 | 3 | - |
| Generation tok/s, full context | vulkan | 27.2 | 27.0 to 27.4 | 3 | slower |
| First token s, later turns | rocm | 0.25 | 0.24 to 0.27 | 2 | - |
| First token s, later turns | vulkan | 0.56 | 0.47 to 0.71 | 3 | slower |

| Variant | Peak VRAM MiB | Lowest free RAM MiB | Disk reads MiB per block | Needle | Tools |
|---|--:|--:|--:|--:|--:|
| rocm | 7,551 | 23,849 | 13 | 6/6 | 12/12 |
| vulkan | 7,234 | 23,276 | 3 | 9/9 | 18/18 |
<!-- end report -->

**Findings:**
- ROCm generates about a third faster than Vulkan and reads prompts about 30 % faster.
- The ROCm build stopped with a GPU memory access fault once in every block, always during a long prompt or a multi-turn test; the Vulkan build completed every run.
- The fault remained with the prompt cache, context checkpoints, flash attention and memory mapping off, with a smaller batch, more free VRAM, no rocBLAS and four ROCm memory and copy settings changed; Strata never showed it on the same ROCm installation.
- An earlier `llama-bench` grid on b13597 found the backends within 10 % of each other, and the same fault in 3 of 9 runs at 8192 tokens of context ([data](../benchmarks/results/backend-comparison/)).

**Decision:** ROCm stays the default, for its speed here and with experts in RAM ([expert placement](#expert-placement-on-llamacpp)). `llama.backend = "vulkan"` avoids the fault with this model at about 75 % of the speed.

### Context size

**Question:** can Strata serve 131,072 tokens of context in 8 GB of VRAM, and with which KV cache format?

**Setup:** Strata v0.2.44 at 131,072 tokens of context, with an int8 and an fp16 KV cache, over 3 blocks of the full speed test. The full-context prompt has 120,845 tokens and takes about 150 s ([data](../benchmarks/results/kv-format/)).

<!-- report benchmarks/results/kv-format -->
| Metric | Variant | Median | 95 % interval | Blocks | Against int8 |
|---|---|--:|---|--:|---|
| Generation tok/s | int8 | 38.0 | 37.8 to 38.2 | 3 | - |
| Generation tok/s | fp16 | 38.4 | 37.5 to 39.3 | 3 | within noise |
| Prompt tok/s, 4,096 tokens | int8 | 860 | 859 to 861 | 3 | - |
| Prompt tok/s, 4,096 tokens | fp16 | 877 | 874 to 880 | 3 | faster |
| Prompt tok/s, full context | int8 | 808 | 776 to 831 | 3 | - |
| Prompt tok/s, full context | fp16 | 789 | 755 to 842 | 3 | within noise |
| Generation tok/s, full context | int8 | 32.6 | 32.0 to 33.4 | 3 | - |
| Generation tok/s, full context | fp16 | 31.6 | 30.1 to 33.7 | 3 | within noise |
| First token s, later turns | int8 | 0.29 | 0.29 to 0.29 | 3 | - |
| First token s, later turns | fp16 | 0.29 | 0.28 to 0.29 | 3 | within noise |

| Variant | Peak VRAM MiB | Lowest free RAM MiB | Disk reads MiB per block | Needle | Tools |
|---|--:|--:|--:|--:|--:|
| int8 | 7,888 | 22,139 | 5,396 | 9/9 | 18/18 |
| fp16 | 7,890 | 21,329 | 5,352 | 9/9 | 18/18 |
<!-- end report -->

**Findings:**
- Both formats fit and found every hidden code.
- fp16 read 4,096-token prompts 2 % faster; generation and full-context prompts were within noise.
- On Strata v0.2.41, the fp16 cache left room for 733 experts in VRAM against 2,050 with int8, and read prompts about a third slower ([data](../benchmarks/results/context/)); on v0.2.44 that gap is gone.

**Decision:** Strata runs with 131,072 tokens and an int8 KV cache by default (`strata.kv`), whose KV cache takes half the memory of an fp16 cache. The full context matters because OpenCode compacted a project review after a few files at 32,768 tokens. llama.cpp stays at 32,768 tokens, where it uses 7.0 GiB of VRAM.

### Coding agent evals

**Question:** does the model complete coding tasks through an agent, and what does thinking add?

**Setup:** 20 Python tasks in three tiers. Tier 1 holds 10 small tasks, such as fixing a failing test or renaming across files; tiers 2 and 3 hold 10 tasks that need several files, a ticket, a log or a traceback. `opencode run` gets each task twice through the service, in a fresh repository in a sandbox. Hidden checks test the requested change and the behavior that must stay the same ([data](../benchmarks/results/evals/)).

<!-- report benchmarks/results/evals -->
| Run | Tasks | Trials | Passed | 95 % interval | Every trial |
|---|--:|--:|--:|---|--:|
| strata-qwen4-35b-a3b-nothink | 20 | 40 | 72 % | 52 % to 88 % | 13 |
| strata-qwen4-35b-a3b-think | 20 | 40 | 88 % | 75 % to 98 % | 16 |
| llama-qwen3-5-9b-nothink | 20 | 40 | 72 % | 52 % to 90 % | 13 |
<!-- end report -->

**Findings:**
- Thinking raised the pass rate from 72 to 88 % and took about 2.8 times as long per task (median 88 s against 31 s); the gain came from tiers 2 and 3, with 17 of 20 trials passed against 11.
- With thinking off, Qwen4-35B-A3B on Strata and Qwen3.5-9B on llama.cpp passed the same share, with intervals too wide to separate them, and failed partly different tasks.
- Two checks were faulty, and the table counts their trials as failures: task 13's ticket did not name the fields that its check expects (all 6 trials failed), and task 19's hidden tests rejected a valid fix that removes a cache (1 trial with thinking off for each model).
- With both checks fixed, Qwen4-35B-A3B passed tasks 13 and 19 in 2 of 2 trials each with thinking off ([data](../benchmarks/results/evals-reruns/)).
- With thinking on, it passed task 13 in 1 of 2 trials and task 19 in 1 trial; the other task 19 trial never reached the model, because the connection between the sandbox and the service failed.
- With thinking off, the pass rate lies inside the 40–80 % range in which the evals can show a change in either direction.

**Decision:** the OpenCode entry offers both modes. Thinking off suits small tasks, and thinking on tasks across several files.

### Resource use

**Question:** do memory protection or CPU weights keep the engine fast while other programs use the machine?

**Setup:** Strata with the reference model next to another program, over 2 or 3 blocks of the short speed test. For memory, a compressible hold of 4 to 8 GiB, with and without memory protection: `MemoryLow` on the engine's slice, sized for its model data, and on the user's slices above it. Swappiness was 35 for the 4 and 8 GiB holds, where the 8 GiB study also compared 100 and 180, and 100 for 5 to 7 GiB ([4 GiB](../benchmarks/results/memory-protection/), [8 GiB](../benchmarks/results/memory-protection-8g/)). For CPU, 12 busy processes next to the engine, with its CPU and IO weights at 200 or 50 against 100 for other programs ([data](../benchmarks/results/cpu-weights/)).

<!-- report benchmarks/results/memory-protection-band -->
| Metric | Variant | Median | 95 % interval | Blocks | Against none-5 |
|---|---|--:|---|--:|---|
| Generation tok/s | none-5 | 31.1 | 22.3 to 39.4 | 3 | - |
| Generation tok/s | protected-5 | 29.9 | 27.8 to 32.9 | 3 | within noise |
| Generation tok/s | none-6 | 23.0 | 6.96 to 45.3 | 3 | within noise |
| Generation tok/s | protected-6 | 29.1 | 19.3 to 35.5 | 3 | within noise |
| Generation tok/s | none-7 | 27.9 | 19.5 to 34.3 | 3 | within noise |
| Generation tok/s | protected-7 | 28.2 | 18.9 to 35.0 | 3 | within noise |
| Prompt tok/s, 4,096 tokens | none-5 | 614 | 407 to 794 | 3 | - |
| Prompt tok/s, 4,096 tokens | protected-5 | 593 | 553 to 628 | 3 | within noise |
| Prompt tok/s, 4,096 tokens | none-6 | 612 | 485 to 796 | 3 | within noise |
| Prompt tok/s, 4,096 tokens | protected-6 | 557 | 479 to 668 | 3 | within noise |
| Prompt tok/s, 4,096 tokens | none-7 | 592 | 576 to 613 | 3 | within noise |
| Prompt tok/s, 4,096 tokens | protected-7 | 527 | 421 to 678 | 3 | within noise |

| Variant | Peak VRAM MiB | Lowest free RAM MiB | Disk reads MiB per block | Needle | Tools |
|---|--:|--:|--:|--:|--:|
| none-5 | 7,837 | 18,685 | 6,971 | - | - |
| protected-5 | 7,837 | 18,223 | 12,184 | - | - |
| none-6 | 7,837 | 17,593 | 6,011 | - | - |
| protected-6 | 7,837 | 17,367 | 17,505 | - | - |
| none-7 | 7,837 | 16,679 | 9,388 | - | - |
| protected-7 | 7,837 | 16,519 | 21,147 | - | - |

| Variant | Re-access median s | Re-access p95 s | CPU load Mops/s | OOM kills |
|---|--:|--:|--:|--:|
| none-5 | 0.27 | 1.21 | - | 0 |
| protected-5 | 0.15 | 0.31 | - | 0 |
| none-6 | 0.23 | 1.33 | - | 0 |
| protected-6 | 0.17 | 0.42 | - | 0 |
| none-7 | 0.26 | 1.23 | - | 0 |
| protected-7 | 0.17 | 0.59 | - | 0 |
<!-- end report -->

**Findings:**
- With 4 GiB held, the model data stayed in RAM, and the engine generated 37 tok/s with and without protection.
- With 5 to 7 GiB held, protection about doubled the engine's disk reads and kept the hold's memory in RAM instead, so the hold's slowest re-access times fell from about 1.2 s to 0.3–0.6 s; generation stayed within noise.
- With 8 GiB held and protection, swappiness 100 and 180 did not change the speed, and the hold's slowest re-access times rose from 0.22 s at 35 to 0.85–1.14 s.
- With 8 GiB held, the engine read 26–28 GiB per block in every variant and generated 22–24 tok/s, whatever the protection and swappiness.
- Next to 12 busy processes, the engine generated 16.7 tok/s with either weight, and the busy processes did the same work.

**Decision:** lmhost sets no memory protection and no CPU or IO weights. With swap on zram only, `lmhost doctor` recommends swappiness 100, at which Linux weighs swapping and dropping file data equally; no value between 35 and 180 changed the engine's speed.

## Earlier studies

These studies ran on earlier builds, named in each setup.

### Engine updates

**Question:** how much do engine releases change speed?

**Setup:** each update's self-test, which measures the current and the new build in the same run ([update flow](architecture.md#update-flow)).

| Update | Test model | Generation | Prompt |
|---|---|---|---|
| llama.cpp b13597 → b13683 | Qwen4-35B-A3B | 26.9 → 27.0 tok/s | 434 → 466 tok/s |
| llama.cpp b13683 → b13712 | Qwen3.5-9B | 40.4 → 40.4 tok/s | 878 → 881 tok/s |
| Strata v0.2.40 → v0.2.41 | Qwen4-35B-A3B | 40.2 → 39.5 tok/s | 735 → 853 tok/s |
| Strata v0.2.41 → v0.2.44 | Qwen4-35B-A3B | 36.6 → 37.1 tok/s | 684 → 723 tok/s |

**Result:** all four updates met the 90 % rule.

### Expert placement on llama.cpp

**Question:** where should the experts of a model larger than VRAM go, and which backend runs that layout best?

**Setup:** Qwen4-35B-A3B Q4_K_M is a mixture-of-experts model: each token uses 8 of 256 experts per layer. Its 40 layers hold 18.2 GiB of routed experts, and a 13.1 GiB embedding table is read from disk on demand. The runs used llama.cpp b13597 with all other tensors on the GPU. `--n-cpu-moe N` ("CPU layers") keeps the experts of the first N layers in RAM and puts the rest in VRAM; a larger ubatch reads prompts faster but needs a larger GPU buffer ([data](../benchmarks/results/moe-placement/)).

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

### Strata and llama.cpp

**Question:** does Strata run Qwen4-35B-A3B better than llama.cpp, and which of its expert modes suits a desktop machine?

**Setup:** [Strata](https://github.com/Niko1221/Strata) reads a converted model and keeps a cache of the most-used experts in VRAM. The other experts stay in RAM in one of two modes: arena mode copies all 18.2 GiB of them into RAM at load, and mmap mode reads them from the converted model through the page cache. The runs used Strata v0.2.40 and llama.cpp b13597 with the placement from [expert placement](#expert-placement-on-llamacpp), at 32,768 tokens of context ([data](../benchmarks/results/strata/)).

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

### Serving

**Question:** how fast does the service start, and how should the engine caches and the page cache be managed?

**Setup:** requests through the service ([architecture](architecture.md#service-units)), with Strata v0.2.40 and llama.cpp b13597. A 5,900-token prompt followed by 5 more turns tested the prompt cache ([data](../benchmarks/results/serving/)).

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

### A dense model in VRAM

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
