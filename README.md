# lmhost

lmhost serves local GGUF models through an OpenAI-compatible API on Linux machines with an AMD GPU. It manages the model presets, builds the inference engines from source, and runs the selected model as a systemd service that starts on the first request and stops when idle.

## Features

- The selected model loads on the first request and unloads after 15 minutes without one.
- Presets serve any GGUF model on [llama.cpp](https://github.com/ggml-org/llama.cpp), or the [reference model](#reference-setup) on [Strata](https://github.com/Niko1221/Strata) with its experts in RAM.
- A new engine build replaces the current one only after it passes a self-test, and the previous build stays for rollback.
- After `lmhost opencode install`, lmhost keeps an OpenCode provider entry in line with the presets.

## Requirements

- Fedora Linux with systemd and the ROCm build packages
- An AMD GPU supported by ROCm
- Python 3.14 or newer as `/usr/bin/python3`, and curl
- RAM to match the model; the reference model needs 32 GB
- About 3 GB of disk for the engines, plus the model files; Strata adds a 22 GB converted model

`lmhost doctor` lists missing packages with the command that installs them. The [guide](docs/guide.md#installing) covers the details and other distributions.

## Quick start

```sh
git clone https://github.com/ztaous/lmhost.git && cd lmhost
./install.sh
lmhost doctor
lmhost model add ~/models/my-model.gguf --id my-model
lmhost engine install llama
```

1. `install.sh` installs the `lmhost` command and the user service.
2. `lmhost doctor` checks the system and prints the command that installs each missing package. Run those commands before step 4. It also shows the GPU target that the engines are built for.
3. `lmhost model add` writes a preset for the model file. The first preset is selected.
4. `lmhost engine install llama` builds llama.cpp, which takes several minutes, and tests it with the model.

The service then answers on `http://127.0.0.1:8080/v1`:

```sh
curl -s http://127.0.0.1:8080/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model": "my-model", "messages": [{"role": "user", "content": "Hello"}]}'
```

The first request loads the model, and the reply arrives as a chat completion in JSON. The [guide](docs/guide.md) covers each step in detail. Its section [Strata and the reference model](docs/guide.md#strata-and-the-reference-model) covers the second engine.

## Usage

```sh
lmhost status               # selected preset, engine builds, API address, VRAM and RAM use
lmhost model list           # presets; * marks the selected one
lmhost start                # load the selected model now
lmhost stop                 # unload it and free the GPU
lmhost engine update        # build, test and switch to the newest engine releases
lmhost opencode install     # add the provider entry to the OpenCode config
```

The [guide](docs/guide.md) describes every command.

## Reference setup

The defaults and all measurements in this repo come from one machine:

| Part | Value |
|---|---|
| System | Fedora 45, Ryzen 5 5600, 32 GB DDR4, Radeon RX 6600 XT (8 GB) |
| Model | Qwen4-35B-A3B Q4_K_M: mixture of experts, 3 B of 35 B parameters active per token |
| Engine | Strata, experts in RAM, 131,072-token context |
| Speed | About 38 tokens per second generated, about 850 tokens per second for prompts |

Details are in [benchmarks](docs/benchmarks.md).

## Documentation

- [Guide](docs/guide.md): installing, models, engines, the service and clients
- [Configuration](docs/configuration.md): every setting and preset key
- [Architecture](docs/architecture.md): how the service, builds and updates work
- [Benchmarks](docs/benchmarks.md): measurements of the reference setup
- [Development](docs/development.md): tests and tools

## Credits

lmhost builds [llama.cpp](https://github.com/ggml-org/llama.cpp) and [Strata](https://github.com/Niko1221/Strata) from their upstream repositories. The reference model is from [Qwen](https://github.com/QwenLM). The coding-agent evals in the benchmarks run through [OpenCode](https://opencode.ai).

## License

[MIT](LICENSE)
