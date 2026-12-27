# Configuration

All settings live in `~/.config/lmhost/config.toml`; `lmhost config path` prints the path. Missing keys use their defaults, and `lmhost config show` prints the values in use. The defaults suit the [reference setup](../README.md#reference-setup), an 8 GB GPU with 32 GB of RAM, and [benchmarks](benchmarks.md) describes how they were chosen.

## Editing

`lmhost config edit` opens the file in the editor. A new file lists every setting with its default as a comment; removing the `# ` activates a setting.

When the editor closes, lmhost checks the file. If it is not valid, lmhost prints the error; Enter opens the editor again, and Ctrl-C discards the changes. A valid file takes effect as follows:

- A changed `[service]` setting or `updates.check` rewrites the systemd units.
- A changed `[service]` setting, selected preset or engine setting unloads a loaded model.
- An installed OpenCode entry is updated; without one, lmhost reports when the entry has changed.

## Settings

| Setting | Default | Description |
|---|---|---|
| `model` | `""` | The selected [preset](#model-presets). Without it, the first preset. |

### `[service]`

| Setting | Default | Description |
|---|---|---|
| `listen` | `"127.0.0.1:8080"` | Address of the API. The engine listens on the next port. |
| `idle_stop` | `"15min"` | Time without a request before the model unloads, such as `900s` or `1h` |

### `[strata]`

| Setting | Default | Description |
|---|---|---|
| `kv` | `"int8"` | KV cache format, `int8` or `fp16`. int8 takes half the memory ([context test](benchmarks.md#context-size)). |
| `cache_mib` | `2048` | RAM for Strata's conversation cache, which keeps earlier conversations |
| `extra_args` | `[]` | Extra arguments for the Strata engine |

### `[llama]`

| Setting | Default | Description |
|---|---|---|
| `backend` | `"rocm"` | GPU backend for new llama.cpp builds: `rocm` or `vulkan`. After a change, `lmhost engine update llama --rebuild` builds it; `lmhost doctor` reports a build of the other backend. |
| `ubatch` | `2048` | Prompt batch size, at least 1 |
| `threads` | `"auto"` | CPU threads, at least 1. `"auto"` lets llama.cpp use the physical cores. |
| `cache_ram_mib` | `2048` | RAM for llama.cpp's prompt cache (`--cache-ram`) |
| `extra_args` | `[]` | Extra arguments for `llama-server` |

### `[gpu]`

| Setting | Default | Description |
|---|---|---|
| `build_target` | `"auto"` | GPU target that new ROCm builds are made for ([GPU target](#gpu-target)) |
| `hsa_override` | `"auto"` | Value of `HSA_OVERRIDE_GFX_VERSION` for the ROCm builds; an empty string sets nothing ([GPU target](#gpu-target)) |

### `[updates]`

| Setting | Default | Description |
|---|---|---|
| `check` | `"weekly"` | `weekly` shows a desktop notice when new engine releases exist; `off` disables it |
| `keep_builds` | `2` | Builds kept per engine, at least 2. Removal skips the current build, the previous build and the build just tested. |
| `pin_llama` | `""` | Release tag to hold llama.cpp at; while set, `lmhost engine update` skips llama.cpp |
| `pin_strata` | `""` | Release tag to hold Strata at; while set, `lmhost engine update` skips Strata |

## Model presets

Each preset is a `[models.<id>]` table, and `model = "<id>"` selects one. `lmhost model add` writes presets, and the [guide](guide.md#models) describes the model commands.

```toml
model = "my-model"

[models.qwen4]
file = "~/models/Qwen/Qwen4/Qwen4-35B-A3B-Q4_K_M.gguf"
name = "qwen4-35b-a3b"
engine = "strata"
context = 131072
thinking = true
cpu_moe_layers = 36   # used only with engine = "llama"

[models.my-model]
file = "~/models/my-model.gguf"
engine = "llama"
context = 32768
thinking = true
cpu_moe_layers = "auto"
```

| Key | Default | Description |
|---|---|---|
| `file` | required | Path of the GGUF model file |
| `name` | the id | Model name that clients send |
| `engine` | required | `llama` (llama.cpp) or `strata`. Strata runs only Qwen4-35B-A3B Q4_K_M. |
| `context` | `32768` | Context size in tokens, at least 512 |
| `thinking` | `false` | `true` if the chat template can turn thinking off (`enable_thinking`); adds the `-nothink` model to the OpenCode entry |
| `cpu_moe_layers` | `"auto"` | llama.cpp only: number of layers whose experts stay in RAM (`--n-cpu-moe`) |

## Layer placement on llama.cpp

With `cpu_moe_layers = "auto"`, llama.cpp places a model to fit the VRAM: all of a model that fits goes on the GPU, and part of a larger model stays in RAM. A number keeps the experts of that many layers in RAM. Fewer layers in RAM generate faster but need more VRAM, and a measured value can be faster than `"auto"`. For Qwen4-35B-A3B on an 8 GB GPU, 36 layers was the fastest setting that leaves room for 32,768 tokens of context ([expert placement](benchmarks.md#expert-placement-on-llamacpp)); `lmhost model add --engine llama` uses it for that model.

To set the number of GPU layers for a dense model, add `"-ngl", "<N>"` to `llama.extra_args`. A GPU with more VRAM fits more experts, so a lower `cpu_moe_layers` is faster there.

## GPU target

With `build_target = "auto"`, lmhost reads the GPU's target from the kernel and checks which targets Fedora's rocBLAS has kernels for. Tuned kernels are faster than rocBLAS's generic fallback kernels, so the first match in this order is the build target:

| Order | rocBLAS has | Build target | Example |
|---|---|---|---|
| 1 | Tuned kernels for the GPU's own target | The GPU's own target | gfx1100 |
| 2 | Tuned kernels for the first target of the GPU's family | The family's first target | gfx1032 and gfx1031 use gfx1030 |
| 3 | Fallback kernels for the GPU's own target | The GPU's own target | gfx1200 |

If none matches, `lmhost doctor` reports that Fedora's rocBLAS has no kernels for the GPU. With `hsa_override = "auto"`, each ROCm build runs with the override that matches the target it was made for: none for the GPU's own target, and the target's version, such as 10.3.0 for gfx1030, otherwise.

`lmhost doctor` shows the GPU, the build target and the override. To set them by hand, set both `gpu.build_target` and `gpu.hsa_override`, then run `lmhost engine update <engine> --rebuild` for each engine that is already built. Vulkan builds use neither setting.
