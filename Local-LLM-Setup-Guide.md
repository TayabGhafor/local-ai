# Run your own AI model and use it in OpenCode

For Linux, macOS and Windows. You don't need to be technical.

**How it fits together:** Hugging Face (where you download a model) → LM Studio, Ollama or llama.cpp (runs it) → OpenCode (where you use it). The `local-ai` command connects them for you.

**Already set up?** See `How-To-Use-Your-Local-Model.md`.

## The quick way

1. [Download local-ai](https://github.com/TayabGhafor/local-ai/archive/refs/heads/main.zip) and unzip it. You need Python 3.8 or newer.
2. Open a Terminal in that folder and run `python3 setup-local-ai.py` (on Windows: `py setup-local-ai.py`). Type `yes` to accept.
3. Run:

```bash
local-ai setup
```

It suggests a free model that suits your computer, asks before it downloads, and connects OpenCode and the code editors you choose. If it stops halfway, run it again: it carries on where it stopped.

**That's all you need.** The steps below are for using a model file you choose yourself.

## Step by step

| Step | What you do |
|---|---|
| 1 | Check what your computer can run |
| 2 | Install a model app and OpenCode |
| 3 | Download a model file |
| 4 | Install the `local-ai` command |
| 5 | `local-ai llm-setup` |
| 6 | `local-ai setup open-code` |
| 7 | `local-ai enable background` (optional) |

---

## Step 1: Check your computer

**Linux:**

```bash
free -h          # memory (RAM)
df -h ~          # free disk space
nvidia-smi       # NVIDIA graphics card; "command not found" usually means you don't have one
```

**macOS:** Apple menu → About This Mac. **Windows:** Settings → System → About.

Pick a model file that fits:

| Your computer | Largest model file |
|---|---|
| Separate graphics card | Card memory minus 2 GB |
| Mac | About 65% of its memory |
| No separate graphics card | About half your RAM (30 GB RAM → about 15 GB) |

You also need free disk space equal to the model size **plus 10 GB**.

## Step 2: Install the apps (one time only)

1. **An app that runs models.** Install one, then open it once:
   - [LM Studio](https://lmstudio.ai) (easiest)
   - [Ollama](https://ollama.com/download)
   - [llama.cpp](https://github.com/ggml-org/llama.cpp) (for advanced users)
2. **[OpenCode](https://opencode.ai)**, version 2.
3. **Python 3.8 or newer.** Linux usually has it. On macOS or Windows, get it from [python.org](https://www.python.org/downloads/) if you don't have it.

## Step 3: Download a model

1. Go to <https://huggingface.co/models> and search for a model name plus `GGUF`.
2. Check that it has:
   - files ending in **`.gguf`** (avoid `.bin` and `.pkl` files, which can hide harmful code)
   - lots of downloads and a well-known uploader
   - **tool use** or **tool calling** in its description, which OpenCode needs
3. Open **Files and versions** and pick **one** `.gguf` file that fits your limit from Step 1.

The letters in the file name show how much the model was shrunk:

| Name contains | Meaning |
|---|---|
| `Q4_K_M` or `IQ4_XS` | Best balance; start here |
| `Q5`, `Q6`, `Q8` | Better quality, bigger and slower |
| `Q2`, `Q3` | Smaller, but noticeably less reliable |

**No graphics card?** Look for names with a part like `A2B` or `A3B`. These use only a small part of the model for each word, so they run much faster.

Click the download button next to the file and wait for it to finish. Some big models are split into files ending in `00001-of-00003.gguf`. Download **all** the parts into the same folder.

**Check that the file isn't damaged (recommended).** Compare its code with the **SHA256** on the file's Hugging Face page. They should match exactly.

```bash
sha256sum ~/Downloads/model.gguf          # Linux
shasum -a 256 ~/Downloads/model.gguf      # macOS
```

On Windows, in PowerShell: `Get-FileHash "$HOME\Downloads\model.gguf"`

## Step 4: Install the local-ai command (one time only)

Open a Terminal in the folder that holds `setup-local-ai.py`:

| System | Type this |
|---|---|
| Linux, macOS | `python3 setup-local-ai.py` |
| Windows | `py setup-local-ai.py` |

The first time, it lists what it will change. Read it, then type `yes` to accept. Any other answer changes nothing. It never needs your administrator password, so don't use `sudo`.

It then installs the `local-ai` command and offers to do Steps 5 and 6 with you. If it tells you to open a new Terminal window, do that before you type `local-ai`.

## Step 5: Install the model

```bash
local-ai llm-setup
```

1. **Choose the file.** Pick one from the list, or paste its full path. Dragging the file into the Terminal also works.
2. **Choose the app** that will run it, if you have more than one.
3. **Wait.** It installs the model, picks good settings for your computer and starts it.

If you already know the path, you can do it in one go:

```bash
local-ai llm-setup "/full/path/to/model.gguf"
```

Your original file stays where it is. Then check that the model works:

```bash
local-ai test
```

## Step 6: Connect OpenCode

```bash
local-ai setup open-code
```

This backs up your OpenCode settings, adds your models and keeps the settings you already have. If you have no permission settings, it also makes OpenCode ask before it runs commands, changes files or goes online.

```bash
local-ai open-code status    # quick check
local-ai open-code test      # a real answer; can take 10 minutes or more without a graphics card
```

Now restart OpenCode, open a folder and choose your model. Its name ends in **(local)**.

> **Check that the model name says "(local)".** With any other model, your chat and code may be sent over the internet.

## Step 7: Start it automatically (optional)

```bash
local-ai enable background
```

The model you used last now starts each time you log in. It uses memory the whole time. To turn this off, run `local-ai disable background`.

## Step 8: Set up pictures (optional)

```bash
local-ai setup images
local-ai image
```

The first command downloads a picture model (up to 9.9 GB) and adds `/image` to OpenCode. The second asks what you want to see and makes it. More in [How to use your local model](How-To-Use-Your-Local-Model.md#10-make-pictures).

Too slow? If you have Google Colab units, run `local-ai setup online`, then add `--online` when you make a picture. It's much faster, but your description and picture go through Google.

For one screen with every choice, also run `python3 colab-image.py` in this folder. After that, type `colab image`.

---

## What speed to expect

Measured on a laptop with an Intel i7-8665U, 31 GB of memory and no separate graphics card, using a 14.5 GB model (LFM2.5 24B A2B):

| Task | Time |
|---|---|
| Load the model | About 10 seconds |
| Short message sent straight to the model | About 40 seconds |
| First reply in OpenCode | About 10 minutes |
| Later replies in OpenCode | Usually start within 10 to 90 seconds |

OpenCode is slower because it sends about 13,000 tokens (word pieces) of instructions before your question. A separate graphics card or a recent Mac is usually much faster.

## Fixing problems

Start with `local-ai health`. It shows what's wrong and how to fix it. `local-ai update` gets the newest fixes.

| Problem | Fix |
|---|---|
| `local-ai: command not found` | Open a new Terminal window. If that doesn't help, do Step 4 again |
| "Too big for this computer" | Download a smaller version of the model, such as `Q4_K_M` |
| "Damaged or didn't finish downloading" | Download the file again |
| Out of memory, or the computer is very slow | Close other apps, or run `local-ai stop` and use a smaller model |
| The model isn't in OpenCode | Run `local-ai setup open-code`, then restart OpenCode |
| OpenCode forgets things or gives errors | Run `local-ai start` to reload the model with enough room |
| OpenCode broke after a settings change | Copy the newest `opencode.json.backup-...` file over `opencode.json`. Both are in the `.config/opencode` folder in your home folder |

## Remove things

- **The command:** `local-ai uninstall`. Your models and settings are kept.
- **Online pictures:** run `~/.local/share/local-ai/colab/bin/colab logout`, then delete the `.local/share/local-ai/colab` folder in your home folder. You can also remove the access in [your Google account](https://myaccount.google.com/connections).
- **The picture model:** `local-ai delete picture-maker`.
- **The connection to a code editor:** `local-ai ide remove`.
- **A model:** `local-ai delete`. It shows what will be deleted and asks you to confirm.

## Stay safe

- Only test apps **you own** or have written permission to test.
- Read each approval prompt before you accept it. In testing, when a command was blocked, one uncensored model tried other ways to run it, including `sudo`.
- Never use OpenCode's `--auto` option with an uncensored model, because it skips the approval prompts.
- Back up a project before letting a model change it.
- Double-check its answers, because it can be wrong.

---

## Doing it by hand

You don't need this part if you use `local-ai`. It shows the same setup for LM Studio on Linux, step by step. The examples use the model `lfm2.5-24b-a2b-uncensored`.

If you see "lms: command not found", type `~/.lmstudio/bin/lms` instead of `lms`.

### 1. Load the model and start the server

Find the model's name in LM Studio:

```bash
lms ls
```

Save it. **Change this for a different model:**

```bash
MODEL="lfm2.5-24b-a2b-uncensored"
```

Load it using **one** of these:

```bash
# No separate graphics card
lms load "$MODEL" --gpu off -c 32768 --parallel 1

# Separate graphics card
lms load "$MODEL" --gpu max -c 32768 --parallel 1
```

`-c 32768` is how much conversation the model can remember. If you run out of memory, use `-c 16384`.

Start the server so that only this computer can use it:

```bash
lms server start --port 1234 --bind 127.0.0.1
```

> **Never use `--bind 0.0.0.0`.** It lets other devices on your network use your model.

### 2. Test the model

```bash
curl http://127.0.0.1:1234/v1/models
```

Your model's name should be in the list. Now send it a message:

```bash
curl http://127.0.0.1:1234/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d "{\"model\": \"$MODEL\", \"messages\": [{\"role\": \"user\", \"content\": \"Say hello in five words.\"}]}"
```

The answer is next to `"content"`. On a laptop without a graphics card it took about 40 seconds.

### 3. Add the model to OpenCode

These settings are for OpenCode version 2. Back up your current settings, then open them:

```bash
mkdir -p ~/.config/opencode
cp ~/.config/opencode/opencode.json ~/.config/opencode/opencode.json.backup
nano ~/.config/opencode/opencode.json
```

"No such file" from `cp` is fine; it means you have no settings yet.

- **If the file is empty:** paste everything below.
- **If it already has settings:** don't replace them. Add the `providers`, `permissions` and `agents` sections alongside them, with a comma between sections. If you already have one of these sections, add to it instead of making a second one.
- **For another model:** change `lfm2.5-24b-a2b-uncensored` in **both** places, and the display `name`. The `body` line holds settings recommended for this model, so replace it with your model's own or delete it. If you delete it, also remove the comma at the end of the line above.

```json
{
  "$schema": "https://opencode.ai/config.json",
  "providers": {
    "lmstudio": {
      "settings": {
        "baseURL": "http://127.0.0.1:1234/v1",
        "timeout": false,
        "headerTimeout": false,
        "chunkTimeout": 1800000
      },
      "models": {
        "lfm2.5-24b-a2b-uncensored": {
          "name": "LFM2.5 24B Uncensored (local)",
          "capabilities": { "tools": true, "input": ["text"], "output": ["text"] },
          "limit": { "context": 32768, "output": 8192 },
          "body": { "temperature": 0.1, "top_k": 50, "repeat_penalty": 1.05 }
        }
      }
    }
  },
  "permissions": [
    { "action": "shell", "resource": "*", "effect": "ask" },
    { "action": "edit", "resource": "*", "effect": "ask" },
    { "action": "external_directory", "resource": "*", "effect": "ask" },
    { "action": "webfetch", "resource": "*", "effect": "ask" },
    { "action": "websearch", "resource": "*", "effect": "ask" }
  ],
  "agents": {
    "title": {
      "model": "lmstudio/lfm2.5-24b-a2b-uncensored",
      "permissions": [{ "action": "*", "resource": "*", "effect": "deny" }]
    },
    "summary": {
      "permissions": [{ "action": "*", "resource": "*", "effect": "deny" }]
    },
    "plan": {
      "permissions": [
        { "action": "edit", "resource": "*", "effect": "deny" },
        { "action": "edit", "resource": "*/.opencode/plan/*", "effect": "allow" }
      ]
    },
    "explore": {
      "permissions": [{ "action": "edit", "resource": "*", "effect": "deny" }]
    }
  }
}
```

Save with **Ctrl+O**, **Enter**, then **Ctrl+X**.

What each section does:

- **providers:** tells OpenCode where your model is, and to wait patiently for slow replies.
- **permissions:** makes OpenCode ask before it runs commands, changes files, leaves the project folder or goes online.
- **agents:** writes chat titles with your local model instead of an online one, and stops OpenCode's helpers from changing files.

If you used `-c 16384`, change `"context"` to `16384` too.

Check for typing mistakes:

```bash
python3 -m json.tool ~/.config/opencode/opencode.json
```

If it prints your settings, the format is fine. If it shows an error, it tells you which line to fix.
