# Architecture

This page describes how lmhost works internally: the service units, the engine builds, the update flow and the OpenCode entry. The [guide](guide.md) covers the same parts from the user's side.

## Components

| Part | Role |
|---|---|
| `lmhost` | Command-line tool, Python standard library only |
| [llama.cpp](https://github.com/ggml-org/llama.cpp) | General engine (`llama-server`), built with HIP (ROCm) or Vulkan; runs any GGUF model |
| [Strata](https://github.com/Niko1221/Strata) | Engine for Qwen4-35B-A3B with its experts in RAM; reads a converted model |
| systemd user units | Open the API address, start the engine on the first request and stop it when idle |
| `~/.config/lmhost/config.toml` | The only settings file ([configuration](configuration.md)) |

## Boundaries

- One model runs at a time.
- lmhost runs without root access; the user runs the root commands that `lmhost doctor` prints.
- The service runs only during the user's login session.
- Engines change only through `lmhost engine install`, `update` and `rollback`; the weekly check only shows a notice.
- Model files are only read, never changed.
- In the OpenCode config, lmhost changes only `providers.lmhost`, and never writes through a link.

## Service units

```
client → lmhost.socket           listens on service.listen (default 127.0.0.1:8080)
       → lmhost-proxy.service    systemd-socket-proxyd; stops after service.idle_stop without a connection
       → lmhost-engine.service   lmhost serve, on the next port; stops when the proxy stops
```

The proxy and the engine run in `lmhost.slice`, which `lmhost status` reads for the memory use and memory pressure of the service.

The socket is always enabled. Its first connection starts the proxy, which starts the engine unit and forwards the connection once the engine's `/health` endpoint answers. The wait depends on the engine and on whether the model file is in the page cache ([serving](benchmarks.md#serving)).

If the engine fails to start, the pending request fails within about 10 seconds (`FlushPending=yes`). After a crash, the next request starts the engine again. When the proxy has had no connection for `service.idle_stop`, it exits, and systemd stops the engine with it.

With `updates.check = "weekly"`, `lmhost-update-check.timer` runs `lmhost engine update --check --notify` once a week.

## lmhost serve

The engine unit runs `lmhost serve`, which reads the settings, prepares the page cache, and then replaces itself with the current build of the selected preset's engine, so lmhost is not in the request path:

- llama.cpp: `llama-server` with the preset and the `[llama]` settings.
- Strata: Strata's server, with a JSON config written to `$XDG_RUNTIME_DIR/lmhost/strata.json`.

Before the engine starts, `lmhost serve` drops the other engine's model file from the page cache and reads its own file once. Strata reads its experts through the page cache, and generates about half as fast when the other file occupies it ([serving](benchmarks.md#serving)).

## Files

lmhost writes only to the paths below, to `$XDG_RUNTIME_DIR/lmhost/`, to the settings file when a command changes a setting, and to `providers.lmhost` in the OpenCode config.

```
~/.local/bin/lmhost             wrapper that runs the installed copy
~/models/lmhost/                Strata's converted models
~/.local/share/lmhost/
  app/                          installed copy and install.json
  builds/<engine>/<ref>-<time>/ one folder per build, with build-info.json
  builds/<engine>/current       link to the build the service runs
  builds/<engine>/previous      link to the build that current replaced
  src/                          git checkouts and build trees (a cache)
  results/{bench,eval}/         speed test and eval results
  logs/                         engine, self-test and eval logs
~/.config/systemd/user/lmhost*  service units
```

`app/install.json` records the repository path, the commit and a file hash of the installed copy, which `lmhost doctor` compares with the repository.

## Builds

llama.cpp is built with HIP for the [GPU target](configuration.md#gpu-target), or with Vulkan when `llama.backend = "vulkan"`, with library paths relative to the binary. Strata is built with HIP for the same target. A Strata build folder holds the engine binary, Strata's `terminal/` folder, its GGUF library, and a Python environment made from Strata's pinned requirements.

Each build folder has a `build-info.json`:

| Field | Contents |
|---|---|
| `engine`, `ref`, `commit`, `built` | The engine, its version and commit, and the build time |
| `backend` | `rocm` or `vulkan`; a record without it is a ROCm build |
| `gpu_target`, `rocm` | ROCm builds: the GPU target, which sets the HSA override the build runs with, and the ROCm package versions at build time |
| `mesa` | Vulkan builds: the Mesa version at build time |
| `conversion` | Strata builds: the id of the converted model the build reads |
| `selftest` | The result of the last self-test, with the conditions of the run |

`lmhost doctor` compares the ROCm package versions with the installed ones, the GPU target with the current one and the backend with the settings, and reports builds that need `lmhost engine update --rebuild`.

Strata's converted model is stored in `~/models/lmhost/strata/<model>/<conversion id>/`. The conversion id is a hash of Strata's conversion scripts, and builds with the same id share one converted model. `lmhost engine install strata` and `lmhost engine update strata` convert the model when the build's converted model is missing or incomplete.

## Update flow

`lmhost engine install` and `lmhost engine update` share these steps:

1. Choose the version (table below).
2. Build it into a new folder. An existing build of the same version, backend, GPU target and ROCm packages is reused instead, except with `--rebuild`; `install` of the current version reuses the current build.
3. For Strata, convert the model if the build's converted model is missing or incomplete.
4. Stop the service and run the [self-test](#self-test). `update` also tests the current build in the same run.
5. Make the new build current if it meets the [update rule](guide.md#updates). If the current build fails its own test or uses another backend than the settings, a passing new build replaces it without a speed comparison.
6. Remove builds beyond [`updates.keep_builds`](configuration.md#updates), and converted models that no remaining build uses.

| Command | Version |
|---|---|
| `install` | The given tag, or the tested version (llama.cpp b13712, Strata v0.2.44) |
| `update` | The newest release tag from `git ls-remote` (`bN` for llama.cpp, `vX.Y.Z` for Strata), without pre-releases |
| `update --rebuild` | The current version |

If the new build fails, the current build stays, and the command prints the reason and exits with status 1. A build held back for speed stays on disk: the next `update` tests it again, and `install --version <tag>` tests it and uses it if it passes.

`lmhost engine rollback` moves `current` back to `previous` without a test. The next `update` skips the release that the rollback left.

## Self-test

The self-test stops the service, including the socket, and starts the build with a test model. It sends a chat request, a tool call and two speed runs, and keeps the best generation and prompt speeds. If the socket was listening before the test, it starts again afterwards, and the next request loads the selected model.

During `update`, the current and the new build start in turn, in the order current, new, new, current, with one speed run per start. A change in GPU temperature or system load during the test then affects both builds alike. Each result in `build-info.json` includes a manifest of the run conditions: code, settings, model file, kernel, ROCm and Mesa versions, GPU clock and temperature, free RAM and load.

The test model is the selected preset if it uses the engine under test, otherwise the first preset that does. Without a llama.cpp preset, llama.cpp is tested with the selected model at a context of at most 32,768 tokens.

## OpenCode entry

`lmhost opencode install` edits OpenCode's JSONC config at the text level, with a small parser in `jsonc.py`. It replaces or inserts only `providers.lmhost`, removes `providers` when a removal leaves it empty, and keeps comments, formatting and line endings. It refuses a file with mixed line endings, a file it cannot parse, and a file or folder that is a link.

The result is parsed again before saving, then written atomically with the original file mode. The [guide](guide.md#opencode) describes which of OpenCode's two config files is written.

## Design choices

| Choice | Reason |
|---|---|
| Strata for Qwen4-35B-A3B, experts read through the page cache (mmap mode) | About 1.4× the generation and 1.7× the prompt speed of llama.cpp. In mmap mode, requests complete when other programs take RAM, while arena mode leaves too little RAM next to a desktop ([Strata and llama.cpp](benchmarks.md#strata-and-llamacpp)). |
| llama.cpp for all other models | Runs every GGUF model, on the GPU or partly in RAM |
| ROCm by default, Vulkan as a setting | ROCm generates 16–29 % faster with experts in RAM and about a third faster for a model in VRAM, and it reports out-of-memory errors instead of moving buffers to system memory ([expert placement](benchmarks.md#expert-placement-on-llamacpp)). Vulkan avoids a GPU memory fault that llama.cpp's ROCm build has with some models ([Vulkan and ROCm](benchmarks.md#vulkan-and-rocm-model-in-vram)) |
| 36 CPU layers and ubatch 2048 for Qwen4-35B-A3B on llama.cpp | Fastest generation that leaves VRAM for 32,768 tokens of context ([expert placement](benchmarks.md#expert-placement-on-llamacpp)) |
| GPU target detected, preferring tuned rocBLAS kernels of the family's first target over fallback kernels of the GPU's own | Fedora's rocBLAS has tuned kernels for gfx1030 but not for other RDNA2 targets such as the reference system's gfx1032, which runs gfx1030 code with `HSA_OVERRIDE_GFX_VERSION=10.3.0` ([reference system](benchmarks.md#reference-system)) |
| No CPU weights or memory protection for the engine | Neither kept the engine faster next to busy programs, and memory protection about doubled the engine's disk reads ([resource use](benchmarks.md#resource-use)) |
| systemd socket activation, no request router | systemd starts and stops the engine without a separate router process, and no VRAM is used while idle |
| 2048 MiB of cache RAM per engine | Holds two parked 30,000-token conversations; more would take page cache that the engines need ([serving](benchmarks.md#serving)) |
| Current and new build tested in alternating starts | Both run under the same settings, ROCm version and system load |
| Self-test before a build becomes current | An engine release can change speed or output ([engine updates](benchmarks.md#engine-updates)) |
| Weekly notice instead of automatic updates | The user decides when the engine changes |
