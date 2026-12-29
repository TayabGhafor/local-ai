# How to use your local AI model

Your model runs on your own computer. You can use it for chat in LM Studio or Ollama, or for working on code in OpenCode.

Nothing installed yet? Run `local-ai setup`, or see `Local-LLM-Setup-Guide.md`.

---

## 1. Start the model

Open a Terminal and run:

```bash
local-ai
```

It starts the model you used last and shows a menu. Wait for **"Ready"**, then open OpenCode. It's safe to run this twice.

| Command | What it does |
|---|---|
| `local-ai` | Starts the last model and shows a menu |
| `local-ai start` | Starts a model; choose from a list if you have several |
| `local-ai start code` | Starts your best model for a job: `code`, `security`, `plan`, `images` or `quick` |
| `local-ai run` | Opens a chat, or the picture maker for picture models |
| `local-ai image` | Makes a picture from your description |
| `local-ai image --online` | Makes it much faster with a Google graphics card, but not privately |
| `local-ai setup` | Gets a model that suits your computer and connects everything |
| `local-ai ide` | Connects the model to VS Code, Cursor or Antigravity |
| `local-ai stop` | Stops a model; choose one or `all` if several are running |
| `local-ai clear-memory` | Shows how much memory your models use, stops them all, and gives it back |
| `local-ai status` | Shows what's running |
| `local-ai health` | Checks everything and says how to fix problems |
| `local-ai test` | Checks that the model answers |
| `local-ai open-code status` | Checks that OpenCode is connected |
| `local-ai open-code test` | Gets a real answer through OpenCode |
| `local-ai enable background` | Starts the model each time you log in |
| `local-ai update` | Gets the newest version of local-ai |
| `local-ai guide` | Shows every command |

Each command ends with what to do next. In `status` and `health`, `✓` means fine, `!` means worth fixing, `✗` means broken, and `○` means off or not used.

### If you have more than one model

1. Run `local-ai start` and choose a model.
2. Wait for **"Ready"**. The old model is stopped first, so only one uses your memory.
3. In OpenCode, choose the **same model**. Restart OpenCode if you don't see it.

To keep two models running, use `local-ai start NAME --alongside`. It only works if both fit in memory.

> **Always switch with `local-ai start` first.** If you only pick a different model inside OpenCode, your model app may load it alongside the first one and fill your memory.

## 2. Choose where to use it

| You want to | Use | Speed |
|---|---|---|
| Ask a question or paste in a bit of code | **LM Studio** chat | Short questions: under a minute or so |
| Chat without opening an app | **`local-ai run`** in the Terminal | Same as LM Studio |
| Make a picture | **`local-ai image`** in the Terminal | See part 10 |
| Have it open and check files in your project | **OpenCode** | First reply: about 10 minutes without a graphics card. After that, often a few minutes or less |

**Use LM Studio whenever you can.** It's much quicker because it doesn't send OpenCode's long instructions.

## 3. Use it in LM Studio

1. Open LM Studio, go to the chat section and start a new chat.
2. Choose your model if it isn't already selected.
3. Type your question and press Enter.

Many models "think" before they answer, so a pause is normal.

## 4. Use it in OpenCode

1. Open OpenCode, then open the folder of an app **you own**.
2. Choose your model. Its name ends in **(local)**.
3. Choose a mode:
   - **Plan** looks and suggests, but can't change your project files. **Start here.**
   - **Build** can also change files, after asking you.
4. Type a small, clear request.
5. Wait. Without a graphics card, the first reply can take 10 minutes, so it isn't frozen.

> **Check that the model name says "(local)"** before you type anything private. With other models, your chat and code may go over the internet.

**Useful commands.** These come from the instructions for OpenCode's Terminal version. The desktop app may use buttons instead.

| Type | What it does |
|---|---|
| `/models` | Choose a model |
| `/agents` | Switch between Plan and Build |
| `/new` | Start a fresh chat |
| `@filename` | Point the model to a file, such as `@login.py` |
| `/undo` | Undo your last message and the work that followed |

`/undo` can only restore **files** if the project uses Git. Make a backup copy of your project first either way.

### Use it in VS Code, Cursor or Antigravity

1. Type `local-ai ide`, choose your editor and press Enter to agree.
2. Close the editor and open it again.
3. Click the **Continue** icon (a ring) in the bar on the left. If you don't see it, press `Ctrl+Shift+P`, type `Show Continue` and press Enter.
4. If it asks for an API key, close that box.
5. Check that the model name ends with **(local)**, then type your question.

**Chat** is for questions. **Agent** can also change your files, and you accept or reject each change. Wait until you see the red and green lines before you click **Accept**; if you accept sooner, nothing changes. You switch at the bottom left of the message box. The first answer can take a minute or two. To undo this, type `local-ai ide remove`.

## 5. Answer approval prompts safely

OpenCode asks before the model runs a command, changes a file, leaves the project folder or goes online.

| It asks to | What to do |
|---|---|
| Run `ls`, `git status` or `git diff` | Usually fine; these only look |
| Change a file | Read the change first, then approve it once |
| Install something or go online | Approve only if you asked for it |
| Use `sudo`, `rm`, or `curl ... \| bash` | **Reject** |
| Run anything you don't understand | **Reject**, then ask: "Explain that command in plain words" |

