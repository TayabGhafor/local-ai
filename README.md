# local-ai

**Set up AI models on your own computer and use them in [OpenCode](https://opencode.ai) and your code editor, with one simple command.**

`local-ai setup` downloads a model that suits your computer, starts it, and connects it to OpenCode and your code editor. You can also use your own model files with LM Studio, Ollama or llama.cpp. You can also chat and [make pictures](#make-pictures) in the Terminal.

- **Private:** models run on your computer unless you add `--online` to make pictures faster, and `local-ai` warns you if other devices can reach them.
- **Simple:** choose from lists, or type one command.
- **Made for Linux, macOS and Windows.** See [how it's tested](#how-its-tested).
- **One file:** it only needs Python 3.8 or newer.

**Website:** [tayabghafor.github.io/local-ai](https://tayabghafor.github.io/local-ai/)

## Quick start

**1. Install the command (first time only)**

You need Python 3.8 or newer. [Download local-ai](https://github.com/TayabGhafor/local-ai/archive/refs/heads/main.zip), unzip it, open a Terminal in its folder, and run:

```bash
python3 setup-local-ai.py     # Linux, macOS
py setup-local-ai.py          # Windows
```

The first time, it lists what it will change and asks you to type `yes`. It doesn't need administrator (root) rights, so don't use `sudo`. In a script, add `--yes` to accept.

**2. Set everything up**

```bash
local-ai setup
```

It suggests a free model that suits your computer, shows the sizes, and asks before it downloads anything. Then it starts and tests the model, and connects [OpenCode](https://opencode.ai) (version 2) and the code editors you choose. See [what it downloads](#what-local-ai-setup-downloads).

**Already have a model file?** Use these instead. You need [LM Studio](https://lmstudio.ai), [Ollama](https://ollama.com/download) or [llama.cpp](https://github.com/ggml-org/llama.cpp) for this.

```bash
local-ai llm-setup            # install your .gguf file and start it
local-ai setup open-code      # connect it to OpenCode
local-ai health               # check that everything works
```

In OpenCode, choose the model whose name ends in **(local)**. Restart OpenCode if you don't see it.

**From then on, just type `local-ai`.** It starts the model you used last and shows a menu.

## Commands

### Every day

| Command | What it does |
|---|---|
| `local-ai` | Starts your last model and shows a menu |
| `local-ai start` | Starts a model; choose from a list if you have several |
| `local-ai stop` | Stops a model; choose one or `all` if several are running |
| `local-ai run` | Opens a chat for text models, or the picture maker for picture models |
| `local-ai image` | Makes a picture from your description |
| `local-ai image --online` | Makes it much faster with a Google graphics card. [Not private](#faster-pictures-with-google-colab) |
| `local-ai online stop` | Switches that Google card off |
| `local-ai clear-memory` | Shows how much memory your models use, stops them all, and shows the free memory before and after |

### Set up

| Command | What it does |
|---|---|
| `local-ai setup` | Does everything in one go: gets a model that suits your computer, then connects OpenCode and your code editors |
| `local-ai llm-setup` | Installs a model file: choose one it finds, or paste its path |
| `local-ai setup open-code` | Connects your models to OpenCode with recommended settings |
| `local-ai ide` | Connects your model to VS Code, Cursor, Antigravity and [other code editors](#use-it-in-your-code-editor) |
| `local-ai setup images` | Downloads the picture model and adds `/image` to OpenCode |
| `local-ai setup online` | Signs you in to Google Colab for `--online` |
| `local-ai delete [MODEL\|all]` | Deletes a model and all its files for good. It shows what will go and asks first |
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
| `local-ai update` | Updates local-ai to the newest version |
| `local-ai --version` | Shows your version and what's new |
| `local-ai guide` | Shows the full guide |
| `local-ai help COMMAND` | Explains one command |
| `local-ai uninstall` | Removes the command; your models and settings are kept |

### What the answers look like

Every command says what happened and what to do next. For example, `local-ai health`:

```text
Model apps
  ✓ LM Studio     on, only reachable from this computer
  ○ Ollama        not installed

Models
  ✓ Installed     1
  ! Running       my-model with room for 8,192 tokens, too small for OpenCode

! Found 1 warning

How to fix it
  local-ai start "my-model"   Fixes: Running
```

`✓` means fine, `!` means worth fixing, `✗` means broken, and `○` means off or not used. Colours are used where the Terminal supports them. To turn them off, set `NO_COLOR=1`.

Slow commands show a loader with the time so far. Once `local-ai` has seen how long something takes on your computer, it also shows the time left and when it should be ready.

If you mistype a command, it suggests the closest one.

While a command works, a moving line shows what it's doing, the time so far and, when it can be estimated, the time left:

```text
  ✳ Loading lfm2.5-24b-a2b-uncensored… (0:02, about 0:10 left, Ctrl+C to stop)
    ███░░░░░░░░░░░░░░░░░░░░░  15%  ready around 18:20
```

### Updates

`local-ai update` downloads the newest version from GitHub, checks that it runs on your computer, and only then replaces the old one. Your models and settings are kept. Only `local-ai update`, `local-ai setup`, `local-ai setup images`, `local-ai ide` and `--online` go online, and it never checks for updates by itself.

### Options

| Option | What it does |
|---|---|
| `--alongside` | With `start` or `llm-setup`: keeps other models running, if they fit in memory |
| `--runner APP` | With `setup` or `llm-setup`: `lmstudio`, `ollama` or `llamacpp` |
| `--no-start` | With `setup open-code`: doesn't start a model |
| `--include-big` | Allows a model that looks too big (it can freeze your computer) |
| `--port N` | Also looks for a model app on this port |
| `--background` | With `image`: makes the picture in the background |
| `--online` | With `image`: uses a Google graphics card (faster, not private) |
| `--yes` | Asks no questions and uses the recommended choices |

## What `local-ai setup` downloads

It uses the models and apps you already have first. If something is missing, it gets:

- **llama.cpp** (about 13 to 33 MB), the free program that runs models, but only if you have no LM Studio, Ollama or llama.cpp.
- **One model**, from [Unsloth's pages on Hugging Face](https://huggingface.co/unsloth). You choose from those that fit, and all of them have the Apache 2.0 licence:

| Model | Download | Usually suggested for |
|---|---|---|
| Qwen3.5 2B | 1.3 GB | 6 GB of memory. Simple questions only |
| Qwen3.5 4B | 2.7 GB | 8 to 16 GB of memory |
| Qwen3.5 9B | 5.7 GB | 16 GB of memory with an 8 GB or bigger graphics card, or a Mac with 16 GB |
| Gemma 4 26B A4B | 13.6 GB | 32 GB of memory, or a Mac with 24 GB |
| Qwen3.6 35B A3B | 22.1 GB | 48 GB of memory, or a Mac with 36 GB |

It keeps 10 GB of your disk free, checks every download for damage, and checks that enough memory is free before it starts. If it's cut off, run it again: it carries on where it stopped. With `--yes`, it takes the recommended model and connects OpenCode, but leaves your code editors alone.

## Make pictures

```bash
local-ai setup images                      # first time only: up to 9.9 GB
local-ai image                             # answer a few questions
local-ai image "a red bicycle by a lake"   # start with your description
```

Describe your picture, and `local-ai` suggests a type, look, angle, light, shape and size. Change any line, then press Enter:

```text
  1  Type        Photo
  2  Look        Cinematic
  3  Angle       Eye level
  4  Light       Golden sunset
  5  Shape       Square (1:1)
  6  Size        Small, 512 x 512 dots, about 11 minutes
  7  Text in it  None

  Enter make it   1-7 change a line   d new description   q cancel
```

While it draws, you see the step, time so far, time left and finish time. Then the picture appears in the Terminal, and the full version is saved in `Pictures/local-ai`.

- **In OpenCode:** type `/image a red bicycle by a lake`. OpenCode asks for your approval first. The picture is made in the background, so follow it with `local-ai status`.
- **In scripts:** set everything yourself, such as `--type cartoon --look minimal --angle close-up --light studio --shape wide --size medium --seed 5 --output cat.png`. See `local-ai help image`.
- **Speed:** On a laptop with an Intel i7-8665U and no graphics card, a small picture took about 11 minutes with the laptop plugged in. Bigger pictures take much longer.
- **Memory:** about 6 GB should be free for a small picture, 7 GB for medium and 11 GB for large.

It uses [Qwen Image 2.1 Turbo](https://huggingface.co/unsloth/Qwen-Image-2.1-Turbo-GGUF) with [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp), because LM Studio, Ollama and llama.cpp can't make pictures. If LM Studio already has a matching text reader (Qwen3-VL 8B), it's reused and the download is 4.9 GB. There's no version for Intel Macs or ARM computers running Linux or Windows.

### Faster pictures with Google Colab

If your computer is slow, `--online` draws the picture on a graphics card in your own [Google Colab](https://colab.research.google.com) account:

```bash
local-ai setup online                              # first time only: sign in
local-ai image "a red bicycle by a lake" --online
local-ai online stop                               # switch the card off early
```

| Picture | Laptop without a graphics card | `--online`, once the card is on |
|---|---|---|
| Small (512 x 512) | About 11 minutes | About 30 seconds |
| Large (1024 x 1024) | About an hour (estimate) | About 1 minute 40 seconds |

Measured with an Intel i7-8665U laptop and Colab's T4 card. The first picture takes about 3 minutes longer, because the card has to get the model.

- **Not private:** your description and picture go through Google. Without `--online`, nothing changes and everything stays on your computer.
- **Cost:** it uses your Colab compute units, about 1 to 2 an hour while the card is on. The card switches itself off after 10 minutes without a picture. Google AI Pro includes 200 units a month.
- **Your other Colab work is safe:** `local-ai` only uses and stops its own card.
- **Cards aren't guaranteed.** If none is free, it says so, and you can try later or make the picture on your computer.
- **The sign-in allows more than this needs,** including Google Cloud. That's how [Google's tool](https://github.com/googlecolab/google-colab-cli) works; `local-ai` only uses Colab. To sign out: `~/.local/share/local-ai/colab/bin/colab logout`
- **Rules:** [Colab's rules](https://research.google.com/colaboratory/faq.html) apply (no deepfakes, for example), and the model's [licence](https://huggingface.co/Qwen/Qwen-Image-2.1-Turbo/blob/main/LICENSE) allows only non-commercial research and evaluation.
- Works on Linux and macOS with Python 3.12 or newer, not on Windows.

### The `colab image` command

`colab-image.py` is a separate script that does all of this from one screen. It starts the Google card in the background while you choose, then copies each picture to your computer as soon as it's finished. Install it once, from this folder:

```bash
python3 colab-image.py
```

Then:

| Command | What it does |
| --- | --- |
| `colab image` | Choose the quality, style, person, light, shape, 1 to 8 pictures and the Google card with the arrow keys |
| `colab image "a red bicycle by a lake" --quality high --style anime --count 4 --yes` | The same without questions |
| `colab status` | Shows whether the card is on and how many units are left |
| `colab stop` | Switches the card off now. Ctrl+C while drawing also does this |
| `colab help` | Shows every choice |
| `colab uninstall` | Removes the command and keeps your pictures |

| Quality | Square size | Drawing time on an L4 card | On a T4 card |
| --- | --- | --- | --- |
| Draft | 512 x 512 | 8 seconds | 15 seconds |
| Standard | 768 x 768 | about 15 seconds (estimate) | about 40 seconds (estimate) |
| High | 1024 x 1024 | 33 seconds | 84 seconds |
| Ultra | 1536 x 1536 | 80 to 90 seconds | about 4 minutes (estimate) |

**Google card:** *Automatic* takes an L4 if one is free, otherwise a T4. If you choose *L4* or *T4* (`--card l4`), it only uses that one. Changing cards takes about 3 minutes, because the new card has to get the model. L4 cards are often all in use; the screen then tells you, and you can try again or choose T4. The time shown improves as the command learns your real times. Everyone chosen under Person is drawn as an adult, and descriptions that mix sexual words with words for children are refused. Linux and macOS only (macOS is untested). `local-ai update` doesn't update this script: download the newest files and run `python3 colab-image.py` again.

## Choose a model for the job

You can describe what you want instead of naming a model:

```bash
local-ai start code
local-ai start "explain this screenshot"
local-ai recommend "find security problems in my login page"
```

The jobs are `code`, `security`, `plan`, `images` and `quick`. It matches words in your request, then weighs each model's size, abilities and likely speed on your computer. That's a good guess, not a guarantee. It never switches models by itself while you chat.

## Use it in your code editor

```bash
local-ai ide                    # finds your editors and lets you choose
local-ai ide cursor             # connect this one
local-ai ide all                # connect all of them
local-ai ide remove             # disconnect an editor
```

It adds [Continue](https://github.com/continuedev/continue), a free and open-source chat add-on, to the editor (about 240 MB each) and connects it to your model. Then open the Continue icon in the editor's side bar. No account or API key is needed.

| Editor | How it connects |
|---|---|
| VS Code, Cursor, Antigravity IDE | Automatic. See [how it's tested](#how-its-tested) |
| VS Code Insiders, Windsurf, VSCodium | Automatic, in the same way, but not tested yet |
| Zed, JetBrains | By hand. `local-ai ide` tells you where to click, because they have their own LM Studio setting |

- **Chat** answers questions. **Agent** can also read and change your files, and shows each change for you to accept or reject. Wait until you see the red and green lines before you accept: if you accept sooner, nothing changes, even though Continue says it edited the file.
- The model has to be running. After a restart, type `local-ai start`.
- Without a graphics card, the first answer can take a minute or two. Later ones are quicker.
- Continue uses the keys `Ctrl+L` and `Ctrl+I`. In some editors, those will open Continue instead of the editor's own AI.
- Your editor's own settings and its own AI (Copilot, Cursor, Gemini) are kept. That AI still works online, so use Continue for private work.
- Continue's makers released a final version in 2026 and no longer update it. It works today, but a future editor update could break it.
- Why not the editor's own chat? Cursor sends requests through its servers, and Antigravity's model list is fixed. VS Code's chat can use local models, but it sends about nine times more instructions, which takes many minutes to read without a graphics card.

## Delete a model

```bash
local-ai delete                 # choose from a list
local-ai delete qwen            # a model with this in its name
local-ai delete picture-maker   # the files local-ai downloaded to make pictures
local-ai delete all             # every model
```

- It lists the files and the space you get back. Nothing is deleted until you type `delete` (or `delete all`), and it can't be undone.
- If the file you first downloaded is still in Downloads, Desktop or Documents, it asks about that one separately. It often shares its disk space with the installed model, so the space only comes back when both are gone.
- It stops the model first, and removes it from OpenCode's list after making a backup of the settings.
- It never runs without a person at the keyboard, so `--yes` doesn't work here.
- Models in LM Studio, Ollama and llama.cpp can be deleted. For other apps, use the app itself.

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
| Models and llama.cpp from `local-ai setup` | `~/.local/share/local-ai/models` and `llama.cpp` next to it, or in `%LOCALAPPDATA%\local-ai` on Windows. Models go into LM Studio or Ollama instead if you have them |
| The picture model | `~/.local/share/local-ai/images`, or `%LOCALAPPDATA%\local-ai\images` on Windows. Only if you set it up |
| Google's Colab tool | `~/.local/share/local-ai/colab`. Only if you set up `--online` |
| Your pictures | `Pictures/local-ai`, or the current folder when used from OpenCode or a script |
| OpenCode settings | `~/.config/opencode`. It makes a backup before adding or resetting models |
| Code editors | The Continue add-on in the editors you choose, and `~/.continue/models/local-ai.yaml`. Only if you use `local-ai ide`. Continue keeps your chats in `~/.continue`, also after `local-ai ide remove` |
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
- Only the picture model above is supported. Other picture or video models can't be used.
- Separate picture add-ons (`mmproj` files) aren't installed. To use one, add the model inside your model app.

## How it's tested

| System | Tested so far |
|---|---|
| Linux | `local-ai setup` for real, with the smallest model (the bigger ones it offers haven't been tried). Everything else for real, with LM Studio, Ollama and llama.cpp, including answers through OpenCode. Pictures were made on the processor, and online with a Colab T4 card. Start at login was tested by running its start-up command, not by restarting a computer. `local-ai ide` was tested with VS Code (chat and file changes with a real model), Antigravity (chat with a stand-in model) and Cursor (the add-on installs and starts; its chat hasn't been tested) |
| Windows | On a real Windows machine at GitHub, with llama.cpp and a small model: `local-ai setup`, installing, starting, testing, stopping, clearing memory, the start-at-login command and uninstalling. LM Studio, Ollama, pictures and `local-ai ide` are only simulated |
| macOS | **Simulated only.** It hasn't run on a real Mac yet, so please report any problems |

This repository also has an automatic GitHub check (`.github/workflows/check.yml`) that runs the script on real Linux, macOS and Windows machines. Linux and Windows pass.

To run the simulated tests yourself: `python3 tests/test_local_ai.py`

## Guides

- [Full setup guide](Local-LLM-Setup-Guide.md)
- [Everyday use, with prompts to copy](How-To-Use-Your-Local-Model.md)

## Licence

[MIT](LICENSE). You can use, change and share this project's code. The AI models and apps it works with have their own licences.
