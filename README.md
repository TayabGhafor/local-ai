# local-ai

**Set up AI models on your own computer and use them in [OpenCode](https://opencode.ai), with one simple command.**

You download a model file. `local-ai` installs it in LM Studio, Ollama or llama.cpp, picks settings that suit your computer, starts it, and connects it to OpenCode.

- **Private:** models run on your computer, and `local-ai` warns you if other devices can reach them.
- **Simple:** choose from lists, or type one command.
- **Made for Linux, macOS and Windows.** See [how it's tested](#how-its-tested).
- **One file:** it only needs Python 3.8 or newer.

## Quick start

**1. Install these first**

- An app that runs models: [LM Studio](https://lmstudio.ai) (easiest), [Ollama](https://ollama.com/download) or [llama.cpp](https://github.com/ggml-org/llama.cpp). Open it once.
- [OpenCode](https://opencode.ai) version 2.
- A model file ending in `.gguf`, for example from [Hugging Face](https://huggingface.co/models?library=gguf).

**2. Install the command (first time only)**

Download this repository, open a Terminal in its folder, and run:

```bash
python3 setup-local-ai.py     # Linux, macOS
py setup-local-ai.py          # Windows
```

**3. Set everything up**

```bash
local-ai llm-setup            # install your model file and start it
local-ai setup open-code      # connect it to OpenCode
local-ai health               # check that everything works
```

Restart OpenCode and choose the model whose name ends in **(local)**.

**From then on, just type `local-ai`.** It starts the model you used last and shows a menu.

## Commands

### Every day

| Command | What it does |
|---|---|
| `local-ai` | Starts your last model and shows a menu |
| `local-ai start` | Starts a model; choose from a list if you have several |
| `local-ai stop` | Stops a model; choose one or `all` if several are running |
| `local-ai clear-memory` | Stops every model and gives the memory back |

### Set up

| Command | What it does |
|---|---|
| `local-ai llm-setup` | Installs a model file: choose one it finds, or paste its path |
| `local-ai setup open-code` | Connects your models to OpenCode with recommended settings |
| `local-ai tune` | Resets your models in OpenCode to the recommended settings |
| `local-ai enable background` | Starts your model each time you log in |
| `local-ai disable background` | Turns that off |

### Check

| Command | What it does |
|---|---|
| `local-ai health` | Checks everything and says how to fix problems |
| `local-ai status` | Shows what's running |
| `local-ai test` | Checks that the model answers and can use tools |
| `local-ai open-code status` | Checks the connection to OpenCode |
| `local-ai open-code test` | Gets a real answer through OpenCode |
| `local-ai list` | Shows your computer and all your models |
| `local-ai recommend` | Suggests the best model and settings for each job |

### Help

| Command | What it does |
|---|---|
| `local-ai menu` | Shows the menu |
| `local-ai guide` | Shows the full guide |
| `local-ai help COMMAND` | Explains one command |
| `local-ai uninstall` | Removes the command; your models and settings are kept |

### Options

| Option | What it does |
|---|---|
| `--alongside` | With `start` or `llm-setup`: keeps other models running, if they fit in memory |
| `--runner APP` | With `llm-setup`: `lmstudio`, `ollama` or `llamacpp` |
| `--no-start` | With `setup open-code`: doesn't start a model |
| `--include-big` | Allows a model that looks too big (it can freeze your computer) |
| `--port N` | Also looks for a model app on this port |
| `--yes` | Asks no questions and uses the recommended choices |

## Choose a model for the job

You can describe what you want instead of naming a model:

```bash
local-ai start code
local-ai start "explain this screenshot"
local-ai recommend "find security problems in my login page"
```

The jobs are `code`, `security`, `plan`, `images` and `quick`. It matches words in your request, then weighs each model's size, abilities and likely speed on your computer. That's a good guess, not a guarantee. It never switches models by itself while you chat.

## Supported model apps

| App | Finds models | Installs files | Starts and stops |
|---|:-:|:-:|:-:|
| LM Studio | ✅ | ✅ | ✅ |
| Ollama | ✅ | ✅ | ✅ |
| llama.cpp (`llama-server`) | ✅ | ✅ | ✅ |
| Jan, vLLM, KoboldCpp, GPT4All and similar | ✅ while running | – | – |

For apps in the last row, start the model in the app. `local-ai` then connects it to OpenCode.

## How it chooses settings

- **Size limit:** about 65% of memory on a Mac, graphics memory minus 2 GB on a separate card, or half of the memory otherwise.
- **Conversation size:** 32,768 tokens on a normal processor, more on a big graphics card. OpenCode needs at least 16,384.
- **Graphics:** uses a separate card or Apple chip, and avoids slower built-in graphics.
- **Answer style:** uses the settings published by the maker for well-known model families.

## What it changes on your computer

| What | Where |
|---|---|
| The command | `~/.local/bin/local-ai` and `~/.local/share/local-ai`, or `%LOCALAPPDATA%\local-ai` on Windows |
| Your PATH | One marked line in your shell's start-up file, or your user PATH on Windows; only if needed |
| Its own notes | `~/.config/local-ai` |
| OpenCode settings | `~/.config/opencode`. It makes a backup before adding or resetting models |
| Start at login | Only if you turn it on |

It never needs administrator rights, and it keeps your original model files.

## Safety

- If you have no permission settings, `local-ai setup open-code` makes OpenCode ask before it runs commands, changes files or goes online.
- Read every approval prompt, especially with uncensored models.
- Only security-test apps you own or have permission to test.
- Models can be wrong. Check their answers yourself.

## Good to know

- Without a graphics card, the first reply in OpenCode can take 10 minutes or more.
- LM Studio must be able to run without its window for background start. `local-ai` tells you if that needs turning on.
- Separate picture add-ons (`mmproj` files) aren't installed. To use one, add the model inside your model app.

## How it's tested

| System | Tested so far |
|---|---|
| Linux | For real, with LM Studio, Ollama and llama.cpp, including answers through OpenCode. Start at login was tested by running its start-up command, not by restarting a computer |
| macOS, Windows | **Simulated only.** It hasn't run on a real Mac or Windows computer yet, so please report any problems |

This repository also has an automatic GitHub check (`.github/workflows/check.yml`) that runs the script on real Linux, macOS and Windows machines. It hasn't completed a run yet.

To run the simulated tests yourself: `python3 tests/test_local_ai.py`

## Guides

- [Full setup guide](Local-LLM-Setup-Guide.md)
- [Everyday use, with prompts to copy](How-To-Use-Your-Local-Model.md)
