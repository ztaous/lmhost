# Guide

This guide covers installing lmhost, managing models and engines, running the service and connecting clients. The [configuration reference](configuration.md) lists every setting, and the [architecture](architecture.md) page describes how the parts work internally.

## Overview

A model is a GGUF file on disk. A preset is an entry in the settings file that describes how to serve one model: the file, the name that clients send, the engine, the context size, and whether the model can turn thinking off. One preset is selected at a time, and the service always serves the selected preset.

An engine is the inference server that runs the model. lmhost supports two: llama.cpp, which runs any GGUF model, and Strata, which runs one mixture-of-experts model, Qwen4-35B-A3B (the reference model), with most of its experts in RAM. lmhost builds each engine from source. The service uses each engine's current build, and the previous build stays available for rollback.

The service is a set of systemd user units. It keeps the API address open and starts the engine when a request arrives.

```
client ──► 127.0.0.1:8080 ──► engine (current build) ──► model of the selected preset
           systemd socket     started on the first request, stopped when idle
```

## Installing

lmhost needs Fedora Linux with systemd, an AMD GPU supported by ROCm, Python 3.14 or newer as `/usr/bin/python3`, and curl. The engines are compiled locally, which needs the ROCm build packages. lmhost does not run commands as root: `lmhost doctor` lists missing packages together with the `dnf` command that installs them. Other distributions need changes, because lmhost reads package versions with `rpm` and uses Fedora's ROCm paths.

The engine builds and their sources take about 3 GB of disk. The RAM a model needs depends on how much of it fits in VRAM; the reference model needs a machine with 32 GB.

### First install

```sh
git clone https://github.com/ztaous/lmhost.git && cd lmhost
./install.sh
lmhost doctor
lmhost model add ~/models/my-model.gguf --id my-model
lmhost model use my-model
lmhost engine install llama
```

`./install.sh` copies the tool to `~/.local/share/lmhost/app`, writes the `lmhost` command to `~/.local/bin`, and installs and starts the user units. The service runs the installed copy, not the repository. To install a newer version, run `git pull` and `./install.sh` again; `lmhost doctor` reports when the installed copy differs from the repository.