- Approve **one time** only. Avoid "always allow".
- If you reject something and it keeps trying other ways, **press stop**. One model did exactly that in testing.
- Never start OpenCode with `--auto`, because it skips these prompts.

## 6. Ask good questions

Local models do best with **one small job at a time**. Tell it **which file**, **what to look for** and **how to answer**.

| Instead of | Try |
|---|---|
| "Check my app for security" | "Read @login.py. List up to 3 security problems, with line numbers." |
| "Fix everything" | "Fix only the first problem. Show me the change before editing." |

### Security prompts to copy

Change the file names to match your app.

**Check a login page**

```text
Read @login.py. List up to 5 security problems. For each one give the line number, why it matters, and how to fix it. Do not change any files.
```

**Look for database attacks (SQL injection)**

```text
Read @database.py. Find any place where user input goes into a database query unsafely. Quote the exact line and show a safe version. Do not change any files.
```

**Look for exposed passwords and keys**

```text
Read @settings.py. Are any passwords, keys or debug settings exposed? Give line numbers only and do not repeat the secret itself.
```

**Check who can access what**

```text
Read @routes.py. List each page or endpoint and say whether it checks that the user is logged in and allowed to use it.
```

**Plan a safe test**

```text
Based on the first problem you found, give me steps to safely confirm it on my own local test copy, using fake data.
```

**Fix one problem**

```text
Fix only the problem on line 24 of @login.py. Keep the change as small as possible and explain it in plain words.
```

## 7. Double-check its answers

The model can sound sure and still be wrong. For every problem it reports:

1. Open the file and check that the line really exists and says what the model claims.
2. Ask: "Quote the exact code that proves this."
3. Test it on a **copy** of your app with fake data, never on the live version.
4. For anything important, get a second opinion from a developer or a security tool.

"No problems found" doesn't mean the app is safe.

## 8. Keep it fast

- **Keep the model loaded while you work.** Reloading it brings back the slow first reply.
- **Start a new chat for each new job.** Long chats slow it down.
- **Work with small files.** On most computers it can hold about 32,000 tokens (word pieces) at once, and OpenCode's instructions use about 13,000. For long files, ask about one section, such as `@login.py#1-200`.
- **Close heavy apps** such as Chrome.
- **Plug in your laptop** and stop it from going to sleep.

## 9. Stop the model

```bash
local-ai stop
```

This gives the model's memory back to your computer. If several models are running, choose one or `all`. To stop everything at once, run `local-ai clear-memory`.

**To free disk space,** type `local-ai delete` and choose a model. It shows what will be deleted, and nothing happens until you type `delete`. This can't be undone.

## 10. Make pictures

1. The first time, run `local-ai setup images`. It downloads the parts that are missing.
2. Run `local-ai image` and describe your picture.
3. Check the suggested type, look, angle, light, shape and size. Type a line's number to change it.
4. Press Enter to start. Keep the lid open and the laptop plugged in.

The picture appears in the Terminal and is saved in `Pictures/local-ai`. Afterwards you can open it, make another like it, or change something and try again.

**How long it takes:** On a laptop with an Intel i7-8665U and no graphics card, a small picture took about 11 minutes with the laptop plugged in. Start small, and make a bigger one once you like the result.

**The easiest way:** type `colab image`. Describe your picture, choose the quality, style, person and number of pictures with the arrow keys, then press `m`. It uses a graphics card in your Google Colab account, so it's fast but not private. To switch the card off early, type `colab stop`.

**Make it faster:** add `--online` to use a graphics card in your Google Colab account.

```bash
local-ai image "a red bicycle by a lake" --online
```

A small picture then takes about 30 seconds, and a large one under 2 minutes. The first one takes about 3 minutes longer. The card switches itself off after 10 minutes without a picture, or right away with `local-ai online stop`.

> **`--online` isn't private.** Your description and picture go through Google. For anything private, leave it out.

**Write a good description.** Say who or what, where, and what is happening:

| Instead of | Try |
|---|---|
| a dog | a small brown dog running through shallow waves on an empty beach |
| a logo | a coffee cup with steam shaped like a leaf |
| a city | a narrow old street after rain, with lanterns and a parked bicycle |

- Describe what you want to see, not what you don't want.
- For words in the picture, use line 7, **Text in it**, and keep them short.
- To get the same picture again, use the same description, choices and size with the `--seed` number shown at the end.

**From OpenCode:** type `/image` and a description. Your model asks for approval, starts the picture in the background and tells you where it will be saved. This can take a few minutes before the drawing even starts. To see how far it is, run `local-ai status`.

**Quicker, without waiting for the model:** type `!` in an empty message box, then `local-ai image --background "your description"`.

## 11. Quick fixes

| Problem | Try this |
|---|---|
| No reply for a long time | Run `local-ai status`. "Busy answering" means it's still working (LM Studio only) |
| It repeats itself or goes off track | Press stop, start a new chat and ask for something smaller |
| It forgets what you said earlier | The chat is too long. Start a new one with a short summary |
| It claims something that isn't in your file | Ask it to quote the exact line. If it can't, ignore the claim |
| OpenCode can't connect | Run `local-ai health` and follow the Fix lines |
| The computer is very slow | Close other apps, or stop the model (Step 9) |

## Golden rules

1. Only test apps you own or have written permission to test.
2. Check for "(local)" before sharing anything private.
3. Start in Plan mode, and back up before using Build.
4. Read every approval prompt.
5. Check every answer yourself.