The engine self-test runs the model of a llama.cpp preset, so `lmhost engine install llama` comes after the preset exists. For a GPU outside the RX 6000 series, see [Other AMD GPUs](configuration.md#other-amd-gpus) before installing an engine.

### Strata and the reference model

A new settings file contains the preset `qwen4` for the reference model. The preset expects the file `~/models/Qwen/Qwen4/Qwen4-35B-A3B-Q4_K_M.gguf`. With the file in place, `lmhost engine install strata` builds Strata, converts the model into the layout Strata reads, and runs the self-test.

The converted model takes about 22 GB in `~/models/lmhost/strata/`, and the conversion starts only with at least 25 GiB free. A Strata update converts the model again only when Strata's conversion scripts change.

### Uninstalling

`lmhost uninstall` removes the service units, the `lmhost` command, the installed copy and an installed OpenCode entry. `lmhost uninstall --all` also removes the engine builds, the results, the logs and Strata's converted model. Both keep the settings file and the original model files.

## Models

`lmhost model add <file>` reads the GGUF file and writes a preset for it. The preset id comes from the model name stored in the file, and `--id` sets another. If the chat template can turn thinking off, the preset records it, and clients get a second model name with thinking off ([OpenCode](#opencode)).

A new preset uses llama.cpp with the model's trained context length, up to 32,768 tokens. The reference model gets Strata and 131,072 tokens instead, and `--engine llama` puts it on llama.cpp.

`lmhost model use <id>` selects a preset. If the selection changes, a loaded model is unloaded, and the next request loads the new one. The command reports when the preset's engine has no build yet, or when the reference model is not yet converted for Strata.

`lmhost model list` shows the presets, marks the selected one with `*`, and marks missing model files. `lmhost model remove <id>` deletes a preset and keeps the model file; it refuses to remove the selected preset. Presets can also be edited with `lmhost config edit`, and the [configuration reference](configuration.md#model-presets) lists their keys.

## Engines

llama.cpp runs a model that fits in VRAM entirely on the GPU, and keeps part of a larger model in RAM. Strata keeps most experts of the reference model in RAM, with the other weights and a cache of the most-used experts on the GPU ([Strata and llama.cpp](benchmarks.md#3-strata-and-llamacpp)).

`lmhost engine install <engine>` builds the version lmhost was tested with, or the release given with `--version`, and runs the self-test: a chat request, a tool call and a speed measurement with the model of a preset that uses the engine. The test takes about two minutes, and the API is unavailable meanwhile. If the test passes, the build becomes current.

`lmhost engine update` builds the newest release of each installed engine and tests it against the current build in the same run. The new build becomes current if its chat and tool call are correct and both its generation and prompt speeds reach at least 90 % of the current build's. Otherwise the current build stays, and the command prints the reason. After a change of `llama.backend`, the new build needs only a correct chat and tool call, since builds of different backends are not compared for speed.

`lmhost engine update --check` lists newer releases without building them. With the default `updates.check = "weekly"`, a timer runs this check once a week and shows a desktop notice when new releases exist.

After a ROCm update, `lmhost doctor` reports builds that were made with other ROCm packages, and `lmhost engine update <engine> --rebuild` builds the current version again.

`lmhost engine rollback <engine>` makes the previous build current again, without a test. `lmhost engine test` runs the self-test on the current build, and `lmhost engine list` shows all builds with their test results.

## Service

The API address is a systemd socket that stays open for the login session. The first request starts the engine with the selected preset. The request waits until the model is loaded, which takes from a few seconds to about a minute, depending on the model and whether its file is still in the page cache.

After 15 minutes without a request, the engine stops and frees its VRAM and RAM. `lmhost stop` does the same immediately, and `lmhost start` loads the model without waiting for a request.

`lmhost status` shows the state of the service, the selected preset, the engine builds, and the VRAM and RAM in use:

```
service    idle: the next request starts it
model      my-model: my-model on llama, 32768 tokens
llama      b13712-20261225-150827, commit 0376b39f91
strata     no build
API        http://127.0.0.1:8080/v1, unloads after 15min idle
VRAM       726 of 8176 MiB in use
model RAM  4.6 of 5.3 GiB of model data in RAM
```

While the engine runs, a `memory` row adds the RAM that the service uses and its memory pressure: the share of the last 10 seconds in which its processes waited for memory.

`lmhost logs` prints the service log, and `lmhost logs --engine` prints Strata's own log.

## Clients

The service implements the OpenAI chat completions API at `http://127.0.0.1:8080/v1`. Requests name the model with the preset's model name:

```sh
curl -s http://127.0.0.1:8080/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model": "my-model", "messages": [{"role": "user", "content": "Hello"}]}'
```

Only the selected preset answers requests. To serve another preset, select it with `lmhost model use` first.

### OpenCode

lmhost writes a provider entry for [OpenCode](https://opencode.ai) under the key `providers.lmhost`. The entry lists every preset as `lmhost/<name>`, and a preset that can turn thinking off also appears as `lmhost/<name>-nothink`:

| OpenCode model | Preset | Thinking | Output tokens reserved |
|---|---|---|---|
| `lmhost/<name>` | `thinking = true` | on | 8,192 |
| `lmhost/<name>-nothink` | `thinking = true` | off (`enable_thinking: false`) | 4,096 |
| `lmhost/<name>` | `thinking = false` | the model's default | 4,096 |

```sh
lmhost opencode             # print the entry
lmhost opencode install     # add or update it in the OpenCode config
lmhost opencode remove      # remove it
opencode service restart    # make OpenCode read its config again
```

OpenCode merges `~/.config/opencode/opencode.jsonc` and `~/.config/opencode/opencode.json`. `install` writes to the file that already holds the entry, otherwise to the only regular file of the two, and creates `opencode.json` when neither exists. It stops when both are regular files without the entry.

lmhost does not change a file that is a link, or any file in a folder that is a link; `lmhost opencode` prints the entry to add by hand. The [OpenCode entry](architecture.md#opencode-entry) section describes how the file is edited.

After `install`, the commands that change presets (`model add`, `model remove`, `config edit`) update the entry and print a reminder to restart OpenCode. `lmhost doctor` reports a missing entry, or one that differs from the settings.

## Resource use

An unloaded model uses no VRAM and no RAM. A loaded model fills most of the VRAM, and `lmhost stop` frees it for other programs. A model that fits on the GPU needs little RAM. Strata reads the reference model's experts from the page cache, the file data that Linux keeps in free RAM, and needs about 21 GiB of it for full speed.

When other programs take that RAM, Strata reads its experts from disk again and slows down, and requests still complete. The `model RAM` row of `lmhost status` shows how much of the model's data is in RAM. The [measurements](benchmarks.md#8-a-dense-model-in-vram) compare both cases.

With swap on zram only, `lmhost doctor` recommends `vm.swappiness = 100`. Linux then compresses idle program memory into zram as readily as it drops file data ([resource use](benchmarks.md#9-resource-use)).

Programs that keep every CPU thread busy slow the engine down: next to 12 busy processes, the reference model generated about 17 tok/s, against about 38 tok/s on an idle machine.

## Troubleshooting

`lmhost doctor` checks the service units, the engine builds, the model files, the system packages, the GPU, free disk space, the swap settings, the settings file, the installed copy and the OpenCode entry. Each problem comes with a command that fixes it.

If the engine fails to start, the request fails within about 10 seconds, and the next request starts the engine again. `lmhost logs` and `lmhost logs --engine` show the reason, and `lmhost engine test` checks whether the current build still answers correctly.

With some models, the ROCm build of llama.cpp can stop with `Memory access fault by GPU` during a request ([measurements](benchmarks.md#1-vulkan-and-rocm-model-in-vram)); the next request starts it again. A Vulkan build does not have this fault and runs at about 75 % of the ROCm speed: set `llama.backend = "vulkan"` and run `lmhost engine update llama --rebuild`.

To convert the reference model again, delete its folder in `~/models/lmhost/strata/` and run `lmhost engine install strata --version <current version>`.

## Command reference

| Command | Description |
|---|---|
| `lmhost status` | Show the selected preset, engine builds, API address, and VRAM and RAM use |
| `lmhost start` | Load the selected model now |
| `lmhost stop` | Unload the model and free the GPU |
| `lmhost logs [-f] [-n LINES] [--engine]` | Show the service log, or Strata's own log |
| `lmhost model [list]` | List the presets; `*` marks the selected one |
| `lmhost model add <file> [--id ID] [--engine strata\|llama]` | Write a preset from a GGUF model file |
| `lmhost model use <id>` | Select a preset |
| `lmhost model remove <id>` | Delete a preset; the model file stays |
| `lmhost engine [list]` | List the builds and their self-test results |
| `lmhost engine install <engine> [--version TAG]` | Build a version and make it current if it passes the self-test |
| `lmhost engine update [engine] [--rebuild] [--check]` | Build the newest release and make it current if it passes the self-test at 90 % of the current speed |
| `lmhost engine rollback <engine>` | Make the previous build current |
| `lmhost engine test [engine]` | Self-test the current build; by default, the selected preset's engine |
| `lmhost config [show]` | Print the settings in use |
| `lmhost config edit` | Edit the settings; they are checked and applied when the editor closes |
| `lmhost config path` | Print the settings file path |
| `lmhost opencode [show]` | Print the OpenCode provider entry |
| `lmhost opencode install` | Add or update the entry in the OpenCode config |
| `lmhost opencode remove` | Remove the entry from the OpenCode config |
| `lmhost doctor` | Check the setup and print a fix for each problem |
| `lmhost uninstall [--all]` | Remove lmhost and its service; `--all` also removes builds, results, logs and converted models |

`lmhost <command> --help` describes each command and its options.
