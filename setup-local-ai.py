#!/usr/bin/env python3
"""local-ai: set up AI models on your own computer and use them in OpenCode.

Works on Linux, macOS and Windows. Needs Python 3.8 or newer, nothing else.

First time only (this installs the "local-ai" command):
  Linux / macOS:   python3 setup-local-ai.py
  Windows:         py setup-local-ai.py

After that, just type:  local-ai
To see every command:   local-ai guide
"""
import contextlib
import ctypes
import difflib
import glob
import hashlib
import http.client
import json
import math
import os
import platform
import plistlib
import queue
import random
import re
import shlex
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib

VERSION = "1.7.0"
WHATS_NEW = ["local-ai setup does everything in one go: it gets llama.cpp and a model that suits your computer, then connects them",
             "Commands are much quicker on Windows, and moving lines fit older Windows terminals",
             "local-ai ide connects your model to VS Code, Cursor, Antigravity and similar code editors",
             "Every command that takes a moment now shows a moving loader with the time",
             "local-ai clear-memory shows what it will clear, and how much memory is free before and after",
             "local-ai delete removes a model and all its files for good, after a clear warning",
             "colab image lets you choose the Google card: automatic, L4 or T4",
             "Online pictures carry on by themselves if the connection to Google drops",
             "It works with the new colab image command, which is a separate script: colab-image.py"]
REPO = "TayabGhafor/local-ai"      # where updates come from
MARKER = "local-ai launcher"       # marks files this script created
GB = 1e9
CONTEXT = 32768        # normal conversation size
MIN_CONTEXT = 16384    # OpenCode's own instructions need about 13,000
SPARE_DISK = 10 * GB   # always leave this much free
LMS_PORT = 1234
LLAMA_PORT = 8133      # used when this script runs llama.cpp for you
_port = re.search(r":(\d+)/?$", os.environ.get("OLLAMA_HOST", ""))
OLLAMA_PORT = int(_port.group(1)) if _port else 11434
# Other apps that can run models, and the ports they normally use.
OTHER_PORTS = {8080: "llama.cpp", 8000: "vLLM", 1337: "Jan", 5001: "KoboldCpp", 4891: "GPT4All"}
MANAGED = {"lmstudio": "LM Studio", "ollama": "Ollama", "llamacpp": "llama.cpp"}

SYSTEM = {"Darwin": "macOS"}.get(platform.system(), platform.system())
HOME = os.path.expanduser("~")
CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config"), "opencode")
DATA_DIR = os.path.join(HOME, ".config", "local-ai")
INSTALL_DIR = (os.path.join(os.environ.get("LOCALAPPDATA") or HOME, "local-ai") if SYSTEM == "Windows"
               else os.path.join(HOME, ".local", "share", "local-ai"))
MODEL_DIR = os.path.join(INSTALL_DIR, "models")         # models that local-ai setup downloaded
LLAMA_DIR = os.path.join(INSTALL_DIR, "llama.cpp")      # and the program that runs them
BIN_DIR = INSTALL_DIR if SYSTEM == "Windows" else os.path.join(HOME, ".local", "bin")
ME = "local-ai"

# Settings published by each model's maker. The first match wins.
FAMILIES = [
    (r"deepseek-r1", {"temperature": 0.6, "top_p": 0.95}),
    (r"lfm2\.5", {"temperature": 0.1, "top_k": 50, "repeat_penalty": 1.05}),
    (r"qwen3-coder-next", {"temperature": 1.0, "top_p": 0.95, "top_k": 40}),
    (r"qwen3-coder", {"temperature": 0.7, "top_p": 0.8, "top_k": 20, "repeat_penalty": 1.05}),
    (r"qwen2\.5-coder", {"temperature": 0.7, "top_p": 0.8, "top_k": 20, "repeat_penalty": 1.1}),
    (r"qwen-?(3\.[5-9]|4)", {"temperature": 1.0, "top_p": 0.95, "top_k": 20}),
    (r"qwen-?3(?!\.)", {"temperature": 0.6, "top_p": 0.95, "top_k": 20}),
    (r"gemma-?4", {"temperature": 1.0, "top_p": 0.95, "top_k": 64}),
    (r"gemma-?3(?!n)", {"top_p": 0.95, "top_k": 64}),
    (r"devstral|mistral-small", {"temperature": 0.15}),
    (r"inkling-?2", {"temperature": 1.0}),
    (r"glm-?5", {"temperature": 1.0, "top_p": 0.95}),
    (r"glm-?4\.7", {"temperature": 1.0}),
    (r"llama-?3\.1", {"temperature": 0.6, "top_p": 0.9}),
]

# Their makers leave thinking off, but llama.cpp switches it on. The small ones can then think in circles for minutes.
NO_THINKING = re.compile(r"qwen-?3\.5-(0\.8|2|4|9)b|gemma-?4", re.I)

# Jobs a model can be chosen for: name -> (description, words that suggest it).
JOBS = {
    "code": ("writing and fixing code",
             r"cod(e|es|ing)|program|function|bugs?|fix(es)?|refactor|build|scripts?|tests?|website|app"),
    "security": ("checking your own apps for security problems",
                 r"secur\w*|vulnerab\w*|pentest\w*|exploits?|injection|xss|csrf|hack\w*|audit"),
    "plan": ("planning and harder thinking",
             r"plan\w*|design|architect\w*|think|reason\w*|analy[sz]\w*|compare|decide|maths?"),
    "images": ("looking at pictures and screenshots",
               r"images?|pictures?|photos?|screenshots?|diagrams?|vision"),
    "quick": ("short answers as fast as possible",
              r"quick\w*|fast\w*|short|simple|title|summar\w*|translate"),
}

# Command -> (group, how to type it, one-line meaning, longer help).
COMMANDS = {
    "start": ("Every day", "start [MODEL]", "Start a model (choose from a list if you have several)",
              "  local-ai start            pick a model, or start your only one\n"
              "  local-ai start 2          model number 2 in the list\n"
              "  local-ai start qwen       a model with this in its name\n"
              "  local-ai start code       the best model for a job: code, security, plan, images, quick\n"
              '  local-ai start "explain this screenshot"    describe the job in your own words\n'
              "Starting a model stops the one before it. To keep both running, add --alongside\n"
              "(only works if both fit in memory)."),
    "stop": ("Every day", "stop [MODEL|all]", "Stop a model (choose one, or all)",
             "  local-ai stop             stops the running model, or lets you choose if there are several\n"
             "  local-ai stop qwen        stop one model by name\n"
             "  local-ai stop all         stop every model"),
    "run": ("Every day", "run [MODEL]", "Use a model here: chat, or make pictures",
            "  local-ai run              choose a model\n"
            "  local-ai run qwen         a model with this in its name\n"
            "  local-ai run image        the picture maker\n"
            "It looks at what the model does. Text models open a chat here in the Terminal. Picture models open\n"
            "the picture maker. In a chat, type /new, /image or /exit."),
    "image": ("Every day", "image [WORDS]", "Make a picture from a description",
              "  local-ai image                                       answer a few questions\n"
              '  local-ai image "a red bicycle beside a lake"         start with your description\n'
              '  local-ai image "a fox" --type cartoon --size medium  choose the details yourself\n'
              "It suggests a type, look, angle, light, shape and size, and you can change each one. The picture is\n"
              "saved, shown in the Terminal and never leaves your computer, unless you add --online: that uses a graphics card\n"
              "in your Google Colab account, which is much faster but not private. Extra options:\n" + "@PICTURE@"),
    "online-stop": ("Every day", "online stop", "Switch off the Google graphics card",
                    "Only switches off the card that local-ai started. It also switches itself off after 10 minutes without a picture."),
    "clear-memory": ("Every day", "clear-memory", "Stop every model and give the memory back",
                     "Shows how much memory each model uses, unloads them all from LM Studio, Ollama and llama.cpp, and stops\n"
                     "the model servers it can. Then it shows how much memory is free, before and after.\n"
                     "Your downloaded model files are kept."),
    "setup-all": ("Set up", "setup", "Set up everything in one go: a model, OpenCode and your code editors",
                  "Suggests a free model that suits this computer, downloads it, starts it and tests it. If you have no app\n"
                  "that runs models, it also gets llama.cpp, a small free program. Then it connects OpenCode and the code\n"
                  "editors you choose. It uses what you already have, shows the sizes and asks before it downloads.\n"
                  "If it's cut off, run it again: it carries on where it stopped."),
    "llm-setup": ("Set up", "llm-setup [FILE]", "Install a model file you downloaded (.gguf)",
                  "  local-ai llm-setup                          choose from the files it finds, or paste a path\n"
                  '  local-ai llm-setup "/path/to/model.gguf"    use this exact file\n'
                  "It checks the file, installs it in LM Studio, Ollama or llama.cpp, picks good settings and\n"
                  "starts it. Your original file stays where it is.\n"
                  "To choose the app yourself, add --runner lmstudio, --runner ollama or --runner llamacpp"),
    "setup": ("Set up", "setup open-code", "Connect your models to OpenCode with good settings",
              "Backs up your OpenCode settings, adds your models, turns on approval prompts if you have none,\n"
              "and starts a model. Settings you already have are kept. Run it again after adding a model."),
    "ide": ("Set up", "ide [EDITOR|remove]", "Use your model in VS Code, Cursor, Antigravity and other code editors",
            "  local-ai ide                 finds your editors and lets you choose\n"
            "  local-ai ide cursor          connect this one\n"
            "  local-ai ide all             connect all of them\n"
            "  local-ai ide remove          disconnect an editor\n"
            "It adds Continue, a free chat add-on, to the editor and connects it to the model on this computer.\n"
            "The editor's own settings and its own AI are kept."),
    "setup-images": ("Set up", "setup images", "Download the picture model and add /image to OpenCode",
                     "Downloads what's missing: up to 9.9 GB, or 4.9 GB if you already have the text reader in LM Studio.\n"
                     "It carries on where it stopped if you're cut off, and checks every file."),
    "setup-online": ("Set up", "setup online", "Prepare --online: sign in to Google Colab",
                     "Installs Google's Colab tool and signs you in, so local-ai image --online can use a Google graphics card.\n"
                     "Runs by itself the first time you use --online. Works on Linux and macOS with Python 3.12 or newer."),
    "delete": ("Set up", "delete [MODEL|all]", "Delete a model and all its files for good, to free disk space",
               "  local-ai delete                  choose from your models\n"
               "  local-ai delete qwen             the model with this in its name\n"
               "  local-ai delete picture-maker    the files local-ai downloaded to make pictures\n"
               "  local-ai delete all              every model\n"
               "It shows exactly what will be deleted and how much space you get back. Nothing happens until you type\n"
               "the word delete. If the file you first downloaded is still in Downloads, it asks about that one too."),
    "tune": ("Set up", "tune", "Reset your models in OpenCode to the recommended settings",
             "REPLACES the conversation size, abilities and answer style saved for your local models.\n"
             "A backup is made first. Run 'local-ai start' afterwards to apply it."),
    "enable-background": ("Set up", "enable background", "Start the model automatically when you log in",
                          "Starts the model you used last each time you log in to your computer. The model uses memory\n"
                          "the whole time. To turn this off: local-ai disable background"),
    "disable-background": ("Set up", "disable background", "Stop starting the model automatically",
                           "Undoes 'local-ai enable background'. It doesn't stop a model that is running now."),
    "health": ("Check", "health", "Full health check of everything",
               "Checks your computer, model apps, models, OpenCode and background start, and says how to fix problems."),
    "status": ("Check", "status", "Show what is running right now", "A short version of 'local-ai health'."),
    "test": ("Check", "test", "Check that the running model answers and can use tools",
             "Sends two tiny messages to the model. Can take a few minutes without a graphics card."),
    "open-code-status": ("Check", "open-code status", "Check that OpenCode is connected properly",
                         "Checks the app, your settings, the connection and the safety prompts. Changes nothing."),
    "open-code-test": ("Check", "open-code test", "Get a real answer through OpenCode",
                       "Asks the running model for one word through OpenCode. OpenCode sends long instructions first, so\n"
                       "this can take 10 minutes or more without a graphics card."),
    "list": ("Check", "list", "Show your computer and all your models", "Also shows whether each model fits. Changes nothing."),
    "recommend": ("Check", "recommend [JOB]", "Suggest the best model and settings",
                  '  local-ai recommend                             the best model for every job\n'
                  '  local-ai recommend "find security bugs"        the best model for one job'),
    "menu": ("Help", "menu", "Choose what to do from a numbered list", "Good if you don't want to remember commands."),
    "update": ("Help", "update", "Update local-ai to the newest version",
               "Downloads the newest version from GitHub, checks it, and installs it. Your models and settings are kept.\n"
               "Only this, 'local-ai setup', 'local-ai setup images', 'local-ai ide' and --online go online. It never checks for updates by itself."),
    "guide": ("Help", "guide", "Show the full guide", "For help with one command: local-ai help COMMAND"),
    "install": ("Help", "install", "Install or update the local-ai command", "Runs by itself the first time."),
    "uninstall": ("Help", "uninstall", "Remove the local-ai command",
                  "Your models, model apps and OpenCode settings are kept."),
}
OPTIONS = {
    "--alongside": "with start: keep other models running too",
    "--runner APP": "with llm-setup: lmstudio, ollama or llamacpp",
    "--include-big": "allow a model that looks too big (it can freeze your computer)",
    "--no-start": "with setup: don't start a model",
    "--port N": "also look for a model app on this port",
    "--yes": "don't ask questions; use the recommended choice",
    "--background": "with image: make it in the background",
    "--online": "with image: use a Google graphics card (faster, not private)",
}
# Other ways to type a command. The longest match wins.
PHRASES = {
    "setup": "setup-all", "setup all": "setup-all", "setup everything": "setup-all", "quick setup": "setup-all",
    "setup open-code": "setup", "open-code setup": "setup", "enable background": "enable-background",
    "disable background": "disable-background", "background enable": "enable-background",
    "background disable": "disable-background", "clear memory": "clear-memory", "llm setup": "llm-setup",
    "setup llm": "llm-setup", "open-code test": "open-code-test", "open-code status": "open-code-status", "upgrade": "update", "setup ide": "ide", "ide setup": "ide", "editor": "ide", "editors": "ide", "setup editor": "ide", "remove": "delete", "delete model": "delete", "remove model": "delete", "chat": "run", "picture": "image", "images": "image",
    "setup images": "setup-images", "setup online": "setup-online", "setup colab": "setup-online",
    "online setup": "setup-online", "online stop": "online-stop", "stop online": "online-stop", "setup image": "setup-images", "setup pictures": "setup-images",
    "image setup": "setup-images", "stats": "status",
    "test open-code": "open-code-test", "check": "list", "models": "list", "use": "start",
    "--help": "guide", "-h": "guide", "--version": "version", "-v": "version", "--check": "list",
}


class Problem(Exception):
    """Something the user should know about, in plain words, with tips on what to do."""

    def __init__(self, message, *tips):
        super().__init__(message)
        self.tips = tips        # commands or short sentences


OPTS = {}       # the --options that were typed


# ---------- how things look ----------

COLOURS = {"green": "32", "yellow": "33", "red": "31", "grey": "90", "blue": "36", "bold": "1"}
MARKS = {"ok": ("\u2713", "OK", "green"), "warn": ("!", "!", "yellow"), "fail": ("\u2717", "X", "red"),
         "off": ("\u25cb", "-", "grey")}
COUNTS = {"ok": 0, "warn": 0, "fail": 0, "off": 0}
FIXES = []


def terminal_works():
    """True in a real Terminal window that understands colours and moving text."""
    try:
        if not sys.stdout.isatty() or os.environ.get("TERM") == "dumb":
            return False
        if os.name == "nt":     # switch this on in Windows' own Terminal
            console, mode = ctypes.windll.kernel32, ctypes.c_ulong()
            handle = console.GetStdHandle(-11)
            return bool(console.GetConsoleMode(handle, ctypes.byref(mode))
                        and console.SetConsoleMode(handle, mode.value | 4))
        return True
    except (AttributeError, OSError, ValueError):
        return False


def colours_work():
    return not os.environ.get("NO_COLOR") and terminal_works()


def can_show(text):
    """False in older Terminals that can't show these characters."""
    try:
        text.encode(getattr(sys.stdout, "encoding", None) or "ascii")
        return True
    except (UnicodeError, LookupError):
        return False


def paint(text, colour):
    return "\033[%sm%s\033[0m" % (COLOURS[colour], text) if colours_work() else text


def mark(state):
    fancy, simple, colour = MARKS[state]
    return paint(fancy if can_show(fancy) else simple, colour)


def heading(text):
    print("\n" + paint(text, "bold"))


def box(title, rows):
    """A framed title for the bigger screens."""
    width = min(shutil.get_terminal_size((80, 24)).columns, 72) - 4
    side, across, corners = ("\u2502", "\u2500", "\u256d\u256e\u2570\u256f") if can_show("\u256d") else ("|", "-", "++++")
    print("\n" + corners[0] + across * (width + 2) + corners[1])
    for i, row in enumerate([title] + rows):
        row = row[:width]
        print("%s %s%s %s" % (side, paint(row, "bold" if i == 0 else "grey"), " " * (width - len(row)), side))
    print(corners[2] + across * (width + 2) + corners[3])


def clock(seconds):
    """Seconds as 0:07, 12:30 or 1:05:00."""
    seconds = max(int(seconds + 0.5), 0)
    text = "%d:%02d" % (seconds // 60 % 60, seconds % 60)
    return "%d:%s" % (seconds // 3600, text.zfill(5)) if seconds >= 3600 else text


def in_words(seconds):
    seconds = max(int(seconds + 0.5), 0)
    if seconds < 90:
        return "%d second%s" % (seconds, "" if seconds == 1 else "s")
    if seconds < 5400:
        return "%d minutes" % round(seconds / 60)
    return "%.1f hours" % (seconds / 3600)


def usual_time(key):
    """How long this took before, in seconds, or None."""
    value = (read_state().get("times") or {}).get(key) if key else None
    return value if isinstance(value, (int, float)) and value > 0 else None


def remember_time(key, seconds):
    old, times = usual_time(key), dict(read_state().get("times") or {})
    times[key] = round((old + 2 * seconds) / 3 if old else seconds, 1)      # recent runs count more
    try:
        change_state(times=times)
    except OSError:
        pass        # only used for estimates


class Loader:
    """A moving line that shows something is happening, the time so far, and the time left when that's known."""
    STAR = "\u00b7\u2722\u2733\u2736\u273b\u273d\u273b\u2736\u2733\u2722"
    THINKING = ("Thinking", "Pondering", "Reading your words", "Reasoning", "Working it out", "Considering", "Putting it together")
    current = None      # the loader on the screen now; there's never more than one

    def __init__(self, text, key=None, guess=None, quiet=False, words=(), delay=0.1):
        self.text, self.key, self.quiet, self.words, self.delay = text, key, quiet, words, delay
        self.guess = guess or usual_time(key)       # expected seconds in total
        self.part = None                            # how much is done, from 0 to 1
        self.left = None                            # seconds left, if something better than a guess is known
        self.count = 0                              # tokens the model has written so far
        self.finished, self.thread, self.begin = threading.Event(), None, time.monotonic()
        self.height, self.lock = 0, threading.RLock()

    def rows(self, tick, colour=False):
        """The lines to show: what's happening with the time, then a bar if it's known how far along it is."""
        spent = time.monotonic() - self.begin
        part, left = self.part, self.left
        if left is None and part and part > 0.02:
            left = spent / part - spent
        if left is None and self.guess:
            left = self.guess - spent
            part = min(spent / self.guess, 0.97) if part is None else part
        modern, room = can_show(self.STAR + "\u2588\u2591\u2026"), shutil.get_terminal_size((80, 24)).columns - 1
        star = self.STAR[tick % len(self.STAR)] if modern else "|/-\\"[tick % 4]
        text = self.words[int(spent / 4) % len(self.words)] if self.words else self.text
        dots = "\u2026" if modern else "..."
        text = text[:max(room - 5 - len(dots), 1)] + dots
        times = clock(spent)
        if left is not None:
            late = self.guess and left < -max(self.guess * 0.2, 2)
            times += ", about %s left" % clock(left) if left >= 1 else ", longer than usual" if late else ", almost done"
        if self.count:
            times += ", %s tokens" % format(self.count, ",")
        detail = next((d for d in ("(%s, Ctrl+C to stop)" % times, "(%s)" % times, "") if len(text) + len(d) + 5 <= room), "")
        if colour:      # a light moves across the words
            shine = tick % (len(text) + 14)
            text = "".join("\033[38;5;%dm%s" % (223 if abs(i - shine) < 3 else 209, c) for i, c in enumerate(text)) + "\033[0m"
            star, detail = "\033[38;5;209m%s\033[0m" % star, paint(detail, "grey") if detail else ""
        lines = ["  %s %s %s" % (star, text, detail)]
        if part is not None:
            full, empty = ("\u2588", "\u2591") if modern else ("#", ".")
            done_part = int(min(max(part, 0), 1) * 24)
            bar, rest = full * done_part, empty * (24 - done_part)
            after = " %3d%%" % int(part * 100)
            if left is not None and left >= 1:
                after += "  ready around " + time.strftime("%H:%M", time.localtime(time.time() + left))
            if 4 + 24 + len(after) <= room:
                lines.append("    " + ("\033[38;5;209m%s\033[0m%s%s" % (bar, paint(rest, "grey"), paint(after, "grey")) if colour
                                       else bar + rest + after))
        return lines

    def clear(self):
        """Take the loader off the screen."""
        with self.lock:
            if self.height:
                sys.stdout.write("\r\033[%sJ\033[?25h" % ("%dA\033[" % (self.height - 1) if self.height > 1 else ""))
                sys.stdout.flush()
            self.height = 0

    def spin(self):
        tick, colour = 0, colours_work()
        while not self.finished.wait(0.1 if tick else self.delay):
            with self.lock:
                lines = self.rows(tick, colour)
                up = "\033[%dA" % (self.height - 1) if self.height > 1 else ""
                sys.stdout.write("\033[?25l\r" + up + "\n".join("\033[2K" + x for x in lines) + "\033[J")
                sys.stdout.flush()
                self.height = len(lines)
            tick += 1

    def __enter__(self):
        self.begin = time.monotonic()
        if Loader.current or threading.current_thread() is not threading.main_thread():
            self.quiet = True       # another loader is already moving
        elif terminal_works():
            Loader.current = self
            self.thread = threading.Thread(target=self.spin, daemon=True)
            self.thread.start()
        elif not self.quiet:
            print("  %s%s..." % (self.text, " (usually about %s)" % in_words(self.guess) if self.guess else ""), flush=True)
        return self

    def __exit__(self, kind, error, trace):
        spent = time.monotonic() - self.begin
        if self.thread:
            self.finished.set()
            self.thread.join()
            self.clear()
            Loader.current = None
            if kind is None and not self.quiet:
                print("  %s %s  %s" % (mark("ok"), self.text, paint("(%s)" % in_words(spent), "grey")))
        if kind is None and self.key and spent >= 1:
            remember_time(self.key, spent)
        return False


def waiting(text):
    """A loader for anything that turns out to take a moment. It leaves nothing behind."""
    return Loader(text, quiet=True, delay=0.2)


def done(text):
    print("\n%s %s" % (mark("ok"), paint(text, "bold")))


def note(text):
    print("  %s %s" % (mark("warn"), text))


def say(text):
    """Print a line, even while a loader is moving."""
    if Loader.current:
        Loader.current.clear()
    print(text)


def show_problem(problem):
    text = str(problem)
    print("\n%s %s" % (mark("fail"), paint(text[:1].upper() + text[1:], "bold")))
    steps("What to do", problem.tips)


def cancelled():
    print("\nCancelled. Nothing was changed.")


def line(state, name, text, fix=None):
    """One row of a check."""
    COUNTS[state] += 1
    print("  %s %-13s %s" % (mark(state), name, text))
    if fix:
        FIXES.append((name, fix))


def steps(title, rows):
    """Suggestions: (command, meaning) pairs or plain sentences."""
    if not rows:
        return
    heading(title)
    width = max([len(row[0]) for row in rows if isinstance(row, tuple)] or [0])
    for row in rows:
        if isinstance(row, tuple):
            print("  %s%s   %s" % (paint(row[0], "blue"), " " * (width - len(row[0])), row[1]))
        else:
            print("  " + row)


TIP_START = ("local-ai start", "Start a model")
TIP_STOP = ("local-ai stop", "Stop the running model")
TIP_LIST = ("local-ai list", "See your models and their numbers")
TIP_SETUP = ("local-ai setup open-code", "Connect your models to OpenCode")
TIP_ALL = ("local-ai setup", "Set up a model and everything else in one go")
TIP_INSTALL = ("local-ai llm-setup", "Install a model file you downloaded")
TIP_HEALTH = ("local-ai health", "Find out what's wrong")
TIP_GUIDE = ("local-ai guide", "See every command")
TIP_STATUS = ("local-ai status", "See what's running")
TIP_TEST = ("local-ai test", "Check that the model answers")
TIP_CLOSE = "Close other apps to free some memory, then try again."


# ---------- helpers ----------

def waiting_text(cmd):
    """What to show while a program runs."""
    name = re.sub(r"\.exe$", "", os.path.basename(cmd[0]).lower())
    if name == "lms":
        return {"load": "Working out how much memory it needs", "ps": "Checking what's running", "ls": "Looking at your models",
                "unload": "Giving the memory back", "server": "Talking to LM Studio"}.get(cmd[1] if len(cmd) > 1 else "", "Talking to LM Studio")
    return {"opencode": "Checking OpenCode", "colab": "Asking Google", "ollama": "Talking to Ollama", "nvidia-smi": "Looking at your graphics card",
            "powershell": "Looking at your computer"}.get(name, "Working")


def run(cmd, timeout=60):
    """Run a program. Returns (worked, normal output, all output)."""
    with waiting(waiting_text(cmd)):
        return run_quietly(cmd, timeout)


def run_quietly(cmd, timeout):
    extra = {"creationflags": 0x08000000} if SYSTEM == "Windows" else {}  # no pop-up window
    try:
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=timeout, encoding="utf-8", errors="replace", **extra)
        return r.returncode == 0, r.stdout, (r.stdout + r.stderr).replace("\r", "\n").strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, "", str(e)


def get_json(url, body=None, timeout=5):
    """Talk to a server on this computer, ignoring any proxy. Returns None if it doesn't answer."""
    with waiting("Waiting for the model" if body and "messages" in body else "Checking your model apps"):
        return get_json_quietly(url, body, timeout)


def nobody_there(address, port):
    """True if nothing listens on this port of this computer."""
    try:
        socket.create_connection((address, port), timeout=0.2).close()
        return False
    except OSError:
        return True


def get_json_quietly(url, body, timeout):
    place = urllib.parse.urlsplit(url)
    if os.name == "nt" and nobody_there(place.hostname, place.port):     # Windows itself takes 2 seconds to say so
        return None
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data, {"Content-Type": "application/json"})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError, http.client.HTTPException):
        return None


def open_to_network(port):
    """True if other devices on the network could reach this port."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # sends nothing; only finds this computer's network address
            address = s.getsockname()[0]
        if address.startswith("127."):
            return False
        return not nobody_there(address, port)
    except OSError:
        return False


# ---------- 1. the computer ----------

def memory_status():
    """Windows' own memory figures."""
    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (n, ctypes.c_ulonglong) for n in ("total", "free", "a", "b", "c", "d", "e")]
    s = Status()
    s.length = ctypes.sizeof(s)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
    return s


def total_memory():
    try:
        if SYSTEM == "Windows":
            return memory_status().total
        if SYSTEM == "macOS":
            return int(run(["sysctl", "-n", "hw.memsize"])[1])
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (AttributeError, OSError, ValueError):
        return 0


def processor():
    name = ""
    if SYSTEM == "macOS":
        name = run(["sysctl", "-n", "machdep.cpu.brand_string"])[1]
    elif SYSTEM == "Windows":
        name = run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).Name"])[1]
    elif os.path.exists("/proc/cpuinfo"):
        with open("/proc/cpuinfo", encoding="utf-8", errors="replace") as f:
            m = re.search(r"model name\s*:\s*(.+)", f.read())
            name = m.group(1) if m else ""
    return (name.strip().splitlines() or [""])[0].strip() or platform.processor() or platform.machine()


def graphics():
    """Separate graphics cards only, as [(name, memory in bytes)]. Built-in graphics share the RAM."""
    cards = []
    ok, out, _ = run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"], 15)
    if ok:
        for line in out.splitlines():
            name, _, mb = line.rpartition(",")
            if mb.strip().isdigit():
                cards.append((name.strip(), int(mb) * 1024 ** 2))
    if cards:
        return cards
    if SYSTEM == "Linux":
        for path in glob.glob("/sys/class/drm/card*/device/mem_info_vram_total"):
            try:
                with open(path) as f:
                    cards.append(("AMD graphics", int(f.read())))
            except (OSError, ValueError):
                pass
    elif SYSTEM == "Windows":
        script = (r"Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Class"
                  r"\{4d36e968-e325-11ce-bfc1-08002be10318}\0*' -ErrorAction SilentlyContinue | "
                  r"ForEach-Object { if ($_.'HardwareInformation.qwMemorySize') "
                  r"{ $_.DriverDesc + '|' + $_.'HardwareInformation.qwMemorySize' } }")
        for line in run(["powershell", "-NoProfile", "-Command", script], 30)[1].splitlines():
            name, _, size = line.rpartition("|")
            if size.strip().isdigit():
                cards.append((name.strip(), int(size)))
    return [c for c in cards if c[1] >= 3.5 * GB]  # smaller ones are nearly always built-in


def look_at_computer(quiet=False):
    ram, cards = total_memory(), graphics()
    apple = SYSTEM == "macOS" and platform.machine() == "arm64"
    # A program made for Intel Macs reports the wrong chip, so ask the system itself.
    if SYSTEM == "macOS" and run(["sysctl", "-n", "hw.optional.arm64"])[1].strip() == "1":
        apple = True
    vram = max([c[1] for c in cards] or [0])
    card_limit = max(vram - 2 * GB, 0)
    ram_limit = ram * (0.65 if SYSTEM == "macOS" else 0.5)
    version = platform.mac_ver()[0] if SYSTEM == "macOS" else platform.release()
    limit = max(card_limit, ram_limit)
    result = {"limit": limit, "card_limit": card_limit, "apple": apple}
    if quiet:
        return result
    heading("Your computer")
    print("  System:     %s %s (%s)" % (SYSTEM, version, platform.machine()))
    print("  Processor:  " + processor())
    print("  Memory:     " + ("%.0f GB" % (ram / 1024 ** 3) if ram else "couldn't be read"))
    if cards:
        print("  Graphics:   " + ", ".join("%s (%.0f GB)" % (n, b / 1024 ** 3) for n, b in cards))
    else:
        print("  Graphics:   " + ("Apple chip, shares the memory above" if apple else "no separate graphics card found"))
    if limit:
        print("  Model size: up to about %.0f GB" % (limit / GB))
    if card_limit and card_limit < limit:
        print("              fastest under %.0f GB, which fits on the graphics card" % (card_limit / GB))
    return result


def free_memory():
    """Memory available right now, or None if this system doesn't say."""
    try:
        if SYSTEM == "Windows":
            return memory_status().free
        with open("/proc/meminfo", encoding="utf-8") as f:
            return int(re.search(r"MemAvailable:\s*(\d+)", f.read()).group(1)) * 1024
    except (OSError, AttributeError):
        return None


# ---------- 2. the models ----------

def find_lms():
    homes = [os.path.join(HOME, ".lmstudio")]
    try:
        with open(os.path.join(HOME, ".lmstudio-home-pointer"), encoding="utf-8") as f:
            homes.insert(0, f.read().strip())
    except OSError:
        pass
    exe = "lms.exe" if SYSTEM == "Windows" else "lms"
    for path in [os.path.join(h, "bin", exe) for h in homes]:
        if os.path.isfile(path):
            return path
    return shutil.which("lms")


def lms_folder(lms):
    """Where LM Studio keeps its models."""
    home = os.path.dirname(os.path.dirname(lms))
    setting = re.search(r'"downloadsFolder"\s*:\s*("(?:\\.|[^"\\])*")', read_text(os.path.join(home, "settings.json")))
    return json.loads(setting.group(1)) if setting else os.path.join(home, "models")


def lms_json(lms, *args):
    ok, out, everything = run([lms] + list(args) + ["--json"], 90)
    try:
        return json.loads(out[max(out.find("["), 0):])      # skip any message before the list
    except ValueError:
        raise Problem("LM Studio didn't answer.\n  Details: " + everything[-300:],
                      "Open the LM Studio app, then try again.", TIP_HEALTH)


def make_model(app, model_id, name=None, size=0, tools=True, vision=False, longest=CONTEXT, port=0):
    """Describe a model, and work out what it's good at from its details and name."""
    name = name or model_id
    text = (model_id + " " + name).lower()
    # In "24B-A2B", only 2 of the 24 parts work on each word, so it runs much faster.
    parts = re.search(r"(\d+(?:\.\d+)?)b-a(\d+(?:\.\d+)?)b", text)
    share = min(float(parts.group(2)) / float(parts.group(1)), 1) if parts and float(parts.group(1)) else 1
    return {
        "app": app, "id": model_id, "name": name, "size": size, "tools": tools, "vision": vision,
        "max": longest, "port": port, "work": size * share,
        "coder": bool(re.search(r"cod(er|e|ing)\b|devstral|codestral|starcoder", text)),
        "thinker": bool(re.search(r"think|reason|\br1\b|qwq|gpt-oss|lfm2\.5-(8|24)b|qwen-?(3|4)(?!-coder)|glm-?[45]|inkling", text)),
        "uncensored": bool(re.search(r"uncensored|abliterated|heretic", text)),
    }


def lmstudio_models(lms):
    return [make_model("lmstudio", m["modelKey"], m.get("displayName"), m.get("sizeBytes") or 0,
                       bool(m.get("trainedForToolUse")), bool(m.get("vision")), m.get("maxContextLength") or CONTEXT,
                       LMS_PORT) for m in lms_json(lms, "ls", "--llm")]


def ollama_models():
    base = "http://127.0.0.1:%d" % OLLAMA_PORT
    tags = get_json(base + "/api/tags")
    if tags is None:
        return None
    found = []
    for m in tags.get("models") or []:
        name = m.get("name") or m.get("model")
        if not name or m.get("remote_host"):  # "cloud" models don't run on this computer
            continue
        info = get_json(base + "/api/show", {"model": name}, 15) or {}
        can = info.get("capabilities") or []
        if can and "completion" not in can:
            continue
        sizes = [v for k, v in (info.get("model_info") or {}).items()
                 if k.endswith(".context_length") and isinstance(v, int)]
        found.append(make_model("ollama", name, None, m.get("size") or 0, "tools" in can, "vision" in can,
                                max(sizes or [CONTEXT]), OLLAMA_PORT))
    return found


def other_models(ports):
    """Models in any other app that speaks the common "OpenAI" format."""
    found = []
    for port, app in sorted(ports.items()):
        reply = get_json("http://127.0.0.1:%d/v1/models" % port, timeout=2)
        entries = reply.get("data") if isinstance(reply, dict) and reply.get("object") == "list" else None
        for m in entries if isinstance(entries, list) else []:
            name = m.get("id") if isinstance(m, dict) else None
            if not isinstance(name, str) or re.search(r"embed|rerank|whisper|\btts\b|\bbge\b", name.lower()):
                continue
            meta = m.get("meta") if isinstance(m.get("meta"), dict) else {}
            longest = m.get("max_model_len") or meta.get("n_ctx") or CONTEXT
            found.append(make_model("local-%d" % port, name, os.path.basename(name), meta.get("size") or 0,
                                    longest=longest, port=port))
    return found


def app_name(m):
    return MANAGED.get(m["app"], "port %d" % m["port"])


def find_models(pc, ports, quiet=False):
    rows = []
    with Loader("Looking for your models", quiet=True):
        found = search_models(pc, ports, rows)
    if not quiet:
        heading("Looking for models")
    for text, important in rows:
        if important or not quiet:
            print(text)
    return found


def search_models(pc, ports, rows):
    """Returns (models, lms). Adds lines for the person to rows, as (text, important)."""
    def tell(text):
        rows.append((text, False))
    models, lms = [], find_lms()
    if lms:
        try:
            try:
                found = lmstudio_models(lms)
            except Problem:         # it may be asleep, such as right after the computer starts
                run([lms, "daemon", "up"], 90)
                time.sleep(2)
                found = lmstudio_models(lms)
            tell("  LM Studio:  %d found" % len(found))
            models += found
        except Problem as e:
            rows.append(("  LM Studio:  " + str(e), True))
            lms = None
    else:
        tell("  LM Studio:  not installed, or never opened")
    found = ollama_models()
    if found is not None:
        tell("  Ollama:     %d found" % len(found))
        models += found
    elif shutil.which("ollama"):
        tell("  Ollama:     installed but not running. Open it, then run this again to include its models")
    else:
        tell("  Ollama:     not installed")
    models += llama_models()
    found = other_models(ports)
    for port in sorted({m["port"] for m in found}):
        tell("  Port %-6d %d found (%s?)" % (port, sum(m["port"] == port for m in found), ports[port]))
    models += found
    for m in models:
        m["fits"] = not pc["limit"] or m["size"] <= pc["limit"]
    models.sort(key=lambda m: (m["app"], m["id"]))
    return models, lms


def good_at(m):
    words = [w for w, yes in (("code", m["coder"]), ("thinking", m["thinker"]), ("images", m["vision"]),
                              ("tools", m["tools"])) if yes]
    return "good at: " + ", ".join(words) if words else "general chat"


def show_models(models, active=(), best=None):
    heading("Your models")
    for i, m in enumerate(models, 1):
        notes = ["%.1f GB" % (m["size"] / GB) if m["size"] else "size unknown", app_name(m),
                 paint("makes pictures (use local-ai run)", "yellow") if makes_pictures(m) else good_at(m)]
        if (m["app"], m["id"]) in active:
            notes.append(paint("RUNNING", "green"))
        if m is best:
            notes.append(paint("RECOMMENDED", "green"))
        if not m["fits"]:
            notes.append(paint("TOO BIG for this computer", "red"))
        if not m["tools"]:
            notes.append("may not work well in OpenCode")
        if m["max"] < MIN_CONTEXT:
            notes.append("holds too little text for OpenCode")
        print("  %d. %s\n       %s" % (i, m["id"], ", ".join(notes)))


# ---------- 3. choosing models and settings ----------

def on_card(m, pc):
    return pc["apple"] or bool(pc["card_limit"] and m["size"] <= pc["card_limit"])


def score(m, job, pc):
    """Higher is better. None means the model can't do this job here."""
    if not m["fits"] or m["max"] < MIN_CONTEXT or (job == "images" and not m["vision"]):
        return None
    points = 2 * math.log2(m["size"] / GB + 1) if m["size"] else 4      # bigger models usually know more
    slow = m["work"] / GB if m["size"] else 4
    points -= slow * ((0.05 if on_card(m, pc) else 0.4) + (0.6 if job == "quick" else 0))
    points += 3 if m["tools"] else 0
    points += 2 if m["coder"] and job in ("code", "security") else 0
    points += 2 if m["thinker"] and job in ("plan", "security") else 0
    points += 1 if m["uncensored"] and job == "security" else 0         # refuses fewer security questions
    return points


def best_for(models, job, pc):
    rated = [(score(m, job, pc), m) for m in models]
    return max([r for r in rated if r[0] is not None], key=lambda r: r[0], default=(0, None))[1]


def why(m, job, pc):
    reasons = [text for text, yes in (
        ("made for code", m["coder"] and job in ("code", "security")),
        ("thinks before answering", m["thinker"] and job in ("plan", "security")),
        ("can see images", job == "images"),
        ("refuses less", m["uncensored"] and job == "security"),
        ("can use tools", m["tools"]),
        ("fits your graphics", on_card(m, pc)),
        ("light to run for its size", m["work"] < m["size"] * 0.5)) if yes]
    return ", ".join(reasons) or "the best fit you have"


def job_from_words(text):
    """Work out the job from a description. Returns None if nothing matches."""
    hits = {job: len(re.findall(r"\b(?:%s)\b" % words, text.lower())) for job, (_, words) in JOBS.items()}
    if hits["images"]:
        return "images"        # only some models can see, so this always decides it
    if hits["security"]:
        return "security"
    job = max(hits, key=hits.get)
    return job if hits[job] else None


def choose(models, want, pc):
    """Find a model from a number, a name, a job or a description. Returns (model, job or None)."""
    want = want.strip()
    if want.isdigit():
        if 1 <= int(want) <= len(models):
            return models[int(want) - 1], None
        raise Problem("there's no model number %s. You have %d model%s." % (
            want, len(models), "" if len(models) == 1 else "s"), TIP_LIST)
    same = [m for m in models if m["id"].lower() == want.lower()]
    job = want.lower() if want.lower() in JOBS else None
    part = [m for m in models if want.lower() in m["id"].lower()] if want and not job else []
    if len(same or part) == 1:
        return (same or part)[0], None
    if len(same or part) > 1:
        raise Problem("'%s' matches more than one model: %s" % (want, ", ".join(m["id"] for m in same or part)),
                      "Type more of the name, or use its number.", TIP_LIST)
    job = job or job_from_words(want)
    if not job:
        near = difflib.get_close_matches(want.lower(), [m["id"].lower() for m in models] + list(JOBS), 1, 0.5)
        raise Problem("I couldn't match '%s' to a model or a job." % want,
                      *([("local-ai start " + near[0], "Did you mean this?")] if near else []),
                      TIP_LIST, "Jobs you can use: " + ", ".join(JOBS))
    m = best_for(models, job, pc)
    if not m:
        raise Problem("none of your models can do this job on this computer: " + JOBS[job][0],
                      "Download a model that can, then install it with: local-ai llm-setup",
                      ("local-ai recommend", "See what your models are good at"))
    return m, job


def memory_needed(m, context, lms, pc):
    """Bytes of memory a model needs at this context size."""
    if m["app"] == "lmstudio" and lms:
        text = run([lms, "load", m["id"], "-c", str(context), "--estimate-only", "-y"] + gpu_option(m, pc), 60)[2]
        found = re.search(r"Total Memory:\s*([\d.]+)\s*([GM])iB", text)
        if found:       # its "will fail" advice also counts models already running, so only use the size
            return float(found.group(1)) * 1024 ** (3 if found.group(2) == "G" else 2)
    return m["size"] * 1.05 + context * 100000     # a careful guess


def family_style(name):
    return next((dict(v) for pattern, v in FAMILIES if re.search(pattern, name.lower())), {})


def best_settings(m, lms, pc):
    """Settings for this model on this computer."""
    fast = on_card(m, pc)
    sizes = [131072, 65536, CONTEXT, MIN_CONTEXT] if fast else [CONTEXT, MIN_CONTEXT]
    limit = pc["limit"] if pc["apple"] or not fast else pc["card_limit"]
    context = min(MIN_CONTEXT, m["max"])
    if m["app"] not in MANAGED:
        context = m["max"]          # that app has already decided
    else:
        for size in sizes:
            if size <= m["max"]:
                need = memory_needed(m, size, lms, pc)
                if not limit or need <= limit:
                    context = size
                    break
    style = family_style(m["id"])
    if m["app"] != "lmstudio":      # other apps don't all accept the rest
        style = {k: v for k, v in style.items() if k in ("temperature", "top_p")}
    return {"context": context, "output": min(8192, context // 4), "style": style}


def show_settings(m, best, pc):
    where = "graphics" if on_card(m, pc) else "processor and graphics" if pc["card_limit"] else "processor"
    print("     Runs on:       " + where + ("" if m["app"] in ("lmstudio", "llamacpp") else " (%s decides)" % app_name(m)))
    print("     Conversation:  %s tokens, up to %s per answer" % (format(best["context"], ","), format(best["output"], ",")))
    print("     Answer style:  " + (", ".join("%s %s" % i for i in best["style"].items()) + " (from its maker)"
                                    if best["style"] else "the app's own defaults"))
    if pc["limit"] and not on_card(m, pc) and m["work"] > 3 * GB:
        print("     Speed:         likely slow here. A smaller model, or one with 'A3B' in its name, would be faster")


# ---------- 4. OpenCode ----------

LOCAL_ADDRESS = re.compile(r"https?://(127\.0\.0\.1|localhost|\[::1\])[:/]")
OUR_MODEL = re.compile(r"(lmstudio|ollama|llamacpp|local-\d+)/")


def find_opencode():
    """The path of OpenCode's command-line program, or None."""
    local, programs = os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles", "")
    places = {
        "Linux": ["/opt/OpenCode/resources/opencode-cli"],
        "macOS": [os.path.join(p, "Applications/OpenCode.app/Contents/Resources/opencode-cli") for p in ("/", HOME)],
        "Windows": [os.path.join(p, "OpenCode", "resources", "opencode-cli.exe")
                    for p in (os.path.join(local, "Programs"), programs) if p],
    }.get(SYSTEM, [])
    for path in [shutil.which("opencode"), os.path.join(HOME, ".opencode", "bin", "opencode")] + places:
        if path and os.path.isfile(path):
            return path
    return None


def opencode_version():
    """Returns (found, version). The version is '' when it can't be read."""
    path = find_opencode()
    if path:
        m = re.search(r"\d+\.\d+\.\d+", run([path, "--version"], 30)[1])
        return True, m.group(0) if m else ""
    return os.path.isdir(CONFIG_DIR), ""


def read_settings(path):
    """Read JSON that may contain // comments and trailing commas. Returns (settings, had comments)."""
    with open(path, encoding="utf-8-sig") as f:
        text = f.read()
    if not text.strip():
        return {}, False
    comments = []

    def drop(m):
        if m.group(1):
            return m.group(1)      # normal text in quotes: keep
        comments.append(1)
        return " "
    try:
        clean = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', drop, text, flags=re.S)
        clean = re.sub(r'("(?:\\.|[^"\\])*")|,(?=\s*[}\]])', lambda m: m.group(1) or "", clean, flags=re.S)
        settings = json.loads(clean)
    except ValueError as e:
        raise Problem("your OpenCode settings have a typing mistake, so I left them alone.\n"
                      "  File: %s\n  Mistake: %s" % (path, e),
                      "Correct that line, or restore a backup from the same folder.")
    if not isinstance(settings, dict):
        raise Problem("your OpenCode settings aren't in the expected format, so I left them alone.\n  File: " + path)
    return settings, bool(comments)


def section(parent, key):
    value = parent.setdefault(key, {})
    if not isinstance(value, dict):
        raise Problem('the "%s" part of your OpenCode settings isn\'t in the expected format, so I left it alone.' % key)
    return value


def add_models(settings, models, lms, pc, include_big, retune=False):
    settings.setdefault("$schema", "https://opencode.ai/config.json")
    providers = section(settings, "providers")
    for app in sorted({m["app"] for m in models}):
        mine = [m for m in models if m["app"] == app]
        provider = section(providers, app)
        if app not in ("lmstudio", "ollama"):
            provider.setdefault("name", app_name(mine[0]) + " (local)")
            provider.setdefault("package", "@opencode/ai/providers/openai-compatible")
        options = section(provider, "settings")
        # Local models can be slow, so let OpenCode wait for them.
        for key, value in (("baseURL", "http://127.0.0.1:%d/v1" % mine[0]["port"]), ("timeout", False),
                           ("headerTimeout", False), ("chunkTimeout", 1800000)):
            options.setdefault(key, value)
        if not LOCAL_ADDRESS.match(str(options["baseURL"])):
            note("Your %s address isn't on this computer: %s" % (app, options["baseURL"]))
        entries = section(provider, "models")
        for m in mine:
            new = m["id"] not in entries
            entry = section(entries, m["id"])
            entry.setdefault("name", m["name"] + " (local)")
            if new or retune or "limit" not in entry:
                best = best_settings(m, lms, pc)
                if retune:
                    for key in ("limit", "body", "capabilities"):
                        entry.pop(key, None)
                entry.setdefault("limit", {"context": best["context"], "output": best["output"]})
                if (new or retune) and best["style"]:
                    entry["body"] = best["style"]
            entry.setdefault("capabilities", {"tools": m["tools"], "output": ["text"],
                                              "input": ["text", "image"] if m["vision"] else ["text"]})
            if include_big:
                entry.pop("disabled", None)
            elif not m["fits"]:
                entry.setdefault("disabled", True)


def add_safety(settings, title_model):
    """Ask before risky actions, and keep chat titles on this computer. Only fills in what's missing."""
    def rule(action, effect, resource="*"):
        return {"action": action, "resource": resource, "effect": effect}
    agents = section(settings, "agents")
    if "permissions" not in settings and "permission" not in settings:
        servers = (settings.get("mcp") or {}).get("servers") or {}
        tools = [re.sub(r"[^A-Za-z0-9_-]", "_", name) + "_*" for name in servers]
        settings["permissions"] = [rule(a, "ask") for a in (
            ["shell", "edit", "external_directory", "webfetch", "websearch"] + tools)]
        for name, rules in (("title", [rule("*", "deny")]), ("summary", [rule("*", "deny")]),
                            ("explore", [rule("edit", "deny")]),
                            ("plan", [rule("edit", "deny"), rule("edit", "allow", "*/.opencode/plan/*")])):
            section(agents, name).setdefault("permissions", rules)
    if title_model and "small_model" not in settings:
        section(agents, "title").setdefault("model", "%s/%s" % (title_model["app"], title_model["id"]))


def save_settings(path, settings, existed, keep_backup=True):
    """Returns the backup's path, or None if no backup was made."""
    os.makedirs(CONFIG_DIR, exist_ok=True)
    path = os.path.realpath(path)  # keep a linked settings file linked
    backup = None
    if existed and keep_backup:
        name, extra = "%s.backup-%s" % (path, time.strftime("%Y%m%d-%H%M%S")), 1
        backup = name
        while os.path.exists(backup):       # never replace an earlier backup
            extra += 1
            backup = "%s-%d" % (name, extra)
        shutil.copy2(path, backup)
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as f:
        json.dump(settings, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.chmod(temporary, os.stat(path).st_mode & 0o777 if existed else 0o600)
    os.replace(temporary, path)
    return backup


def settings_path():
    """OpenCode's settings file. If both kinds exist, the .jsonc one is used."""
    return next((p for p in (os.path.join(CONFIG_DIR, n) for n in ("opencode.jsonc", "opencode.json"))
                 if os.path.isfile(p)), os.path.join(CONFIG_DIR, "opencode.json"))


def load_settings():
    return read_settings(settings_path())[0] if os.path.isfile(settings_path()) else {}


def in_opencode(m, settings=None):
    """True if OpenCode's settings list this model."""
    try:
        return m["id"] in (load_settings() if settings is None else settings)["providers"][m["app"]]["models"]
    except (KeyError, TypeError, Problem):
        return False


def opencode_name(m):
    try:
        return load_settings()["providers"][m["app"]]["models"][m["id"]]["name"]
    except (KeyError, TypeError, Problem):
        return m["id"]


def change_opencode(edit, quiet=False, small=False):
    """Read OpenCode's settings, let edit() change them, then save.

    A backup is made first, except for small changes to values this script manages itself."""
    found, version = opencode_version()
    if version and int(version.split(".")[0]) < 2:
        raise Problem("your OpenCode is version %s, but local-ai needs version 2." % version,
                      "Update OpenCode from https://opencode.ai, then try again.")
    if not quiet:
        heading("OpenCode")
        print("  App:      " + ("version " + version if version else "found, version unknown" if found else
                                "not found. Get it from https://opencode.ai (your settings will be ready for it)"))
    path = settings_path()
    existed = os.path.isfile(path)
    settings, comments = read_settings(path) if existed else ({}, False)
    before = json.dumps(settings, sort_keys=True)
    edit(settings)
    if json.dumps(settings, sort_keys=True) == before:
        if not quiet:
            print("  Settings: already up to date")
        return settings
    if comments:
        small = False       # saving removes comments, so always keep the original
    backup = save_settings(path, settings, existed, not small)
    if small:
        return settings
    print("  Settings: updated " + path)
    if backup:
        print("  Backup:   " + backup)
    if comments:
        note("Your // comments were removed, but they're still in the backup")
    return settings


def saved_context(settings, m):
    """The conversation size OpenCode expects for this model."""
    try:
        value = settings["providers"][m["app"]]["models"][m["id"]]["limit"]["context"]
        return value if isinstance(value, int) and value >= MIN_CONTEXT else CONTEXT
    except (KeyError, TypeError):
        return CONTEXT


def wanted_context(m, lms, pc):
    """The conversation size to start this model with."""
    try:
        settings = load_settings()
    except Problem:
        settings = {}
    if in_opencode(m, settings):
        return min(saved_context(settings, m), m["max"])
    return best_settings(m, lms, pc)["context"]


def sync_opencode(m, lms, pc):
    """After a start: if OpenCode is set up, make sure it matches the model that is running."""
    try:
        providers = load_settings().get("providers") or {}
        if not any(OUR_MODEL.match(name + "/") for name in providers):
            return      # not set up yet

        def edit(settings):
            add_models(settings, [m], lms, pc, "--include-big" in OPTS)
            title = section(section(settings, "agents"), "title")
            old = title.get("model")
            if (old is None and "small_model" not in settings) or OUR_MODEL.match(str(old)):
                title["model"] = "%s/%s" % (m["app"], m["id"])
            context = m.get("context")
            if context and MIN_CONTEXT <= context < saved_context(settings, m):
                entry = section(section(section(section(settings, "providers"), m["app"]), "models"), m["id"])
                entry["limit"] = {"context": context, "output": min(8192, context // 4)}
        change_opencode(edit, quiet=True, small=True)
    except Problem as problem:
        note("The model is running, but OpenCode wasn't updated: %s" % problem)


# ---------- 5. running and installing models ----------

def interactive():
    """True if a person is there to answer questions."""
    try:
        return "--yes" not in OPTS and "--background" not in OPTS and sys.stdin.isatty() and sys.stdout.isatty()
    except (AttributeError, ValueError):
        return False


def ask(question, default=""):
    return input(question).strip() if interactive() else default


def yes(question):
    return ask(question + " [Y/n] ", "y").lower() in ("", "y", "yes")


def read_state():
    try:
        with open(os.path.join(DATA_DIR, "state.json"), encoding="utf-8") as f:
            state = json.load(f)
        if isinstance(state, dict):
            return state
    except (OSError, ValueError):
        pass
    try:        # from an earlier version
        with open(os.path.join(DATA_DIR, "model"), encoding="utf-8") as f:
            return {"last": ["lmstudio", f.read().strip()]}
    except OSError:
        return {}


def write_file(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(path + ".tmp", path)


def change_state(**changes):
    state = read_state()
    state.update(changes)
    write_file(os.path.join(DATA_DIR, "state.json"), json.dumps(state, indent=2) + "\n")


def spawn(command, log):
    """Start a program that keeps running after this script ends. Returns its process number."""
    os.makedirs(DATA_DIR, exist_ok=True)
    extra = {"creationflags": 0x08000200} if os.name == "nt" else {"start_new_session": True}
    with open(os.path.join(DATA_DIR, log), "wb") as out:
        return subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=out, **extra).pid


def wait_for(check, seconds):
    end = time.time() + seconds
    while True:
        if check():
            return True
        if time.time() > end:
            return False
        time.sleep(0.5)


def server_url(port):
    return "http://127.0.0.1:%d" % port


# --- what is running ---

def lmstudio_on():
    return get_json(server_url(LMS_PORT) + "/v1/models") is not None


def lmstudio_loaded(lms):
    return [m for m in lms_json(lms, "ps") if m.get("type") == "llm"] if lms else []


def ollama_loaded():
    return [m for m in (get_json(server_url(OLLAMA_PORT) + "/api/ps") or {}).get("models") or [] if m.get("name")]


def llama_loaded():
    """The model in the llama.cpp server this script started, or None."""
    reply = get_json(server_url(LLAMA_PORT) + "/v1/models", timeout=2)
    names = [m.get("id") for m in reply.get("data") or []] if isinstance(reply, dict) else []
    mine = read_state().get("server") or {}
    return mine if mine.get("id") in names else None


def running(lms):
    """Every loaded model: app, id, handle (name to unload it by), context and busy."""
    found = [{"app": "lmstudio", "id": m.get("modelKey"), "handle": m.get("identifier") or m.get("modelKey"),
              "context": m.get("contextLength"), "busy": m.get("status", "idle") != "idle"} for m in lmstudio_loaded(lms)]
    found += [{"app": "ollama", "id": m["name"], "handle": m["name"], "context": m.get("context_length"),
               "busy": False} for m in ollama_loaded()]
    server = llama_loaded()
    if server:
        found.append({"app": "llamacpp", "id": server["id"], "handle": server["id"],
                      "context": server.get("context"), "busy": False})
    return found


# --- starting and stopping ---

def check_private(port, app):
    if open_to_network(port):
        raise Problem("other devices on your network can reach %s." % app,
                      "Turn off network access in its settings, then try again.")


def start_lmstudio_server(lms):
    if not lmstudio_on():
        command = [lms, "server", "start", "--port", str(LMS_PORT), "--bind", "127.0.0.1"]
        with Loader("Starting LM Studio", "start:lmstudio"):
            details = run(command, 120)[2]
            ready = wait_for(lmstudio_on, 15)
            if not ready:
                run([lms, "daemon", "up"], 60)
                details = run(command, 120)[2]
                ready = wait_for(lmstudio_on, 30)
            if not ready:
                raise Problem("LM Studio didn't start.\n  Details: " + details[-300:],
                              "Open the LM Studio app, then try again.")
        if open_to_network(LMS_PORT):
            run([lms, "server", "stop"], 60)        # never leave it open to others
            raise Problem("LM Studio let other devices on your network in, so I stopped it.",
                          "Turn off network access in its settings, then try again.")
    check_private(LMS_PORT, "LM Studio")


def start_ollama_server():
    if get_json(server_url(OLLAMA_PORT) + "/api/tags") is None:
        program = shutil.which("ollama")
        if not program:
            raise Problem("Ollama isn't installed.", "Get it from https://ollama.com/download")
        with Loader("Starting Ollama", "start:ollama"):
            spawn([program, "serve"], "ollama.log")
            ready = wait_for(lambda: get_json(server_url(OLLAMA_PORT) + "/api/tags") is not None, 40)
        if not ready:
            raise Problem("Ollama didn't start.", "Open the Ollama app, then try again.")
    check_private(OLLAMA_PORT, "Ollama")


def gpu_option(m, pc):
    if on_card(m, pc):
        return ["--gpu", "max"]
    return [] if pc["card_limit"] else ["--gpu", "off"]     # built-in graphics are usually slower


def load(m, lms, pc, context):
    """Load a model. Returns the conversation size it really has, or raises Problem."""
    sizes = sorted({min(c, m["max"]) for c in (context, CONTEXT, MIN_CONTEXT) if c <= context} or {context}, reverse=True)
    details = ""
    for size in sizes:
        with Loader("Loading " + m["id"], "load:%s:%s" % (m["app"], m["id"])):
            if m["app"] == "lmstudio":
                details = run([lms, "load", m["id"], "--parallel", "1", "--identifier", m["id"], "-y", "-c", str(size)]
                              + gpu_option(m, pc), 900)[2]
                loaded = any(x["app"] == "lmstudio" and x["handle"] == m["id"] for x in running(lms))
            elif m["app"] == "ollama":
                reply = get_json(server_url(OLLAMA_PORT) + "/api/generate", {"model": m["id"], "keep_alive": -1}, 900)
                loaded = reply is not None and "error" not in reply
                size = next((x["context"] for x in running(None) if x["app"] == "ollama" and x["id"] == m["id"]), None) or size
            else:
                loaded, details = start_llama_server(m, pc, size)
        if loaded:
            if size < context:
                note("There was only room for %s tokens, so keep chats short. To try for more later,\n"
                     "    close other apps, run local-ai tune, then local-ai start" % format(size, ","))
            return size
        if m["app"] == "ollama":
            break
    raise Problem("the model didn't load." + ("\n  Details: " + details[-300:] if details else ""), TIP_CLOSE,
                  ("local-ai recommend", "See which model suits this computer"))


def llama_in(pattern):
    name = "llama-server.exe" if SYSTEM == "Windows" else "llama-server"      # not llama-server-impl.dll
    return glob.glob(os.path.join(pattern, "**", name), recursive=True)


def llama_program():
    """llama.cpp's server: the person's own one, or the newest that local-ai setup downloaded."""
    found = llama_in(os.path.join(glob.escape(LLAMA_DIR), "b*"))
    return shutil.which("llama-server") or max(found, key=os.path.getmtime, default=None)


def start_llama_server(m, pc, context):
    program = llama_program()
    if not program:
        raise Problem("llama.cpp's llama-server program wasn't found.", TIP_ALL)
    path = (read_state().get("files") or {}).get(m["id"], {}).get("path", "")
    if not os.path.isfile(path):
        raise Problem("the model file is missing: %s" % path, "Put the file back, or install it again.", TIP_INSTALL)
    if get_json(server_url(LLAMA_PORT) + "/v1/models", timeout=2) is not None:
        raise Problem("another program is already using port %d." % LLAMA_PORT, "Close that program, then try again.")
    quiet = NO_THINKING.search(m["id"]) and "--reasoning " in run([program, "--help"], 30)[2]    # older versions don't have it
    pid = spawn([program, "-m", path, "--alias", m["id"], "--host", "127.0.0.1", "--port", str(LLAMA_PORT),
                 "-c", str(context), "-ngl", "999" if on_card(m, pc) else "0", "--parallel", "1", "--jinja"]
                + (["--reasoning", "off"] if quiet else []), "llama.log")

    def ended():
        try:
            if os.name != "nt" and os.waitpid(pid, os.WNOHANG)[0] == pid:
                return True
        except OSError:
            pass
        return False
    ready = []

    def check():
        ready[:] = [(get_json(server_url(LLAMA_PORT) + "/health", timeout=2) or {}).get("status") == "ok"]
        return ready[0] or ended()
    wait_for(check, 600)
    if ready and ready[0]:
        change_state(server={"id": m["id"], "pid": pid, "context": context})
        return True, ""
    stop_process(pid)
    with open(os.path.join(DATA_DIR, "llama.log"), encoding="utf-8", errors="replace") as f:
        return False, f.read()[-300:]


def stop_process(pid):
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return      # already gone

    def gone():
        try:
            if os.name == "nt":
                return llama_loaded() is None
            try:
                if os.waitpid(pid, os.WNOHANG)[0] == pid:
                    return True
            except ChildProcessError:
                pass        # started by an earlier run
            os.kill(pid, 0)
            return False
        except OSError:
            return True
    wait_for(gone, 20)      # its memory is only free once it has closed


def unload(item, lms):
    if item["app"] == "lmstudio":
        run([lms, "unload", item["handle"]], 60)
    elif item["app"] == "ollama":
        get_json(server_url(OLLAMA_PORT) + "/api/generate", {"model": item["id"], "keep_alive": 0}, 60)
        wait_for(lambda: item["id"] not in [m["name"] for m in ollama_loaded()], 15)
    else:
        server = llama_loaded()     # only stop it if it's really the server this script started
        if server:
            stop_process(server["pid"])
            wait_for(lambda: llama_loaded() is None, 15)
            change_state(server=None)


def fits_together(m, others, models, pc):
    sizes = {(x["app"], x["id"]): x["size"] for x in models}
    total = m["size"] + sum(sizes.get((o["app"], o["id"]), 0) for o in others)
    return not pc["limit"] or total * 1.05 <= pc["limit"]


def roomier_ollama_model(m, context):
    """Ollama gives models little room by default. Make a copy with more; it shares the same files."""
    size = min(context, m["max"])
    name = "%s-%dk" % (re.sub(r":latest$", "", m["id"]), size // 1024)
    print("  Ollama's normal setting is too small for OpenCode, so I'm making a version with more room: " + name)
    reply = get_json(server_url(OLLAMA_PORT) + "/api/create",
                     {"model": name, "from": m["id"], "parameters": {"num_ctx": size}, "stream": False}, 300)
    if not reply or reply.get("status") != "success":
        return None
    return dict(m, id=name if ":" in name else name + ":latest", name=name)


def start_model(m, models, lms, pc, alongside=False):
    """Start a model, by default as the only one. Returns the model that is really running."""
    if m["app"] not in MANAGED:
        print("  %s is already running in its own app" % m["id"])
        return m
    if m["app"] == "ollama":        # use the version with more room if there is one
        name = re.sub(r":latest$", "", m["id"]) + "-%dk" % (CONTEXT // 1024)
        m = next((x for x in models if x["app"] == "ollama" and x["id"] in (name, name + ":latest")), m)
    if not m["fits"] and "--include-big" not in OPTS:
        raise Problem("%s is too big for this computer and could freeze it." % m["id"],
                      ("local-ai recommend", "See which model suits this computer"),
                      "To try anyway, add --include-big")
    now = running(lms)
    others = [x for x in now if (x["app"], x["id"]) != (m["app"], m["id"])]
    mine = [x for x in now if x not in others]
    want = wanted_context(m, lms, pc)
    if any(x["busy"] for x in ([] if alongside else others) + (mine if len(mine) > 1 else [])):
        raise Problem("a model is still answering.", "Wait for it to finish, then try again.",
                      ("local-ai stop", "Stop it now and lose that answer"))
    if alongside and others and not fits_together(m, others, models, pc):
        raise Problem("there isn't enough memory to run these models together.",
                      "Leave out --alongside to switch models instead.")
    if m["app"] == "lmstudio":
        start_lmstudio_server(lms)
        now = running(lms)
        mine = [x for x in now if (x["app"], x["id"]) == (m["app"], m["id"])]
    elif m["app"] == "ollama":
        start_ollama_server()
    if alongside and m["app"] == "llamacpp" and any(x["app"] == "llamacpp" for x in others):
        raise Problem("local-ai runs one llama.cpp model at a time.", "Leave out --alongside to switch models instead.")
    if not alongside:
        for x in others:
            with Loader("Stopping " + x["id"]):
                unload(x, lms)
    if len(mine) == 1 and mine[0]["busy"] and (mine[0]["context"] or want) < min(MIN_CONTEXT, want):
        raise Problem("%s is still answering, and needs a restart to get more room." % m["id"],
                      "Wait for it to finish, then try again.")
    if len(mine) == 1 and (mine[0]["busy"] or (mine[0]["context"] or want) >= want):
        print("  %s is already running" % m["id"])
        change_state(last=[m["app"], m["id"]])
        return dict(m, context=mine[0]["context"])
    for x in mine:
        print("  Reloading it with more room...")
        unload(x, lms)
    try:
        free = free_memory()
        if free and "--include-big" not in OPTS and not pc["card_limit"] and m["size"] + GB > free:
            raise Problem("it needs about %.0f GB of memory, but only %.0f GB is free." % ((m["size"] + GB) / GB, free / GB),
                          TIP_CLOSE)
        context = load(m, lms, pc, want)
        if m["app"] == "ollama" and context < MIN_CONTEXT <= m["max"]:
            bigger = roomier_ollama_model(m, want)
            if bigger:
                unload({"app": "ollama", "id": m["id"]}, lms)
                m, context = bigger, load(bigger, lms, pc, want)
    except Problem as problem:
        old = next((x for x in models for o in others if (x["app"], x["id"]) == (o["app"], o["id"])), None)
        if old and not alongside:
            load(old, lms, pc, next(o["context"] for o in others if o["id"] == old["id"]) or CONTEXT)
            raise Problem("%s\n  Your previous model, %s, is running again." % (problem, old["id"]), *problem.tips)
        raise
    change_state(last=[m["app"], m["id"]])
    return dict(m, context=context)


# --- installing a model file ---

def read_gguf(path):
    """Read the description at the start of a model file."""
    kinds = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "f", 7: "?", 10: "Q", 11: "q", 12: "d"}
    facts = {}
    try:
        with open(path, "rb") as f:
            def take(kind):
                size = struct.calcsize("<" + kind)
                return struct.unpack("<" + kind, f.read(size))[0]

            def text():
                size = take("Q")
                if size > 50000000:
                    raise ValueError("damaged")
                return f.read(size)

            def value(kind):
                if kind in kinds:
                    return take(kinds[kind])
                if kind == 8:
                    return text()
                if kind != 9:
                    raise ValueError("damaged")
                inner, count = take("I"), take("Q")
                if inner in kinds:
                    f.seek(count * struct.calcsize("<" + kinds[inner]), 1)
                else:
                    for _ in range(count):
                        value(inner)
                return None
            if f.read(4) != b"GGUF":
                raise Problem("this isn't a GGUF model file.", "Download a file that ends in .gguf")
            if take("I") < 2:
                raise Problem("this GGUF file is too old. Look for a newer download of the model.")
            take("Q")
            for _ in range(min(take("Q"), 10000)):
                key = text().decode("utf-8", "replace")
                found = value(take("I"))
                facts[key] = found.decode("utf-8", "replace") if isinstance(found, bytes) else found
    except (struct.error, ValueError, MemoryError):
        raise Problem("the file is damaged or didn't finish downloading.", "Download the file again, then run this again.")
    return facts


def clean_path(text):
    """Turn a pasted or dragged path into a real one."""
    text = text.strip()
    if text.lower().startswith("file://"):
        text = urllib.parse.unquote(re.sub(r"^file://(localhost)?", "", text, flags=re.I))
        if SYSTEM == "Windows":
            text = text.lstrip("/")
    if len(text) > 1 and text[0] == text[-1] and text[0] in "'\"":
        text = text[1:-1]
    elif SYSTEM != "Windows" and "\\" in text and not os.path.exists(text):
        text = re.sub(r"\\(.)", r"\1", text)      # dragged files have \ before spaces
    return os.path.abspath(os.path.expanduser(text))


def file_parts(path):
    """Big models can be split into numbered files. Returns all of them, first one first."""
    m = re.search(r"-(\d{5})-of-(\d{5})\.gguf$", path, re.I)
    if not m:
        return [path]
    parts = ["%s-%05d-of-%s%s" % (path[:m.start()], i, m.group(2), path[-5:]) for i in range(1, int(m.group(2)) + 1)]
    missing = [os.path.basename(p) for p in parts if not os.path.isfile(p)]
    if missing:
        raise Problem("this model is split into %d files and some are missing: %s" % (len(parts), ", ".join(missing[:3])))
    return parts


def inspect_file(path):
    if os.path.isdir(path):
        raise Problem("that's a folder.", "Paste the path of the .gguf file inside it.")
    if not os.path.isfile(path):
        raise Problem("there's no file at: " + path, "Check the path. You can also drag the file into the Terminal window.",
                      ("local-ai llm-setup", "Look for model files for you"))
    if re.search(r"\.(part|partial|crdownload|download|incomplete)$", path, re.I):
        raise Problem("this file is still downloading.", "Wait for the download to finish, then try again.")
    parts = file_parts(path)
    facts = read_gguf(parts[0])
    kind = facts.get("general.architecture") or ""
    if facts.get("general.type") in ("mmproj", "adapter", "imatrix") or kind == "clip" or "mmproj" in os.path.basename(path).lower():
        raise Problem("this is only an add-on for another model.", "Choose the main model file instead.")
    if re.search(r"^(flux|sd[13x]|sdxl|qwen_?image|z_?image|lumina|wan|hunyuan_?video|ltxv|pixart|auraflow)", kind):
        raise Problem("this model makes pictures or video, so it can't chat or be used in OpenCode.",
                      ("local-ai image", "Make pictures with local-ai's own picture model"))
    if re.search(r"bert|embed", kind):
        raise Problem("this model is for searching text, not for chatting, so it can't be used here.")
    stem = re.sub(r"(-\d{5}-of-\d{5})?\.gguf$", "", os.path.basename(parts[0]), flags=re.I)
    m = make_model("file", stem, size=sum(os.path.getsize(p) for p in parts),
                   tools="tool" in (facts.get("tokenizer.chat_template") or ""),
                   longest=facts.get(kind + ".context_length") or CONTEXT)
    return dict(m, parts=parts)


def find_files(pc, known):
    """Model files in the usual places that aren't installed yet."""
    found, seen = [], set()
    for root in [os.path.join(HOME, "Downloads"), os.path.join(HOME, "Desktop"), os.path.join(HOME, "Documents"), os.getcwd()]:
        depth = root.rstrip(os.sep).count(os.sep)
        for folder, inside, files in os.walk(root):
            inside[:] = [d for d in inside if not d.startswith(".") and d not in ("node_modules", "venv")] \
                if folder.count(os.sep) - depth < 3 else []
            for name in files:
                path = os.path.realpath(os.path.join(folder, name))
                later_part = re.search(r"-(\d{5})-of-\d{5}\.gguf$", name, re.I)
                if not name.lower().endswith(".gguf") or path in seen or (later_part and int(later_part.group(1)) != 1):
                    continue
                seen.add(path)
                try:
                    m = inspect_file(path)
                except (Problem, OSError):
                    continue
                if name.lower() not in known:
                    m["fits"] = not pc["limit"] or m["size"] <= pc["limit"]
                    found.append(m)
        if len(found) > 50:
            break
    return sorted(found, key=lambda m: m["id"].lower())


def installed_apps(lms):
    return [a for a, there in (("lmstudio", lms), ("ollama", shutil.which("ollama") or
            get_json(server_url(OLLAMA_PORT) + "/api/tags")), ("llamacpp", llama_program())) if there]


def need_disk(folder, size):
    while not os.path.isdir(folder):
        folder = os.path.dirname(folder)
    free = shutil.disk_usage(folder).free
    if free < size + SPARE_DISK:
        raise Problem("there isn't enough disk space.",
                      "Free up about %.0f GB, then try again." % ((size + SPARE_DISK - free) / GB + 0.5))


def install_file(m, app, lms, pc):
    """Add a model file to an app. Returns the model as that app knows it."""
    if app == "lmstudio":
        repo = "local-ai/" + (re.sub(r"[^A-Za-z0-9._-]+", "-", m["id"]).strip("-.") or "model")
        for part in m["parts"]:
            command = [lms, "import", part, "--user-repo", repo, "-y"]
            ok, _, details = run(command + ["--hard-link"], 120)        # uses no extra space
            if not ok and "exist" not in details.lower():
                need_disk(HOME, os.path.getsize(part))
                with Loader("Copying the file"):
                    ok, _, details = run(command + ["--copy"], 3600)
                if not ok:
                    raise Problem("LM Studio couldn't add the file.\n  Details: " + details[-300:])
        name, found = os.path.basename(m["parts"][0]).lower(), []

        def check():
            found[:] = [x["modelKey"] for x in lms_json(lms, "ls", "--llm")
                        if os.path.basename((x.get("path") or "").replace("\\", "/")).lower() == name]
            return found
        wait_for(check, 30)
        if not found:
            raise Problem("LM Studio added the file but can't use it.", "Update LM Studio, then try again.")
        return next(x for x in lmstudio_models(lms) if x["id"] == found[0])
    if app == "ollama":
        start_ollama_server()
        need_disk(os.environ.get("OLLAMA_MODELS") or HOME, m["size"])
        best = best_settings(dict(m, app="ollama", port=OLLAMA_PORT), lms, pc)
        source = m["parts"][0]
        if len(m["parts"]) > 1:
            source = re.sub(r"-\d{5}-of-\d{5}(\.gguf)$", r"-*\1", source, flags=re.I)
        lines = ["FROM " + source, "PARAMETER num_ctx %d" % best["context"]]
        lines += ["PARAMETER %s %s" % i for i in family_style(m["id"]).items()]
        name = re.sub(r"[^a-z0-9._-]+", "-", m["id"].lower()).strip("-.")[:80] or "model"
        with tempfile.TemporaryDirectory() as folder:
            recipe = os.path.join(folder, "Modelfile")
            with open(recipe, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
            with Loader("Copying the file into Ollama"):
                ok, _, details = run([shutil.which("ollama") or "ollama", "create", name, "-f", recipe], 3600)
        if not ok:
            raise Problem("Ollama couldn't add the file.\n  Details: " + details[-300:])
        found = next((x for x in ollama_models() or [] if x["id"] in (name, name + ":latest")), None)
        if not found:
            raise Problem("Ollama added the file but can't use it for chat.")
        return found
    files = dict(read_state().get("files") or {})
    files[m["id"]] = {"path": m["parts"][0], "size": m["size"], "tools": m["tools"], "max": m["max"]}
    change_state(files=files)
    return dict(m, app="llamacpp", port=LLAMA_PORT)


def llama_models():
    return [make_model("llamacpp", name, None, f.get("size") or 0, bool(f.get("tools")), False,
                       f.get("max") or CONTEXT, LLAMA_PORT)
            for name, f in (read_state().get("files") or {}).items() if os.path.isfile(f.get("path", ""))]


# ---------- 6. the local-ai command and background start ----------

def python_path(windowless=False):
    """The Python program to use from now on (not one inside a temporary environment)."""
    path = sys.executable or "python3"
    if sys.prefix != sys.base_prefix:
        path = getattr(sys, "_base_executable", None) or path
    if windowless:
        quiet = os.path.join(os.path.dirname(path), "pythonw.exe")
        path = quiet if os.path.isfile(quiet) else path
    return path


def script_path():
    return os.path.join(INSTALL_DIR, "local-ai.py")


def launcher_path():
    return os.path.join(BIN_DIR, "local-ai.cmd" if SYSTEM == "Windows" else "local-ai")


def read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def windows_path(add):
    """Add or remove our folder in the user's PATH setting. Returns True if it changed."""
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
        try:
            value, kind = winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            value, kind = "", winreg.REG_EXPAND_SZ
        parts = [p for p in value.split(";") if p]
        there = [p for p in parts if os.path.normcase(os.path.expandvars(p)).rstrip("\\") == os.path.normcase(BIN_DIR)]
        if bool(there) == add:
            return False
        parts = parts + [BIN_DIR] if add else [p for p in parts if p not in there]
        winreg.SetValueEx(key, "Path", 0, kind, ";".join(parts))
    # Tell Windows, so new Terminal windows see it.
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x1A, 0, ctypes.c_wchar_p("Environment"), 2, 3000, None)
    return True


def shell_files():
    shell = os.path.basename(os.environ.get("SHELL", ""))
    if shell == "fish":
        return [os.path.join(HOME, ".config", "fish", "conf.d", "local-ai.fish")]
    if shell == "zsh" or (not shell and SYSTEM == "macOS"):
        return [os.path.join(os.environ.get("ZDOTDIR") or HOME, ".zshrc")]
    if SYSTEM == "macOS":
        return [os.path.join(HOME, ".bash_profile")]
    return [os.path.join(HOME, ".bashrc")]


def unix_path(add):
    """Add or remove our line in the shell's start-up file. Returns True if it changed."""
    changed = False
    for path in shell_files():
        old = read_text(path)
        lines = [x for x in old.splitlines(True) if MARKER not in x]
        if add:
            line = ("fish_add_path " if path.endswith(".fish") else "export PATH=") + shlex.quote(BIN_DIR)
            line += "" if path.endswith(".fish") else ':"$PATH"'
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += "\n"
            lines.append("%s  # %s\n" % (line, MARKER))
        if "".join(lines) != old:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", errors="surrogateescape") as f:
                f.write("".join(lines))
            changed = True
    return changed


def in_path():
    here = os.path.normcase(os.path.realpath(BIN_DIR))
    return any(p and os.path.normcase(os.path.realpath(p)) == here for p in os.environ.get("PATH", "").split(os.pathsep))


def is_installed():
    return MARKER in read_text(launcher_path()) and os.path.isfile(script_path())


# Commands that only look, so they don't need permission first.
ONLY_LOOKS = ("list", "recommend", "health", "status", "test", "open-code-status", "menu", "uninstall")


def get_permission():
    """The first time, show what local-ai changes and ask the person to accept. Never asks for administrator rights."""
    if os.environ.get("SUDO_USER") and hasattr(os, "geteuid") and os.geteuid() == 0:
        raise Problem("please run this without sudo.", "local-ai doesn't need administrator rights. With sudo it would "
                      "be set up for the wrong user.", "Run the same command again without the word sudo.")
    if is_installed() or read_state().get("accepted"):
        return
    box("LOCAL AI NEEDS YOUR PERMISSION", ["Please read this before the first setup"])
    print("\nIf you accept, local-ai can do these things in your own user account:\n")
    for text in ("Install the local-ai command in: " + INSTALL_DIR,
                 "Add that command to your PATH, so the Terminal can find it",
                 "Start and stop your model apps (LM Studio, Ollama, llama.cpp) and install models in them",
                 "Change OpenCode's settings, with a backup first",
                 "Add the Continue add-on to a code editor, but only if you choose that editor",
                 "Download models, or the llama.cpp program that runs them, but only after you say yes",
                 "Start at login, but only if you ask for it"):
        print("  %s %s" % (mark("ok"), text))
    print("\nIt will not:\n")
    for text in ("Ask for your administrator (root) password, or change your operating system",
                 "Delete your model files or documents",
                 "Send your chats or pictures anywhere, unless you choose --online"):
        print("  %s %s" % (mark("fail"), text))
    print()
    if interactive():
        if ask("Do you accept? Type yes to continue: ").lower() not in ("y", "yes"):
            print("\nNothing was changed. Run this again if you change your mind.")
            sys.exit(1)
    elif "--yes" not in OPTS:
        raise Problem("local-ai needs your permission first.", "Run this in a Terminal window and type yes, or add --yes to accept.")
    change_state(accepted=time.strftime("%Y-%m-%d"))


def install():
    """Copy this script to a permanent place and create the local-ai command."""
    launcher, old = launcher_path(), read_text(launcher_path())
    ours = MARKER in old or "Start, stop, check or switch the local AI models" in old
    if os.path.lexists(launcher) and not ours:
        raise Problem("you already have another program called local-ai, so I didn't replace it: " + launcher,
                      "Rename or remove that program, then run this again.")
    source = os.path.realpath(__file__)
    os.makedirs(INSTALL_DIR, exist_ok=True)
    if source != os.path.realpath(script_path()):
        shutil.copyfile(source, script_path() + ".tmp")
        os.replace(script_path() + ".tmp", script_path())
    python = python_path()
    if SYSTEM == "Windows":
        local = os.environ.get("LOCALAPPDATA")
        if local and os.path.normcase(python).startswith(os.path.normcase(local) + os.sep):
            python = "%LOCALAPPDATA%" + python[len(local):]
        text = '@echo off\r\nrem %s\r\n"%s" -I "%%~dp0local-ai.py" %%*\r\n' % (MARKER, python)
    else:
        python = shlex.quote(python)
        text = '#!/bin/sh\n# %s\n[ -x %s ] && exec %s -I %s "$@"\nexec python3 -I %s "$@"\n' % (
            MARKER, python, python, shlex.quote(script_path()), shlex.quote(script_path()))
    if old != text.replace("\r\n", "\n"):       # Windows may be running this very file
        write_file(launcher, text)
    if SYSTEM != "Windows":
        os.chmod(launcher, 0o755)
    done("The local-ai command is installed (version %s)" % VERSION)
    new_terminal = False
    if not in_path():
        windows_path(True) if SYSTEM == "Windows" else unix_path(True)
        new_terminal = True
    first = shutil.which("local-ai")
    if first and in_path() and os.path.normcase(os.path.realpath(first)) != os.path.normcase(os.path.realpath(launcher)):
        note("Another program called local-ai comes first: " + first)
    if new_terminal:
        note("Open a NEW Terminal window before you type local-ai for the first time.")


def uninstall():
    if not is_installed():
        raise Problem("the local-ai command isn't installed.", "To install it, run setup-local-ai.py")
    if interactive() and not yes("Remove the local-ai command? Your models and settings are kept."):
        cancelled()
        return
    change_state(accepted=None)     # ask again if it's ever installed again
    background(False)
    windows_path(False) if SYSTEM == "Windows" else unix_path(False)
    os.remove(script_path())
    if SYSTEM != "Windows":
        os.remove(launcher_path())
    if MARKER in read_text(image_command_path()):
        os.remove(image_command_path())
    done("Removed the local-ai command")
    print("  Your models, apps and OpenCode settings are still there.")
    if read_state().get("editors"):
        print("  Your code editors still have the Continue add-on. You can remove it on their Extensions page.")
    if os.path.isdir(MODEL_DIR) or os.path.isdir(LLAMA_DIR):
        print("  So are the models and the llama.cpp program that local-ai downloaded. If you don't want them, delete\n"
              "  these folders: %s and %s" % (MODEL_DIR, LLAMA_DIR))
    if os.path.isdir(IMAGE_DIR):
        print("  The picture model is still there too. If you don't want it, delete this folder: " + IMAGE_DIR)
    if SYSTEM == "Windows":      # a .cmd file can't delete itself while it's running
        print("You can also delete this small file: " + launcher_path())


def background_file():
    if SYSTEM == "macOS":
        return os.path.join(HOME, "Library", "LaunchAgents", "local-ai.start.plist")
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config"), "autostart", "local-ai.desktop")


def background_on():
    if SYSTEM != "Windows":
        return os.path.isfile(background_file())
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
            return bool(winreg.QueryValueEx(key, "local-ai")[0])
    except OSError:
        return False


def background(on):
    """Turn the start at login on or off."""
    if SYSTEM == "Windows":
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                                winreg.KEY_WRITE) as key:
            if on:
                command = '"%s" -I "%s" autostart' % (python_path(windowless=True), script_path())
                winreg.SetValueEx(key, "local-ai", 0, winreg.REG_SZ, command)
            else:
                try:
                    winreg.DeleteValue(key, "local-ai")
                except FileNotFoundError:
                    pass
    elif not on:
        if os.path.isfile(background_file()):
            os.remove(background_file())
    elif SYSTEM == "macOS":
        write_file(background_file(), plistlib.dumps({
            "Label": "local-ai.start", "ProgramArguments": [launcher_path(), "autostart"], "RunAtLoad": True,
            "AbandonProcessGroup": True,        # keep the model running when this script ends
            "EnvironmentVariables": {"PATH": os.environ.get("PATH", os.defpath)}}).decode("utf-8"))
    else:
        path = re.sub(r'(["`$\\])', r"\\\1", launcher_path()).replace("\\", "\\\\").replace("%", "%%")
        write_file(background_file(), "[Desktop Entry]\nType=Application\nName=Local AI\n"
                   "Comment=Starts your AI model when you log in\nExec=\"%s\" autostart\nTerminal=false\n"
                   "X-GNOME-Autostart-enabled=true\n" % path)


def do_enable_background(pc, models, lms, words):
    if not is_installed():
        install()
    last = read_state().get("last")
    active = [(x["app"], x["id"]) for x in running(lms)]
    m = next((m for m in models if [m["app"], m["id"]] == last), None) or next(
        (m for m in models if (m["app"], m["id"]) in active), None) or pick_model(models, lms, pc)
    if not m:
        cancelled()
        return
    change_state(last=[m["app"], m["id"]])
    background(True)
    done("Background start is on")
    print("  %s will start each time you log in." % m["id"])
    if m["size"]:
        print("  It uses about %.0f GB of memory while it runs." % math.ceil(m["size"] / GB))
    if m["app"] == "lmstudio" and re.search(r'"enableLocalService"\s*:\s*false', read_text(
            os.path.join(os.path.dirname(os.path.dirname(lms)), "settings.json"))):
        note('One more step: in LM Studio\'s settings, turn on the "Local LLM Service" option,\n'
              "  so it can run without its window.")
    if SYSTEM == "Linux" and not (os.environ.get("XDG_CURRENT_DESKTOP") or os.environ.get("DISPLAY")
                                  or os.environ.get("WAYLAND_DISPLAY")):
        note("This works when you log in to a desktop. This computer doesn't seem to have one.")
    steps("Good to know", [("local-ai start", "Whichever model you start last is the one that starts at login"),
                           ("local-ai disable background", "Turn this off")])
    if (m["app"], m["id"]) not in active and interactive() and yes("Start it now too?"):
        m = start_model(m, models, lms, pc)
        sync_apps(m, models, lms, pc)


def do_disable_background(pc, models, lms, words):
    was_on = background_on()
    background(False)
    done("Background start is off" if was_on else "Background start was already off")
    print("  A model that is running now keeps running.")


def autostart(pc, ports):
    """Runs by itself at login."""
    print(time.strftime("%Y-%m-%d %H:%M:%S"))
    for attempt in range(5):
        try:
            models, lms = find_models(pc, ports, quiet=True)
            last = read_state().get("last")
            if last and last[0] == "ollama" and not any(m["app"] == "ollama" for m in models):
                start_ollama_server()
                models, lms = find_models(pc, ports, quiet=True)
            m = next((m for m in models if [m["app"], m["id"]] == last), None)
            if not m:
                raise Problem("the model you used last wasn't found: %s" % (last,))
            m = start_model(m, models, lms, pc)
            sync_apps(m, models, lms, pc)
            print("Ready: " + m["id"])
            return
        except Problem as problem:
            print("Attempt %d: %s" % (attempt + 1, problem), flush=True)
            if attempt < 4:
                time.sleep(20)
    sys.exit(1)


# ---------- 7. making pictures ----------

IMAGE_NAME = "Qwen Image 2.1 Turbo"
IMAGE_DIR = os.path.join(INSTALL_DIR, "images")
FACE = "https://huggingface.co/"
# The parts of the picture model: file, address, size and fingerprint (to spot damaged downloads).
DRAWER = ("qwen-image-2.1-turbo-Q4_K_M.gguf", FACE + "unsloth/Qwen-Image-2.1-Turbo-GGUF/resolve/main/",
          4199565120, "8940e8b522af886e0c0f5afddf720e82dd223cb9a43580b5f61c4d740452ac20")
DECODER = ("qwen_image_2.1_vae_bf16.safetensors", FACE + "Comfy-Org/Qwen-Image-2.1/resolve/main/vae/",
           675509688, "bb21f7473051e1ac368515dd3f2e15cd44d7a11748ee8823e1ddca3e4876b7c9")
READER = ("Qwen3VL-8B-Instruct-Q4_K_M.gguf", FACE + "Qwen/Qwen3-VL-8B-Instruct-GGUF/resolve/main/",
          5027784800, "67d1659bfe71b89d50b45a4ad1a9e5b997e5bb16ce5da66a6a6167abd569e9e2")
PART_NAMES = {DRAWER[0]: "the picture maker", DECODER[0]: "the image decoder", READER[0]: "the text reader"}
# The program that runs it: stable-diffusion.cpp.
ENGINE_TAG = "master-1300-43c763e"
ENGINE_URL = "https://github.com/leejet/stable-diffusion.cpp/releases/download/%s/" % ENGINE_TAG
ENGINES = {
    "linux": ("sd-master-43c763e-bin-Linux-Ubuntu-24.04-x86_64.zip", ENGINE_URL, 35524816,
              "563bd9f8a4ee190fb132ae9b3db35e2690203b95af89be33671d952cdd7ac60e"),
    "linux-card": ("sd-master-43c763e-bin-Linux-Ubuntu-24.04-x86_64-vulkan.zip", ENGINE_URL, 48886215,
                   "ef01d5a1198d1a4cf838edfb9bf5eadf7d172887b363b750658b407f10f6b5c0"),
    "macos": ("sd-master-43c763e-bin-Darwin-macOS-26.7.3-arm64.zip", ENGINE_URL, 48836939,
              "17b1414e04cbf4de047200d71b1163440ac5cb8cb71a8537896975a23f0c680d"),
    "windows": ("sd-master-43c763e-bin-win-cpu-x64.zip", ENGINE_URL, 20744525,
                "ba1d9ba75db7fba989a3e30075b5e6e4dcfecf1f0317585ba68dac2cb82d050a"),
    "windows-card": ("sd-master-43c763e-bin-win-vulkan-x64.zip", ENGINE_URL, 32961382,
                     "cf6b9b5a947d8f718fa1a1473ebadcc82658d300082cb5eceb071ca72f06d3a5"),
}
STEPS = 8
DECODE_STEPS = 1.2     # how long the last part takes, compared with one step
SIGMAS = "1.0,0.978453,0.95418,0.926626,0.89508,0.845148,0.704534,0.414568,0.0"      # from the model's maker
PICTURE_WORDS = re.compile(r"qwen-?image", re.I)       # a model file that belongs to a picture model

# The choices on the picture screen: name -> (question, [(choice, words for the model, words that suggest it)]).
CHOICES = {
    "type": ("What kind of picture?", [
        ("Photo", "A realistic photograph of", r"photo\w*|realistic|camera|portrait"),
        ("Illustration", "A clean digital illustration of", r"illustration|storybook|fairy ?tale"),
        ("Painting", "A detailed painting of", r"paint\w*|canvas|oil|watercolou?r|impressionist"),
        ("Cartoon", "A colourful cartoon of", r"cartoon|comic|funny|mascot|character"),
        ("Anime", "An anime style drawing of", r"anime|manga"),
        ("3D render", "A polished 3D render of", r"3d|render\w*|clay|toy"),
        ("Logo or icon", "A simple flat vector logo of", r"logo|icon|badge|emblem|symbol"),
        ("Poster", "A designed poster showing", r"poster|flyer|cover|banner|advert\w*|sign"),
        ("Pencil sketch", "A pencil sketch of", r"sketch|pencil|drawing|line art"),
        ("Pixel art", "Retro pixel art of", r"pixel|8-?bit|16-?bit|retro game|sprite")]),
    "look": ("Which look?", [
        ("Natural", "natural colours", r"natural|real"),
        ("Cinematic", "cinematic look, dramatic composition", r"cinematic|movie|film|epic|dramatic"),
        ("Minimal", "minimal and uncluttered, plenty of empty space", r"minimal\w*|simple|clean|logo|icon"),
        ("Bold colours", "bold, vivid colours", r"bold|vivid|colou?rful|bright|cartoon|poster"),
        ("Vintage", "vintage look, faded film colours", r"vintage|retro|antique|19\d0s"),
        ("Dreamy", "soft, dreamy atmosphere", r"dream\w*|magic\w*|fairy|fantasy"),
        ("Dark and moody", "dark, moody atmosphere", r"dark|moody|gothic|horror|storm\w*"),
        ("Black and white", "black and white", r"black and white|monochrome")]),
    "angle": ("Which angle?", [
        ("Eye level", "seen at eye level", r"eye level"),
        ("Close-up", "close-up with fine detail", r"close-?up|macro|detail\w*|face|portrait|flower|food"),
        ("Wide view", "wide view showing the surroundings", r"wide|landscape|mountains?|city|skyline|valley|panorama\w*|beach|lake"),
        ("From above", "seen from above", r"(?:from|seen) above|aerial|top view|drone|overhead|map"),
        ("From below", "seen from below, looking up", r"(?:from|seen) below|low angle|looking up|tower|skyscraper|giant"),
        ("Side view", "seen from the side", r"side|profile|car|bicycle|train"),
        ("Flat and straight on", "flat, straight-on view", r"logo|icon|poster|pixel|flat")]),
    "light": ("Which light?", [
        ("Soft daylight", "soft daylight", r"day\w*|garden|park"),
        ("Golden sunset", "warm golden sunset light", r"sunset|sunrise|golden|dusk|dawn"),
        ("Bright sun", "bright midday sun and clear shadows", r"sunny|noon|midday|summer|desert"),
        ("Night with neon", "night, glowing neon lights", r"neon|cyberpunk|night ?club|arcade"),
        ("Moonlight", "night, soft moonlight", r"night|moon\w*|stars|starry"),
        ("Studio light", "even studio lighting, plain background", r"studio|product|portrait|logo|icon"),
        ("Misty", "misty air, soft hazy light", r"mist\w*|fog\w*|haz[ey]\w*|rain\w*"),
        ("Candlelight", "warm candlelight", r"candle\w*|fireplace|cosy|cozy")]),
}
SHAPES = {"square": "Square (1:1)", "wide": "Wide (3:2)", "tall": "Tall (2:3)"}
SIZES = {"small": (512, 640, 416), "medium": (768, 960, 640), "large": (1024, 1280, 832)}      # square, long, short side
PICTURE_OPTIONS = {
    "--type": "photo, illustration, painting, cartoon, logo and more", "--look": "cinematic, minimal, vintage and more",
    "--angle": "close-up, wide, above and more", "--light": "sunset, studio, neon and more",
    "--shape": "square, wide or tall", "--size": "small, medium or large (bigger is much slower)",
    "--seed": "a number; the same number and words give the same picture", "--output": "where to save it, such as cat.png",
}


def picture_size(size, shape):
    square, long, short = SIZES[size]
    return {"square": (square, square), "wide": (long, short), "tall": (short, long)}[shape]


def pick_choice(name, text):
    """Find a choice from what was typed, such as "close" for Close-up."""
    options, text = CHOICES[name][1], text.strip().lower()
    if text.isdigit() and 1 <= int(text) <= len(options):
        return options[int(text) - 1]
    found = [o for o in options if o[0].lower().startswith(text)] or [o for o in options if text in o[0].lower()] or [
        o for o in options if re.search(r"\b(?:%s)\b" % o[2], text)]
    if not text or not found:
        raise Problem("'%s' isn't one of the choices for %s." % (text, name),
                      "Choose from: " + ", ".join(o[0].lower() for o in options))
    return found[0]


def suggest_choices(description):
    """Good starting choices, based on the words in the description."""
    chosen = {}
    for name, (_, options) in CHOICES.items():
        match = next((o for o in options if re.search(r"\b(?:%s)\b" % o[2], description.lower())), None)
        chosen[name] = match or options[0]
    if chosen["type"][0] in ("Logo or icon", "Pixel art"):
        chosen["angle"], chosen["light"] = CHOICES["angle"][1][6], None      # light and depth don't suit these
    return chosen


REQUEST = re.compile(r"(?:please\s+)?(?:(?:draw|paint|sketch)(?:\s+me)?|(?:make|create|generate|design)(?:\s+me)?\s+(?:an?\s+|the\s+)?"
                     r"(?:[\w-]+\s+)?(?:image|picture|photo|drawing|painting|logo|poster|icon)(?:\s+(?:of|showing|with|for))?)\s+", re.I)


def full_prompt(description, chosen, words=""):
    """Put the choices together into clear directions for the model."""
    description = description.strip().rstrip(".")
    kind = chosen.get("type")
    text = "%s %s" % (kind[1], description) if kind else description
    text += "".join(", " + chosen[name][1] for name in ("look", "angle", "light") if chosen.get(name))
    return text + (', with the text "%s" clearly readable' % words.replace('"', "'") if words else "") + "."


# --- the parts it needs ---

def engine_program():
    name = "sd-cli.exe" if SYSTEM == "Windows" else "sd-cli"
    found = glob.glob(os.path.join(glob.escape(os.path.join(IMAGE_DIR, "engine-" + ENGINE_TAG)), "**", name), recursive=True)
    return found[0] if found else None


def part_path(part):
    return os.path.join(IMAGE_DIR, "models", part[0])


def have_part(part):
    try:
        return os.path.getsize(part_path(part)) == part[2]
    except OSError:
        return False


def find_reader(lms):
    """The file that reads descriptions. Uses one that's already in LM Studio if there is one."""
    saved = read_state().get("reader")
    if saved and os.path.isfile(saved):
        return saved
    if lms:
        folder = lms_folder(lms)
        try:
            files = [x.get("path") or "" for x in lms_json(lms, "ls", "--llm")]
        except Problem:
            files = []
        for name in files:
            path = os.path.join(folder, *re.split(r"[\\/]", name))
            if re.search(r"qwen-?image-?2\.1|qwen3-?vl-?8b", name, re.I) and os.path.isfile(path):
                try:
                    facts = read_gguf(path)
                except (Problem, OSError):
                    continue
                if facts.get("general.architecture") == "qwen3vl" and facts.get("qwen3vl.embedding_length") == 4096:
                    change_state(reader=path)
                    return path
    return part_path(READER) if have_part(READER) else None


def missing_parts(lms):
    """What still has to be downloaded."""
    parts = [p for p in (DRAWER, DECODER) if not have_part(p)]
    if not find_reader(lms):
        parts.append(READER)
    return parts


def download(part, path):
    """Download a file, carrying on where an earlier try stopped."""
    name, address, size, fingerprint = part
    os.makedirs(os.path.dirname(path), exist_ok=True)
    partial = path + ".part"
    have = os.path.getsize(partial) if os.path.exists(partial) else 0
    if have > size:
        os.remove(partial)
        have = 0
    with Loader("Downloading %s (%s)" % (PART_NAMES.get(name, "the picture program"), "%.1f GB" % (size / GB) if size > GB / 10
                                         else "%.0f MB" % (size / 1e6))) as loader:
        begin, first = time.time(), have
        try:
            if have < size:
                request = urllib.request.Request(address + name, headers={"Range": "bytes=%d-" % have} if have else {})
                with urllib.request.urlopen(request, timeout=60) as reply:
                    if have and reply.status != 206:
                        have = first = 0
                    with open(partial, "ab" if have else "wb") as f:
                        while True:
                            block = reply.read(1 << 20)
                            if not block:
                                break
                            f.write(block)
                            have += len(block)
                            loader.part = have / size
                            loader.left = (size - have) * (time.time() - begin) / max(have - first, 1)
        except (OSError, http.client.HTTPException) as error:
            raise Problem("the download stopped: %s" % error, "Check your internet connection, then run this again. "
                          "It carries on where it stopped.")
    digest = hashlib.sha256()
    with Loader("Checking the download", quiet=True) as loader:
        with open(partial, "rb") as f:
            for block in iter(lambda: f.read(1 << 22), b""):
                digest.update(block)
                loader.part = f.tell() / size
    if digest.hexdigest() != fingerprint:
        os.remove(partial)
        raise Problem("%s was damaged while downloading, so I deleted it." % name, "Run this again to download it again.")
    os.replace(partial, path)


def install_engine(pc):
    """Download the program that makes pictures, and check that it runs here."""
    machine = platform.machine().lower()
    kinds = {"Linux": ["linux"], "Windows": ["windows"], "macOS": ["macos"]}.get(SYSTEM, [])
    if (SYSTEM == "macOS") != (machine in ("arm64", "aarch64")) or not kinds:
        raise Problem("the picture program isn't available for this kind of computer (%s, %s)." % (SYSTEM, machine))
    if pc["card_limit"]:
        kinds.insert(0, kinds[0] + "-card")
    details = ""
    for kind in kinds:
        part, folder = ENGINES[kind], os.path.join(IMAGE_DIR, "engine-" + ENGINE_TAG)
        archive = os.path.join(IMAGE_DIR, part[0])
        download(part, archive)
        shutil.rmtree(folder, ignore_errors=True)
        with zipfile.ZipFile(archive) as z:
            z.extractall(folder)
        os.remove(archive)
        program = engine_program()
        if program:
            if SYSTEM != "Windows":
                os.chmod(program, 0o755)
            works, _, details = run([program, "--help"], 60)
            if works:
                return
        shutil.rmtree(folder, ignore_errors=True)
    raise Problem("the picture program doesn't run on this computer.\n  Details: " + details[-300:],
                  "It needs a fairly recent system, such as Ubuntu 24.04, macOS 26 or Windows 11.")


def set_up_pictures(pc, lms):
    """Get everything needed to make pictures. Returns False if the user says no."""
    parts, engine = missing_parts(lms), engine_program()
    if not parts and engine:
        return True
    size = sum(p[2] for p in parts) + (0 if engine else 50000000)
    heading("Making pictures needs %s" % ("a few more files" if len(parts) < 3 else "some files"))
    for p in parts:
        print("  %-22s %.1f GB" % (PART_NAMES[p[0]].capitalize(), p[2] / GB))
    if not engine:
        print("  %-22s small" % "The picture program")
    if not interactive() and "--yes" not in OPTS:
        raise Problem("pictures aren't set up yet.", ("local-ai setup images", "Download what's needed (%.1f GB)" % (size / GB)))
    if interactive() and not yes("Download now (%.1f GB)? This happens only once." % (size / GB)):
        return False
    need_disk(INSTALL_DIR, size)
    if not engine:
        install_engine(pc)
    for p in parts:
        download(p, part_path(p))
    return True


# --- showing a picture in the Terminal ---

def read_png(path):
    """Read a normal PNG picture. Returns (width, height, bytes per dot, rows)."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    at, packed, width, height, kind = 8, [], 0, 0, 0
    while at + 8 <= len(data):
        size, name = struct.unpack(">I4s", data[at:at + 8])
        body = data[at + 8:at + 8 + size]
        if name == b"IHDR":
            width, height, depth, kind, _, _, laced = struct.unpack(">IIBBBBB", body)
            if depth != 8 or kind not in (2, 6) or laced or width * height > 20000000:
                raise ValueError("unusual PNG")
        elif name == b"IDAT":
            packed.append(body)
        at += size + 12
    dot, raw = 4 if kind == 6 else 3, zlib.decompress(b"".join(packed))
    stride, rows, above = width * dot, [], bytearray(width * dot)
    for y in range(height):
        start = y * (stride + 1)
        method, row = raw[start], bytearray(raw[start + 1:start + 1 + stride])
        if method == 1:
            for i in range(dot, stride):
                row[i] = (row[i] + row[i - dot]) & 255
        elif method == 2:
            row = bytearray((a + b) & 255 for a, b in zip(row, above))
        elif method == 3:
            for i in range(stride):
                row[i] = (row[i] + (((row[i - dot] if i >= dot else 0) + above[i]) >> 1)) & 255
        elif method == 4:
            for i in range(stride):
                a, b, c = (row[i - dot], above[i], above[i - dot]) if i >= dot else (0, above[i], 0)
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                row[i] = (row[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append(row)
        above = row
    return width, height, dot, rows


def picture_rows(path, columns, lines):
    """The picture as rows of coloured blocks that fit this space, or None if this Terminal can't show it."""
    if not colours_work() or not can_show("\u2580"):
        return None
    try:
        width, height, dot, rows = read_png(path)
    except (OSError, ValueError, IndexError, struct.error, zlib.error):
        return None
    across = max(min(columns, int(lines * 2 * width / height)), 1)
    down = max(int(across * height / width / 2), 1) * 2         # two dots in every character
    full = os.environ.get("COLORTERM") in ("truecolor", "24bit") or os.name == "nt"

    def colour(x, y):
        """The average colour of one block."""
        x1, x2 = x * width // across, max((x + 1) * width // across, x * width // across + 1)
        y1, y2 = y * height // down, max((y + 1) * height // down, y * height // down + 1)
        dots = [(row[i * dot], row[i * dot + 1], row[i * dot + 2]) for row in rows[y1:y2:max((y2 - y1) // 4, 1)]
                for i in range(x1, x2, max((x2 - x1) // 4, 1))]
        r, g, b = (sum(c) // len(dots) for c in zip(*dots))
        return "2;%d;%d;%d" % (r, g, b) if full else "5;%d" % (16 + 36 * (r * 5 // 255) + 6 * (g * 5 // 255) + b * 5 // 255)
    return ["".join("\033[38;%s;48;%sm\u2580" % (colour(x, y), colour(x, y + 1)) for x in range(across)) + "\033[0m"
            for y in range(0, down, 2)]


def show_picture(path):
    """Draw the picture in the Terminal with coloured blocks. Returns False if this Terminal can't."""
    window = shutil.get_terminal_size((80, 24))
    rows = picture_rows(path, min(window.columns - 4, 100), max(window.lines, 24) - 4)
    if not rows:
        return False
    print("\n" + "\n".join("  " + row for row in rows))
    return True


def open_file(path):
    """Open a file in the computer's normal viewer."""
    try:
        if SYSTEM == "Windows":
            os.startfile(path)
        else:
            subprocess.Popen(["open" if SYSTEM == "macOS" else "xdg-open", path], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError:
        return False


# --- making one ---

def picture_path(description, wanted=None):
    """Where to save a picture, without ever replacing a file."""
    if wanted:
        path = clean_path(wanted)
        path += "" if path.lower().endswith(".png") else ".png"
        if os.path.exists(path):
            raise Problem("there's already a file at: " + path, "Choose another name with --output")
    else:
        folder = os.getcwd()
        if interactive():
            pictures = os.path.join(HOME, "Pictures")
            folder = os.path.join(pictures if os.path.isdir(pictures) else HOME, "local-ai")
        name = re.sub(r"[^a-z0-9]+", "-", description.lower()).strip("-")[:40].strip("-") or "picture"
        path = base = os.path.join(folder, "%s-%s" % (name, time.strftime("%Y%m%d-%H%M%S")))
        number = 1
        while os.path.exists(path + ".png"):
            number += 1
            path = "%s-%d" % (base, number)
        path += ".png"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return path


def picture_time(width, height):
    """Expected seconds for this size, from earlier pictures made the same way, or None."""
    kind = "online" if "--online" in OPTS else "picture"
    exact = usual_time("%s:%dx%d" % (kind, width, height))
    if exact:
        return exact
    if kind == "online":
        return next((ONLINE_TIME[size] for size in SIZES for shape in SHAPES if picture_size(size, shape) == (width, height)), None)
    best = None
    for key, seconds in (read_state().get("times") or {}).items():
        m = re.match(r"picture:(\d+)x(\d+)$", key)
        if m:       # bigger pictures take a little longer than their size suggests
            ratio = width * height / (int(m.group(1)) * int(m.group(2)))
            if best is None or abs(math.log(ratio)) < best[0]:
                best = (abs(math.log(ratio)), seconds * ratio ** 1.1)
    return best[1] if best else None


def image_command_path():
    return os.path.join(CONFIG_DIR, "commands", "image.md")


def picture_running():
    """The picture being made in the background, or None."""
    job = read_state().get("picture")
    if not job or os.path.exists(job["path"]):
        return None
    if time.time() - job["began"] > 6 * 3600 or "What to do" in read_text(os.path.join(DATA_DIR, "picture.log")):
        return None
    if os.name != "nt":
        try:
            os.kill(job["pid"], 0)
        except OSError:
            return None
    return job


def picture_memory(width, height):
    """Free memory needed. Measured: 4.6 GB for 512x512 and 9.5 GB for 1024x1024, plus some to spare."""
    return (max(4.6, 9.5 * width * height / 1024 ** 2) + 1.4) * GB


def room_for_picture(lms, pc, width, height):
    """Make sure there's enough memory, offering to stop chat models."""
    free, need = free_memory(), picture_memory(width, height)
    if not free or free > need or "--include-big" in OPTS:
        return
    active = running(lms)
    short = "a picture of this size needs about %.0f GB of memory, but only %.0f GB is free." % (need / GB, free / GB)
    if active and interactive() and not any(x["busy"] for x in active):
        note(short[0].upper() + short[1:])
        if yes("Stop %s while it works?" % ", ".join(x["id"] for x in active)):
            stop_items(active, lms)
            free = free_memory()
            if free > need:
                return
    raise Problem(short, *([TIP_STOP] if active else []), TIP_CLOSE, *(
        [("--size small", "Add this to make a smaller picture")] if width * height > 300000 else []))


def keep_awake(pid):
    """Stop the computer from going to sleep by itself while this program runs. Closing the lid still works."""
    if SYSTEM == "Windows":
        try:
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)      # ends when local-ai does
        except (AttributeError, OSError):
            pass
        return
    wait = ["sh", "-c", 'while kill -0 "$0" 2>/dev/null; do sleep 5; done', str(pid)]
    for command in (["caffeinate", "-i", "-w", str(pid)],
                    ["gnome-session-inhibit", "--inhibit", "suspend", "--reason", "Making a picture"] + wait,
                    ["systemd-inhibit", "--what=idle", "--why=Making a picture"] + wait):
        if shutil.which(command[0]):
            try:
                subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
            except OSError:
                continue
            return


def make_picture(prompt, width, height, seed, path, lms, pc):
    """Make one picture, showing each stage. Returns the seconds it took."""
    program, key = engine_program(), "picture:%dx%d" % (width, height)
    partial = path[:-4] + ".unfinished.png"
    command = [program, "--diffusion-model", part_path(DRAWER), "--vae", part_path(DECODER), "--llm", find_reader(lms),
               "-p", prompt, "--steps", str(STEPS), "--cfg-scale", "1.0", "--sampling-method", "euler", "--sigmas", SIGMAS,
               "-W", str(width), "-H", str(height), "-s", str(seed), "--diffusion-fa", "--mmap", "-o", partial]
    extra = {"creationflags": 0x08000000} if os.name == "nt" else {}
    whole, begin, tail, drawing, step = picture_time(width, height), time.monotonic(), [], None, 0
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **extra)
    keep_awake(process.pid)
    try:
        with Loader("Reading your description" if terminal_works() else "Making the picture", guess=whole, quiet=terminal_works()) as loader:
            waiting = b""
            while True:
                block = os.read(process.stdout.fileno(), 4096)
                if not block:
                    break
                *lines, waiting = re.split(rb"[\r\n]", waiting + block)
                for row in lines + [waiting]:       # steps are written without an ending
                    row = row.decode("utf-8", "replace")
                    if row.strip() and not re.match(r"\s*\|", row):      # leave out progress bars
                        tail = tail[-8:] + [plain(re.sub(r"\x1b\[[\d;]*\w| --- \S+$", "", row)).strip()[:200]]
                    now, m = time.monotonic(), re.search(r"\| *(\d+)/%d - +[\d.]+ *(?:s/it|it/s)" % STEPS, row)
                    if "sampling started" in row:
                        drawing, loader.text = now, "Drawing, step 1 of %d" % STEPS
                    elif m and drawing and int(m.group(1)) > step:
                        step = int(m.group(1))
                        each = (now - drawing) / step
                        # The last part, turning it into a picture, takes about as long as one step.
                        loader.guess = (now - begin) + each * (STEPS - step + DECODE_STEPS)
                        loader.text = ("Drawing, step %d of %d" % (step + 1, STEPS) if step < STEPS else "Finishing the picture")
                        if not terminal_works():
                            print("  Step %d of %d done, about %s left" % (step, STEPS, in_words(
                                each * (STEPS - step + DECODE_STEPS))), flush=True)
            process.wait()
            if process.returncode or not os.path.isfile(partial):
                raise Problem("the picture couldn't be made.\n  Details: " + " | ".join(tail[-3:]), TIP_CLOSE,
                              ("local-ai image --size small", "Try a smaller picture"))
    finally:
        if process.poll() is None:      # stopped with Ctrl+C
            process.kill()
            process.wait()
        process.stdout.close()
        if process.returncode and os.path.exists(partial):
            os.remove(partial)
    os.rename(partial, path)
    spent = time.monotonic() - begin
    remember_time(key, spent)
    return spent


def picture_in_background(words, path, width, height):
    """Start making a picture and return straight away. For OpenCode, which stops slow commands."""
    if picture_running():
        raise Problem("a picture is already being made.", TIP_STATUS)
    command = [python_path(windowless=True), "-I", os.path.realpath(__file__), "image", words, "--yes", "--output", path]
    for name in ("--type", "--look", "--angle", "--light", "--shape", "--size", "--seed"):
        if name in OPTS:
            command += [name, str(OPTS[name])]
    guess = picture_time(width, height)
    if "--online" in OPTS:
        command.append("--online")
        guess += 20 if card_recent() else 240      # a new card has to download the model first
    pid = spawn(command, "picture.log")
    change_state(picture={"pid": pid, "path": path, "began": time.time(), "guess": guess})
    done("Your picture is being made in the background")
    print("  It will be saved here: " + path)
    print("  It should take about %s and be ready around %s." % (in_words(guess), time.strftime(
        "%H:%M", time.localtime(time.time() + guess))) if guess else "  The first picture can take 10 minutes or more.")
    steps("Next steps", [("local-ai status", "See how far it is")])


def picture_menu(description, before=None):
    """The picture screen. Returns (description, choices, text in the picture, shape, size) or None.
    before: the choices from last time, to change something."""
    chosen, words = suggest_choices(description), ""
    for name in CHOICES:
        if "--" + name in OPTS:
            chosen[name] = pick_choice(name, OPTS["--" + name])
    shape = OPTS.get("--shape") or ("wide" if chosen["angle"] and chosen["angle"][0] == "Wide view" else
                                    "tall" if chosen["type"] and chosen["type"][0] == "Poster" else "square")
    size, names = OPTS.get("--size") or "small", list(CHOICES)
    if before:
        chosen, words, shape, size = before
    while True:
        width, height = picture_size(size, shape)
        guess = picture_time(width, height)
        heading("Your picture")
        print('  "%s"\n' % description)
        rows = [(n.capitalize(), chosen[n][0] if chosen[n] else "Let the model decide") for n in names]
        rows += [("Shape", SHAPES[shape]), ("Size", "%s, %d x %d dots%s" % (
            size.capitalize(), width, height, ", about " + in_words(guess) if guess else "")),
            ("Text in it", '"%s"' % words if words else "None")]
        for i, (name, value) in enumerate(rows, 1):
            print("  %s  %-11s %s" % (paint(str(i), "blue"), name, value))
        print("\n  %s make it   %s change a line   %s new description   %s cancel" % tuple(
            paint(k, "blue") for k in ("Enter", "1-%d" % len(rows), "d", "q")))
        answer = input("> ").strip().lower()
        if not answer:
            return description, chosen, words, shape, size
        if answer == "q":
            return None
        if answer == "d":
            description = input("Describe the picture: ").strip() or description
            for name, value in suggest_choices(description).items():
                chosen[name] = value
        elif answer.isdigit() and 1 <= int(answer) <= len(rows):
            number = int(answer)
            if number <= len(names):
                name = names[number - 1]
                question, options = CHOICES[name]
                heading(question)
                for i, option in enumerate(options, 1):
                    print("  %2d. %-20s %s" % (i, option[0], paint(option[1], "grey")))
                print("   0. Let the model decide")
                reply = input("> ").strip()
                if reply:
                    try:
                        chosen[name] = None if reply == "0" else pick_choice(name, reply)
                    except Problem as problem:
                        note(str(problem))
            elif number == len(names) + 3:
                words = input("Words to show in the picture (Enter for none): ").strip()
            else:
                options = SHAPES if number == len(names) + 1 else SIZES
                heading("Which shape?" if options is SHAPES else "Which size?")
                for i, key in enumerate(options, 1):
                    if options is SHAPES:
                        print("  %d. %s" % (i, SHAPES[key]))
                    else:
                        w, h = picture_size(key, shape)
                        guess = picture_time(w, h)
                        print("  %d. %-7s %d x %d dots%s" % (i, key.capitalize(), w, h, ", about " + in_words(guess) if guess else ""))
                reply = input("> ").strip()
                if reply.isdigit() and 1 <= int(reply) <= len(options):
                    key = list(options)[int(reply) - 1]
                    shape, size = (key, size) if options is SHAPES else (shape, key)
        else:
            note("Press Enter, or type one of the numbers or letters shown.")


def do_image(pc, models, lms, words):
    """Make a picture from a description."""
    for name, choices in (("--shape", SHAPES), ("--size", SIZES)):
        if name in OPTS and OPTS[name].lower() not in choices:
            raise Problem("%s must be one of: %s" % (name, ", ".join(choices)))
        if name in OPTS:
            OPTS[name] = OPTS[name].lower()
    if "--seed" in OPTS and not str(OPTS["--seed"]).isdigit():
        raise Problem("--seed needs a whole number, such as --seed 42")
    if not interactive() and not words:
        raise Problem("say what the picture should show.", ('local-ai image "a red bicycle beside a lake"', "Use your own words"))
    far = "--online" in OPTS
    if not (set_up_online() if far else set_up_pictures(pc, lms)):
        return cancelled()
    if interactive():
        box("LOCAL AI PICTURE MAKER", [IMAGE_NAME + (", online with Google Colab (not private)" if far else ", running on this computer")])
        if not words:
            print("\nDescribe your picture. Say who or what, where, and what is happening.")
            print(paint("For example: an old lighthouse on a cliff, waves crashing below, seagulls in the sky", "grey"))
            words = input("> ").strip()
            if not words:
                return cancelled()
    description, again, before = words, None, None
    while True:
        if interactive() and not again:
            answer = picture_menu(description, before)
            if not answer:
                return cancelled()
            description, chosen, text, shape, size = answer
        elif not again:
            chosen = {n: pick_choice(n, OPTS["--" + n]) for n in CHOICES if "--" + n in OPTS}
            text, shape, size = "", OPTS.get("--shape", "square"), OPTS.get("--size", "small")
        prompt, (width, height) = full_prompt(description, chosen, text), picture_size(size, shape)
        if not far:
            room_for_picture(lms, pc, width, height)
        path = picture_path(description, None if again else OPTS.get("--output"))
        if "--background" in OPTS:
            return picture_in_background(description, path, width, height)
        seed = int(OPTS["--seed"]) if "--seed" in OPTS and not again else random.randrange(1, 10 ** 6)
        heading("Making your picture")
        print("  Started at %s. Press Ctrl+C to stop." % time.strftime("%H:%M"))
        if far and not card_recent():
            print("  The first picture takes about 3 minutes longer, while Google's computer gets ready.")
        if not far:
            print("  Keep the lid open: if the computer sleeps, the drawing pauses until it wakes.")
        if not far and not picture_time(width, height):
            print("  Without a graphics card, a small picture can take 10 minutes or more. The time left appears after step 1.")
        spent = (make_picture_online if far else make_picture)(prompt, width, height, seed, path, lms, pc)
        if interactive():
            show_picture(path)
        done("Your picture is ready")
        for name, value in (("Saved as", path), ("Time taken", in_words(spent)), ("Size", "%d x %d dots" % (width, height)),
                            ("Directions", prompt), ("Seed", str(seed))):
            print("  %-12s %s" % (name, value))
        if far:
            print("  The Google card stays on for %d minutes, so the next picture is quicker." % ONLINE_IDLE)
            print("  To switch it off now: local-ai online stop")
        if not interactive():
            return
        while True:
            print("\n  %s open it   %s make another like it   %s change something   %s new picture   %s finish" % tuple(
                paint(k, "blue") for k in ("o", "a", "c", "n", "Enter")))
            again = input("> ").strip().lower()
            if again != "o":
                break
            if not open_file(path):
                note("I couldn't open it. You can find it here: " + path)
        if again == "n":
            description = input("Describe the picture: ").strip()
            if not description:
                return
        if again not in ("a", "c", "n"):
            return
        before = (dict(chosen), text, shape, size) if again == "c" else None
        again = again if again == "a" else None
        OPTS.pop("--output", None)


def do_setup_images(pc, models, lms, words):
    """Download the picture model, and add an /image command to OpenCode."""
    OPTS.setdefault("--yes", True) if not interactive() else None
    if not set_up_pictures(pc, lms):
        return cancelled()
    done("The picture maker is ready")
    if os.path.isdir(CONFIG_DIR):
        path = image_command_path()
        old = read_text(path)
        if old and MARKER not in old:
            note("You already have your own /image command in OpenCode, so I left it alone.")
        else:
            if old != OPENCODE_COMMAND:
                write_file(path, OPENCODE_COMMAND)
            print("  Added to OpenCode as: /image your description")
    steps("Next steps", [("local-ai image", "Make your first picture")])


OPENCODE_COMMAND = """---
description: Make a picture on this computer with local-ai
---
<!-- made by local-ai launcher -->
Use the shell tool once to run this command, with the description below as one safely quoted argument:

local-ai image --background "DESCRIPTION"

Description: $ARGUMENTS

Don't change the description. Don't read, open or wait for the picture. Then tell me only where it will be saved and
when it should be ready, using the command's own output.
"""


# ---------- 8. making pictures online, with Google Colab ----------

ONLINE_DIR = os.path.join(INSTALL_DIR, "colab")
ONLINE_TOOL = "google-colab-cli==0.8.1"
ONLINE_NAME = "local-ai"        # the name of our own card; other cards in the account are never touched
ONLINE_CARDS = ("L4", "T4")     # fastest first; both are cheap
ONLINE_IDLE = 10                # minutes without a picture before the card switches itself off
ONLINE_TIME = {"small": 17, "medium": 45, "large": 80}      # seconds, measured on a T4
ONLINE_TERMS = ("A picture from --online is made by a computer at Google, not by yours. That means:",
                ["Your description and picture go through Google",
                 "It uses the compute units in your Google Colab account, about 1 to 2 an hour while the card is on",
                 "Google's rules apply. For example, no deepfakes",
                 "Google's sign-in asks for more than this needs, including Google Cloud. local-ai only uses Colab"])
# Fixed versions of the same files, so what is downloaded can't change.
UNCENSORED_READER = ("Qwen-Image-2.1-Turbo-Uncensored-AD-Q4_K.gguf", FACE + "AtomicChat/Qwen-Image-2.1-Turbo-Uncensored-GGUF/resolve/"
                     "881a778e306c44920e42536def3e52c3a3ecc7cd/", 5287517120,
                     "8123f36d2b3e562deef164dffdae33bdb1d152797ad10bb630827eaa7bce795d")
ONLINE_VERSIONS = {DRAWER: "bd53e520a64472adaff780da0b2f2d7eb1605e30", DECODER: "aacf31a6d48e707f352ecba714cee0680da3479b",
                   READER: "f982a07559d4a2f6c8744d840bf6fccab30eea96"}

# This part runs on the Colab computer. It reports each step as a line that starts with "LA:".
ONLINE_WORKER = r'''
def local_ai_worker(ask):
    import base64, hashlib, json, os, subprocess, sys, time, urllib.request, zipfile
    home = "/content/local-ai"
    os.makedirs(home, exist_ok=True)
    server = "http://127.0.0.1:8368/sdcpp/v1/"

    def tell(**what):
        print("LA:" + json.dumps(what), flush=True)

    def call(path, body=None, timeout=20):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(server + path, data, {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            return json.load(reply)

    def used():
        with open(home + "/used", "w") as f:
            f.write(str(time.time()))

    def answering():
        try:
            call("capabilities", timeout=5)
            return True
        except Exception:
            return False

    # Switch this computer off when nobody has used it for a while, so it doesn't waste compute units.
    used()
    if not os.path.exists(home + "/watch.py"):
        with open(home + "/watch.py", "w") as f:
            f.write("""import os, time, urllib.request
while True:
    time.sleep(20)
    if time.time() - os.path.getmtime("%s/used") > %d:
        try:
            urllib.request.urlopen(urllib.request.Request("http://" + os.environ["TBE_RUNTIME_ADDR"] + "/unassign", b""), timeout=30)
        except Exception:
            pass        # try again in 20 seconds
""" % (home, ask["idle"]))
        subprocess.Popen([sys.executable, home + "/watch.py"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        if not answering():
            parts, loads, total = ask["parts"], [], sum(p["size"] for p in ask["parts"])
            for p in parts:
                p["path"] = home + "/" + p["name"]
                if not (os.path.exists(p["path"]) and os.path.getsize(p["path"]) == p["size"]):
                    loads.append(subprocess.Popen(["curl", "-fsSL", "--retry", "3", "-C", "-", "-o", p["path"], p["url"]]))
            tools = subprocess.Popen("apt-get install -y -qq libvulkan1 libxext6 libegl1 > %s/apt.log 2>&1" % home, shell=True)
            while any(x.poll() is None for x in loads):
                have = sum(os.path.getsize(p["path"]) for p in parts if os.path.exists(p["path"]))
                tell(stage="download", part=have / total)
                used()
                time.sleep(1)
            tools.wait()
            for p in parts:
                if not os.path.exists(p["path"]) or os.path.getsize(p["path"]) != p["size"]:
                    raise RuntimeError("couldn't download " + p["name"])
            engine = parts[0]["path"]
            with open(engine, "rb") as f:
                if hashlib.sha256(f.read()).hexdigest() != parts[0]["sha256"]:
                    raise RuntimeError("the picture program was damaged while downloading")
            with zipfile.ZipFile(engine) as z:
                z.extractall(home + "/engine")
            os.chmod(home + "/engine/sd-server", 0o755)
            os.chmod(home + "/engine/sd-cli", 0o755)
            os.makedirs("/etc/vulkan/icd.d", exist_ok=True)
            with open("/etc/vulkan/icd.d/nvidia_icd.json", "w") as f:       # Colab's driver works without a screen this way
                json.dump({"file_format_version": "1.0.0", "ICD": {"library_path": "libEGL_nvidia.so.0", "api_version": "1.3.0"}}, f)
            devices = subprocess.run([home + "/engine/sd-cli", "--list-devices"], capture_output=True, text=True).stdout
            if "Vulkan0" not in devices:
                raise RuntimeError("the picture program can't use this graphics card")
            tell(stage="load")
            with open(home + "/server.log", "wb") as log:
                process = subprocess.Popen(
                    [home + "/engine/sd-server", "--diffusion-model", parts[1]["path"], "--vae", parts[2]["path"], "--llm", parts[3]["path"],
                     "--diffusion-fa", "--eager-load", "--listen-ip", "127.0.0.1", "--listen-port", "8368"],
                    stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
            end = time.time() + 300
            while not answering():
                if process.poll() is not None or time.time() > end:
                    raise RuntimeError("the picture program didn't start")
                time.sleep(1)
        try:        # a picture that was stopped halfway
            with open(home + "/job") as f:
                call("jobs/%s/cancel" % f.read(), {})
        except Exception:
            pass
        seeds = ask.get("seeds")        # several pictures, or none to only get ready
        for number, seed in enumerate([ask["seed"]] if seeds is None else seeds, 1):
            name = "out.png" if seeds is None else "out-%d.png" % number
            tell(stage="draw", step=0, number=number)
            job = call("img_gen", {"prompt": ask["prompt"], "width": ask["width"], "height": ask["height"], "seed": seed,
                                   "output_format": "png", "sample_params": {
                                       "sample_method": "euler", "sample_steps": len(ask["sigmas"]) - 1,
                                       "custom_sigmas": ask["sigmas"], "guidance": {"txt_cfg": 1.0}}})["id"]
            with open(home + "/job", "w") as f:
                f.write(job)
            last = None
            while True:
                state = call("jobs/" + job)
                now = state.get("progress") or {}
                seen = (now.get("stage"), now.get("completed"))
                if seen != last:
                    last = seen
                    tell(stage="finish" if seen[0] in ("vae_decode", "encoding") else "draw", step=(seen[1] or 0) if seen[0] == "sampling" else 0)
                if state["status"] in ("failed", "cancelled"):
                    raise RuntimeError(str((state.get("error") or {}).get("message") or state["status"]))
                if state["status"] == "completed":
                    break
                used()
                time.sleep(0.4)
            with open(home + "/" + name, "wb") as f:
                f.write(base64.b64decode(state["result"]["images"][0]["b64_json"]))
            if seeds is not None:
                tell(stage="saved", number=number, file=home + "/" + name)
        used()
        tell(stage="done")
    except Exception as error:
        tell(stage="error", text="%s" % error)
'''


# The worker runs by itself on the Colab computer, and this follows what it reports. If the connection drops, the
# drawing goes on, and following again carries on from the last report.
ONLINE_FOLLOW = r'''
def local_ai_follow(worker, name, seen):
    import json, os, subprocess, sys, time
    home = "/content/local-ai"
    os.makedirs(home, exist_ok=True)
    events = home + "/events-%s.log" % name

    def running():
        try:
            with open(home + "/worker.pid") as f:
                pid = int(f.read())
            with open("/proc/%d/cmdline" % pid) as f:
                return pid if "worker.py" in f.read() else None
        except (OSError, ValueError):
            return None

    if not os.path.exists(events):
        if running():       # an earlier picture that nobody is waiting for
            os.kill(running(), 9)
        with open(home + "/worker.py", "w") as f:
            f.write(worker)
        with open(events, "w") as log:
            process = subprocess.Popen([sys.executable, "-u", home + "/worker.py"], stdin=subprocess.DEVNULL, stdout=log,
                                       stderr=subprocess.STDOUT, start_new_session=True)
        with open(home + "/worker.pid", "w") as f:
            f.write(str(process.pid))
    beat = 0
    while True:
        alive = running()
        with open(events) as f:
            rows = f.read().split("\n")[:-1]
        for number, row in enumerate(rows[seen:], seen + 1):
            if row.startswith("LA:"):
                row = "LA:" + json.dumps(dict(json.loads(row[3:]), n=number))
            print(row, flush=True)
        seen = max(seen, len(rows))
        if not alive:
            break
        if time.time() - beat > 4:      # shows that the connection still works
            beat = time.time()
            print('LA:{"stage": "beat"}', flush=True)
        time.sleep(0.3)
'''


def online_tool():
    return os.path.join(ONLINE_DIR, "bin", "colab")


def online(*words, **more):
    """Run Google's Colab tool. Returns (worked, output)."""
    os.environ["COLAB_CLI_ASSIGN_RETRIES"] = "0"        # local-ai tries again in its own way
    worked, _, text = run([online_tool()] + list(words), more.get("timeout", 90))
    return worked, text


def signed_in(text):
    return "accounts.google.com" not in text and "authorization code" not in text


def our_card(text):
    """The graphics card in our own session, or None."""
    m = re.search(r"^\[%s\].*?Hardware: (\S+)" % re.escape(ONLINE_NAME), text, re.M)
    return m.group(1) if m else None


def card_recent():
    """True if our card should still be on from the last picture."""
    return time.time() - (read_state().get("online_card") or 0) < ONLINE_IDLE * 60


def set_up_online():
    """Permission, Google's tool and sign-in. Returns False if the person says no."""
    if SYSTEM == "Windows":
        raise Problem("--online doesn't work on Windows, because Google's Colab tool doesn't support it.",
                      ("local-ai image", "Make pictures on this computer"))
    if not read_state().get("online_accepted"):
        heading("Making pictures online")
        print("  " + ONLINE_TERMS[0])
        for text in ONLINE_TERMS[1]:
            print("  - " + text)
        print()
        if not interactive():
            raise Problem("--online needs your permission first.", ("local-ai setup online", "Run this in a Terminal window"))
        if ask("Do you accept? Type yes to continue: ").lower() not in ("y", "yes"):
            return False
        change_state(online_accepted=time.strftime("%Y-%m-%d"))
    if not os.path.isfile(online_tool()):
        if not interactive():
            raise Problem("--online isn't set up yet.", ("local-ai setup online", "Run this in a Terminal window"))
        if sys.version_info < (3, 12):
            raise Problem("--online needs Python 3.12 or newer. You have %s." % platform.python_version())
        with Loader("Installing Google's Colab tool"):
            worked, _, details = run([python_path(), "-m", "venv", ONLINE_DIR], 300)
            if worked:
                worked, _, details = run([os.path.join(ONLINE_DIR, "bin", "python"), "-m", "pip", "install", "-q", ONLINE_TOOL], 900)
        if not worked or not os.path.isfile(online_tool()):
            shutil.rmtree(ONLINE_DIR, ignore_errors=True)
            raise Problem("Google's Colab tool couldn't be installed.\n  Details: " + details[-300:],
                          "Check your internet connection, then try again.")
    with Loader("Checking your Google sign-in", quiet=True):
        text = online("usage")[1]
    if not signed_in(text):
        if not interactive():
            raise Problem("you're not signed in to Google Colab.", ("local-ai setup online", "Sign in"))
        heading("Sign in to Google")
        print("  1. Open the link below and choose the account that has your Colab units.")
        print("  2. Approve, copy the code Google shows you, and paste it here.\n")
        subprocess.call([online_tool(), "usage"])
        text = online("usage")[1]
        if not signed_in(text):
            raise Problem("the sign-in didn't work.", ("local-ai setup online", "Try again"))
    return True


def start_card(wanted=None, busy=None):
    """Make sure our own graphics card is on. Returns its name. wanted: only this kind of card will do.
    busy: called with the kind of card each time Google has none free."""
    with Loader("Connecting to Google Colab", quiet=True):
        worked, text = online("sessions")
    card = our_card(text)
    if card and wanted in (None, card):
        return card
    if card:        # Google allows one card at a time, so the other kind has to go first
        with Loader("Switching the %s card off" % card, quiet=True):
            online("stop", "-s", ONLINE_NAME)
            text = online("sessions")[1]
        if our_card(text):
            raise Problem("the %s card is still on, so I couldn't start the %s card." % (card, wanted), "Try again in a minute.")
        change_state(online_card=None, online_busy=None)
    if not signed_in(text):
        raise Problem("you're not signed in to Google Colab.", ("local-ai setup online", "Sign in"))
    others, details = re.findall(r"^\[.*Hardware: (?!CPU)(\S+)", text, re.M), ""
    with Loader("Starting a graphics card", "online:card") as loader:
        for _ in range(3 if wanted else 2):
            for card in (wanted,) if wanted else ONLINE_CARDS:
                loader.text = "Starting a graphics card (%s)" % card
                worked, details = online("new", "-s", ONLINE_NAME, "--gpu", card, timeout=300)
                if "READY" in details or our_card(online("sessions")[1]):
                    change_state(online_card=time.time())
                    return card
                if "precondition" in details:       # Google won't allow another card now
                    break
                if busy:
                    busy(card)
            if "precondition" in details:
                break
            time.sleep(10)
    if others:
        raise Problem("Google won't start another graphics card, because one (%s) is already on in your account." % others[0],
                      "If you don't need it, open https://colab.research.google.com, choose Runtime > Manage sessions, and end it.",
                      ("local-ai image", "Make the picture on this computer instead"))
    if wanted and "precondition" not in details:
        raise Problem("Google has no free %s card right now.\n  Details: %s" % (wanted, plain(details)[-250:]),
                      "Try again in a few minutes, or choose another card.")
    raise Problem("Google has no free graphics card right now.\n  Details: " + plain(details)[-250:], "Try again in a few minutes.",
                  ("local-ai image", "Make the picture on this computer instead"))


def online_parts(lms):
    """What the Colab computer has to download. Uses the same kind of text reader as this computer."""
    ours = os.path.basename(find_reader(lms) or read_state().get("reader_was") or "")
    reader = UNCENSORED_READER if re.search(r"uncensored|abliterated", ours, re.I) else READER
    return [{"name": p[0], "url": p[1].replace("/main/", "/%s/" % ONLINE_VERSIONS.get(p, "main")) + p[0], "size": p[2], "sha256": p[3]}
            for p in (ENGINES["linux-card"], DRAWER, DECODER, reader)]


def online_events(question):
    """Run the worker on our card. Gives back its reports one at a time, and connects again if the line goes quiet."""
    name, seen, tail = "%s-%d" % (time.strftime("%H%M%S"), random.randrange(10 ** 6)), 0, []
    worker = ONLINE_WORKER + "\nimport json\nlocal_ai_worker(json.loads(%r))\n" % json.dumps(question)
    unfinished = read_state().get("online_busy")        # the last picture was stopped halfway, so the card may still be busy with it
    change_state(online_busy=True)
    for attempt in range(5):
        if attempt or unfinished:
            time.sleep(2 if attempt else 0)
            online("restart-kernel", "-s", ONLINE_NAME)     # ends the old connection; the drawing itself goes on
        handle, script = tempfile.mkstemp(suffix=".py")
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            f.write(ONLINE_FOLLOW + "\nlocal_ai_follow(%r, %r, %d)\n" % (worker, name, seen))
        process = subprocess.Popen([online_tool(), "exec", "-s", ONLINE_NAME, "--timeout", "60", "-f", script], stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=dict(os.environ, PYTHONUNBUFFERED="1"))
        keep_awake(process.pid)
        rows = queue.Queue()

        def read(pipe=process.stdout, rows=rows):
            for row in pipe:
                rows.put(row.decode("utf-8", "replace").strip())
            rows.put(None)
        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        try:
            # Connecting usually takes 5 to 15 seconds. After that there is a sign of life every 4 seconds.
            quiet = 45 if attempt else 25
            while True:
                try:
                    row = rows.get(timeout=quiet)
                except queue.Empty:
                    tail = tail[-4:] + ["no answer for %d seconds" % quiet]
                    break
                if row is None:
                    break
                if not row.startswith("LA:"):
                    tail = tail[-4:] + [plain(row)[:200]] if row else tail
                    continue
                quiet, event = 20, json.loads(row[3:])
                seen = event.get("n", seen)
                if event["stage"] in ("error", "done"):
                    change_state(online_busy=None)
                if event["stage"] == "error":
                    raise Problem("the picture couldn't be made online.\n  Details: " + plain(event["text"])[:300],
                                  ("local-ai online stop", "Switch the card off, then try again"))
                if event["stage"] != "beat":
                    yield event
                if event["stage"] == "done":
                    return
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            reader.join(5)
            process.stdout.close()
            os.remove(script)
    raise Problem("the connection to Google Colab was lost.\n  Details: " + " | ".join(tail[-3:]), "Run the same command again.")


def copy_online(remote, path):
    """Copy a finished picture from the Colab computer to this one."""
    partial, text = path[:-4] + ".unfinished.png", ""
    for _ in range(3):      # the connection can fail for a moment
        text = online("download", "-s", ONLINE_NAME, remote, partial)[1]
        try:
            with open(partial, "rb") as f:
                good = f.read(8) == b"\x89PNG\r\n\x1a\n"
        except OSError:
            good = False
        if good:
            os.rename(partial, path)
            return
    if os.path.exists(partial):
        os.remove(partial)
    raise Problem("the picture couldn't be copied to this computer.\n  Details: " + plain(text)[-250:], "Run the same command again.")


def make_picture_online(prompt, width, height, seed, path, lms, pc):
    """Make one picture with Google Colab. Returns the seconds the drawing took."""
    card, key = start_card(), "online:%dx%d" % (width, height)
    question = {"prompt": prompt, "width": width, "height": height, "seed": seed, "parts": online_parts(lms),
                "sigmas": [float(x) for x in SIGMAS.split(",")], "idle": ONLINE_IDLE * 60}
    begin, stage, step = time.monotonic(), "", 0
    try:
        with Loader("Connecting to the %s card" % card, quiet=terminal_works()) as loader:
            for event in online_events(question):
                new, stage = event["stage"] != stage, event["stage"]
                if stage == "download":
                    loader.text, loader.part = "Getting the picture model ready (first picture only)", event["part"] * 0.97
                elif stage == "load":
                    loader.text, loader.part, loader.left, loader.guess = "Loading the picture model", None, None, None
                    loader.begin = time.monotonic()
                elif stage == "draw":
                    if new:
                        begin = loader.begin = time.monotonic()
                        loader.part, loader.guess = None, picture_time(width, height)
                    step = max(step, event.get("step", 0))
                    loader.text = "Drawing, step %d of %d" % (min(step + 1, STEPS), STEPS)
                elif stage == "finish":
                    loader.text = "Finishing the picture"
                if new and stage != "done" and not terminal_works():
                    print("  %s..." % loader.text, flush=True)
            spent = time.monotonic() - begin
            loader.text = "Downloading the picture"
            copy_online("/content/local-ai/out.png", path)
    finally:
        change_state(online_card=time.time())
    remember_time(key, spent)
    return spent


def do_setup_online(pc, models, lms, words):
    """Prepare --online: permission, Google's tool and sign-in."""
    if not set_up_online():
        return cancelled()
    with Loader("Checking your Colab units", quiet=True):
        text = online("usage")[1]
    done("Online pictures are ready")
    units = re.search(r"balance: *([\d.,]+)", text)
    if units:
        print("  You have %s Colab compute units left." % units.group(1))
    steps("Next steps", [("local-ai image --online", "Make a picture with a Google graphics card")])


def do_online_stop(pc, models, lms, words):
    """Switch off our own graphics card, and nothing else."""
    if not os.path.isfile(online_tool()):
        raise Problem("--online isn't set up.", ("local-ai setup online", "Set it up"))
    with Loader("Switching the graphics card off", quiet=True):
        on = our_card(online("sessions")[1])
        if on:
            online("stop", "-s", ONLINE_NAME)
            on = our_card(online("sessions")[1])
            if on:
                raise Problem("the card is still on.", "End it at https://colab.research.google.com, under Runtime > Manage sessions.")
            text = "The Google graphics card is off"
        else:
            text = "No local-ai graphics card is on"
    change_state(online_card=None)
    done(text)


# ---------- 9. chatting in the Terminal ----------

def stream_chat(m, messages):
    """Send a chat to the model. Gives back ("thinking" or "text" or "usage", value) as it arrives."""
    style = {k: v for k, v in family_style(m["id"]).items() if m["app"] == "lmstudio" or k in ("temperature", "top_p")}
    body = dict(style, model=m["id"], messages=messages, stream=True, stream_options={"include_usage": True})
    request = urllib.request.Request(server_url(m["port"]) + "/v1/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
    inside = False
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=1800) as reply:
            for row in reply:
                row = row.decode("utf-8", "replace").strip()
                if not row.startswith("data:") or row == "data: [DONE]":
                    continue
                event = json.loads(row[5:])
                if event.get("error"):
                    raise Problem("the model stopped: %s" % str(event["error"])[:300], TIP_HEALTH)
                if event.get("usage"):
                    yield "usage", event["usage"]
                for choice in event.get("choices") or []:
                    delta = choice.get("delta") or {}
                    if delta.get("reasoning_content") or delta.get("reasoning"):
                        yield "thinking", ""
                    text = delta.get("content") or ""
                    if "<think>" in text:
                        inside, text = True, text.split("<think>")[0]
                    if inside and "</think>" in text:
                        inside, text = False, text.split("</think>", 1)[1].lstrip()
                    if text:
                        yield ("thinking", "") if inside else ("text", text)
    except (OSError, ValueError, http.client.HTTPException) as error:
        raise Problem("the model stopped answering.\n  Details: %s" % error, TIP_STATUS, TIP_HEALTH)


def plain(text):
    """Remove hidden control codes, which could change how the Terminal behaves."""
    return "".join(c for c in text if c in "\n\t" or (c.isprintable()))


def do_chat(m, pc, lms):
    box("LOCAL AI CHAT", [m["id"] + ", running on this computer", "/new  start again    /image  make a picture    /exit  finish"])
    try:
        import readline     # noqa: F401  (arrow keys and history, where available)
    except ImportError:
        pass
    messages, room = [], (m.get("context") or CONTEXT) * 2      # letters, leaving space for the answer
    while True:
        try:
            typed = input("\nYou: ").strip()
        except EOFError:
            typed = "/exit"
        if not typed:
            continue
        if typed.lower() in ("/exit", "/quit", "/bye"):
            steps("Chat finished", [TIP_STOP, ("local-ai run", "Chat again")])
            return
        if typed.lower() == "/new":
            messages = []
            print("Started a new chat.")
            continue
        if typed.lower().split()[0] == "/image":
            try:
                do_image(pc, [], lms, typed[6:].strip())
                if (m["app"], m["id"]) not in running_pairs(lms):       # stopped to make room for the picture
                    m = start_model(m, [m], lms, pc)
            except Problem as problem:
                show_problem(problem)
            continue
        if typed.startswith("/"):
            note("Commands: /new, /image, /exit")
            continue
        messages.append({"role": "user", "content": typed})
        while len(messages) > 1 and sum(len(x["content"]) for x in messages) > room:
            messages = messages[2:]     # forget the oldest question and answer
        begin, first, answer, count, loader = time.time(), None, "", None, Loader("Thinking", quiet=True, words=Loader.THINKING)
        loader.__enter__()
        try:
            for kind, value in stream_chat(m, messages):
                if kind == "usage":
                    count = value.get("completion_tokens")
                else:
                    first = first or time.time()        # when the first word or thought arrived
                    if loader:
                        loader.count += 1
                if kind == "text":
                    if loader:
                        loader.__exit__(None, None, None)
                        loader = None
                        print("\n" + paint("AI: ", "green"), end="")
                    answer += value
                    print(plain(value), end="", flush=True)
        except KeyboardInterrupt:
            answer += "" if answer else "(stopped)"
            print("\n(stopped)", end="")
        except Problem as problem:
            messages.pop()
            if loader:
                loader.__exit__(Problem, None, None)
                loader = None
            show_problem(problem)
            continue
        finally:
            if loader:
                loader.__exit__(None, None, None)
        spent = time.time() - begin
        messages.append({"role": "assistant", "content": answer or "(no answer)"})
        print("\n" + paint("%s%s, %s" % (in_words(spent), ", %.0f tokens per second" % (count / max(time.time() - first, 0.1)) if count and first else "",
                                         time.strftime("%H:%M")), "grey"))


def makes_pictures(m):
    return bool(PICTURE_WORDS.search(m["id"]))


def do_run(pc, models, lms, words):
    """Use a model here in the Terminal: a chat for text models, the picture screen for picture models."""
    if not interactive():
        raise Problem("local-ai run needs someone at the keyboard.", TIP_START,
                      ('local-ai image "a red bicycle"', "Make a picture without questions"))
    ready = [m for m in models if (m["app"], m["id"]) in running_pairs(lms)]
    drawing = REQUEST.match(words + " ")
    if words.lower() in ("image", "picture", "pictures", IMAGE_NAME.lower()) or drawing:
        return do_image(pc, models, lms, words[drawing.end():].strip() if drawing else "")
    if words:
        m, job = choose(models, words, pc)
    else:
        extra = not any(makes_pictures(m) for m in models)
        heading("Which model do you want to use?")
        for i, m in enumerate(models, 1):
            kind = paint("makes pictures", "yellow") if makes_pictures(m) else paint("answers in text", "blue")
            print("  %d. %s\n       %s, %.1f GB%s%s" % (i, m["id"], kind, m["size"] / GB,
                                                      ", " + paint("RUNNING", "green") if m in ready else "",
                                                      "" if m["fits"] else ", " + paint("TOO BIG for this computer", "red")))
        if extra:
            print("  %d. %s\n       %s%s" % (len(models) + 1, IMAGE_NAME, paint("makes pictures", "yellow"),
                                           "" if engine_program() else ", needs a download first"))
        answer = input("\nType a number or a name (Enter to cancel): ").strip()
        if not answer:
            return cancelled()
        if extra and answer == str(len(models) + 1):
            return do_image(pc, models, lms, "")
        m, job = choose(models, answer, pc)
    if makes_pictures(m):
        print("\n%s is part of a picture model, so I'm opening the picture maker." % m["id"])
        return do_image(pc, models, lms, "")
    heading("Starting")
    m = start_model(m, models, lms, pc)
    sync_apps(m, models, lms, pc)
    do_chat(m, pc, lms)


# ---------- 10. commands ----------

def pick_model(models, lms, pc, question="Which model?"):
    """Ask which model to use. With one model, or nobody to ask, choose the best."""
    usable = [m for m in models if m["fits"]]
    if len(usable) == 1:
        return usable[0]
    best = best_for(models, "code", pc)
    if not interactive():
        if not best:
            raise Problem("none of your models is a good fit for this computer.",
                          "Download a smaller model, then install it with: local-ai llm-setup", TIP_LIST)
        return best
    show_models(models, running_pairs(lms), best)
    answer = input("\n%s Type a number, a name or a job%s: " % (
        question, " (Enter for the recommended one, q to cancel)" if best else " (q to cancel)")).strip()
    if answer.lower() == "q" or (not answer and not best):
        return None
    return choose(models, answer, pc)[0] if answer else best


def running_pairs(lms):
    return {(x["app"], x["id"]) for x in running(lms)}


def tell_ready(m, more=()):
    done("Ready: %s is running" % m["id"])
    if in_opencode(m):
        steps("Next steps", ['In OpenCode, choose the model named "%s".' % opencode_name(m),
                             "Restart OpenCode if you don't see it."] + list(more or [("local-ai stop", "Stop it when you finish")]))
    else:
        steps("Next steps", [TIP_TEST, TIP_SETUP])


def do_start(pc, models, lms, words):
    if words:
        m, job = choose(models, words, pc)
        if job:
            print("\nJob: %s\nBest model: %s (%s)" % (JOBS[job][0], m["id"], why(m, job, pc)))
    else:
        m = pick_model(models, lms, pc)
        if not m:
            cancelled()
            return
    heading("Starting")
    m = start_model(m, models, lms, pc, "--alongside" in OPTS)
    sync_apps(m, models, lms, pc)
    tell_ready(m)


def stop_items(items, lms):
    for x in items:
        if x["busy"]:
            print("  Note: %s was still answering. Its answer is cut off." % x["id"])
        with Loader("Stopping " + x["id"], quiet=True):
            unload(x, lms)
        print("  %s Stopped %s" % (mark("ok"), x["id"]))
    left = [x for x in running(lms) if (x["app"], x["handle"]) in [(i["app"], i["handle"]) for i in items]]
    if left:
        raise Problem("still running: %s" % ", ".join(x["id"] for x in left), "Wait a moment, then try again.", TIP_STATUS)
    # With the server on, OpenCode could load a model again by itself.
    if lms and lmstudio_on() and not any(x["app"] == "lmstudio" for x in running(lms)):
        run([lms, "server", "stop"], 60)


def do_stop(pc, models, lms, words):
    active = running(lms)
    if not active:
        print("\nNo models are running, so there's nothing to stop.")
        steps("Next steps", [TIP_START])
        return
    want = words.lower()
    if not want and len(active) > 1:
        if not interactive():
            raise Problem("several models are running, so say which one to stop.",
                          *[("local-ai stop " + x["id"], "Stop this one") for x in active],
                          ("local-ai stop all", "Stop all of them"))
        heading("Running models")
        for i, x in enumerate(active, 1):
            print("  %d. %s (%s)" % (i, x["id"], MANAGED[x["app"]]))
        want = input('Which one should stop? Type a number, or "all" (Enter to cancel): ').strip().lower()
        if not want:
            cancelled()
            return
    if want in ("", "all"):
        chosen = active
    elif want.isdigit():
        if not 1 <= int(want) <= len(active):
            raise Problem("there's no running model number %s." % want, TIP_STATUS)
        chosen = [active[int(want) - 1]]
    else:
        chosen = [x for x in active if x["id"].lower() == want] or [x for x in active if want in x["id"].lower()]
        if len(chosen) != 1:
            raise Problem("'%s' matches %s. Running: %s" % (
                want, "more than one running model" if chosen else "no running model", ", ".join(x["id"] for x in active)), TIP_STATUS)
    print()
    stop_items(chosen, lms)
    still = running(lms)
    done("Stopped. Still running: " + ", ".join(x["id"] for x in still) if still else "All models are stopped")
    steps("Next steps", [TIP_STATUS, ("local-ai stop all", "Stop the rest")] if still else [
        ("local-ai start", "Start a model again")])


def model_paths(models, lms):
    """The files of the models in LM Studio and llama.cpp."""
    paths = [f.get("path", "") for f in (read_state().get("files") or {}).values()]
    for m in models:
        if m["app"] == "lmstudio" and lms:
            try:
                paths += lmstudio_files(m, lms)
            except (Problem, OSError):
                continue
    return [p for p in paths if p.lower().endswith((".gguf", ".safetensors")) and os.path.isfile(p)]


def kept_in_memory(paths):
    """Linux keeps files it has read in memory, even after the model is stopped. Returns how many bytes."""
    if SYSTEM != "Linux" or os.name == "nt":
        return 0
    total = 0
    try:
        libc, page = ctypes.CDLL(None, use_errno=True), os.sysconf("SC_PAGE_SIZE")
        libc.mmap.restype = ctypes.c_void_p
        libc.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_long]
        libc.munmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        libc.mincore.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_char_p]
        for path in paths:
            with open(path, "rb") as f:
                size = os.path.getsize(path)
                place = libc.mmap(None, size, 1, 1, f.fileno(), 0) if size else None        # look, but read nothing
                if place in (None, ctypes.c_void_p(-1).value):
                    continue
                pages = ctypes.create_string_buffer((size + page - 1) // page)
                if libc.mincore(place, size, pages) == 0:
                    total += pages.raw.count(b"\1") * page
                libc.munmap(place, size)
    except (OSError, AttributeError, ValueError):
        pass
    return total


def let_go(paths):
    """Ask Linux to forget these files. They stay on the disk."""
    for path in paths if hasattr(os, "posix_fadvise") else []:
        with contextlib.suppress(OSError):
            with open(path, "rb") as f:
                os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)


def empty_memory():
    """Memory that nothing uses at all, or None if this system doesn't say."""
    if SYSTEM != "Linux":
        return free_memory()
    found = re.search(r"MemFree:\s*(\d+)", read_text("/proc/meminfo"))
    return int(found.group(1)) * 1024 if found else None


def do_clear_memory(pc, models, lms, words):
    active = running(lms)
    sizes = {(m["app"], m["id"]): m["size"] for m in models}
    paths = model_paths(models, lms)
    held = [(x, sizes.get((x["app"], x["id"]), 0)) for x in active]
    in_apps = sum(size for _, size in held)
    # Files of running models are counted as part of those models.
    left_over = max(kept_in_memory(paths) - sum(size for x, size in held if x["app"] != "ollama"), 0)
    left_over = left_over if left_over > GB / 10 else 0
    before, total = empty_memory(), total_memory()

    heading("Memory to clear")
    rows = [(x["id"], size, "running in %s%s" % (MANAGED[x["app"]], ", busy answering" if x["busy"] else "")) for x, size in held]
    rows += [("Left behind by stopped models", left_over, "kept by Linux")] if left_over else []
    wide = max([len(name) for name, _, _ in rows] + [5])
    for name, size, about in rows:
        print("  %s  %s  %s" % (name.ljust(wide), ("%5.1f GB" % (size / GB)) if size else " unknown", paint(about, "grey")))
    if len(rows) > 1:
        print("  %s  %5.1f GB" % (paint("Total".ljust(wide), "bold"), (in_apps + left_over) / GB))
    if not rows:
        print("  Nothing. No models are loaded.")
    if active:
        print()
    stop_items(active, lms)
    if rows and paths:
        with waiting("Giving the memory back"):
            for _ in range(6):      # the model's program can need a moment to close
                let_go(paths)
                if kept_in_memory(paths) < GB / 10:
                    break
                time.sleep(0.5)
    done("Memory cleared: %s" % ("%d model%s unloaded, about %.1f GB given back" % (
        len(active), "" if len(active) == 1 else "s", (in_apps + left_over) / GB) if active else
        "about %.1f GB given back" % (left_over / GB) if left_over else "no models were loaded"))
    after = empty_memory()
    if rows and before and after and total:
        full, empty = ("\u2588", "\u2591") if can_show("\u2588\u2591") else ("#", ".")
        for name, value in (("Before", before), ("Now", after)):
            part = int(min(value / total, 1) * 24 + 0.5)
            print("  %-7s %s%s  %.1f GB free" % (name, paint(full * part, "green"), paint(empty * (24 - part), "grey"), value / GB))
    others = sorted({"port %d" % m["port"] for m in models if m["app"] not in MANAGED})
    if others:
        print("Models in other apps (%s) must be closed in those apps." % ", ".join(others))
    steps("Next steps", [("local-ai start", "Start a model again")])


PICTURES = "picture-maker"     # what the picture maker's own files are called in "local-ai delete"


def short(path):
    """A path that's easier to read, with ~ for the home folder."""
    return "~" + path[len(HOME):] if path.startswith(HOME + os.sep) else path


def files_in(folder):
    return [os.path.join(place, name) for place, _, names in os.walk(folder) for name in names]


def picture_files():
    """Everything the picture maker downloaded, and its /image command in OpenCode."""
    names = tuple(p[0] for p in (DRAWER, DECODER, READER))
    files = [p for p in files_in(os.path.join(IMAGE_DIR, "models")) if os.path.basename(p).startswith(names)]
    for folder in glob.glob(os.path.join(glob.escape(IMAGE_DIR), "engine-*")):
        files += files_in(folder) if os.path.isdir(folder) else [folder]
    if files and MARKER in read_text(image_command_path()):
        files.append(image_command_path())
    return files


def lmstudio_files(m, lms):
    """A model's files in LM Studio's model folder. Refuses anything outside that folder."""
    root = os.path.realpath(lms_folder(lms))
    name = next((x.get("path") or "" for x in lms_json(lms, "ls", "--llm") if x["modelKey"] == m["id"]), "")
    path = os.path.normpath(os.path.join(root, *re.split(r"[\\/]", name))) if name else ""
    folder = path if os.path.isdir(path) else os.path.dirname(path)
    inside = os.path.relpath(os.path.realpath(folder), root).split(os.sep) if name and os.path.exists(path) else []
    if len(inside) < 2 or inside[0] == "..":      # always PUBLISHER/MODEL/FILE
        raise Problem("I couldn't find the files of %s, so I deleted nothing." % m["id"],
                      "Delete it in the LM Studio app instead: open My Models, then choose Delete next to the model.")
    if os.path.isdir(path):
        return files_in(path)
    try:
        files = file_parts(path)
    except Problem:         # some parts are missing already
        files = [p for p in glob.glob(re.sub(r"-\d{5}-of-", "-*-of-", glob.escape(path))) if os.path.isfile(p)]
    others = [os.path.join(folder, n) for n in os.listdir(folder) if n.lower().endswith(".gguf")]
    helpers = [p for p in others if "mmproj" in os.path.basename(p).lower()]
    if not set(others) - set(files) - set(helpers):     # the last model here, so its extras can go too
        files += [p for p in helpers if p not in files] + files_in(os.path.join(folder, ".cache"))
    return files


def ollama_names(m, models):
    """This model, and the roomier versions that local-ai made from it. They share the same files."""
    base = re.sub(r":latest$", "", m["id"])
    return [m["id"]] + [x["id"] for x in models if x["app"] == "ollama" and
                        re.match(re.escape(base) + r"-\d+k(:latest)?$", x["id"])]


def space_freed(files):
    """How much space deleting these files gives back. A file that also exists elsewhere under another name frees nothing."""
    found = {}
    for path in files:
        info = os.lstat(path)
        found.setdefault((info.st_dev, info.st_ino), [info, set()])[1].add(path)
    return sum(info.st_size for info, names in found.values() if len(names) >= info.st_nlink)


def downloaded_originals(files):
    """The files these models were installed from, if they're still in Downloads, Desktop or Documents."""
    big = [p for p in files if re.search(r"\.(gguf|safetensors)$", p, re.I)]
    same = {(os.stat(p).st_dev, os.stat(p).st_ino) for p in big if os.path.exists(p)}
    alike = {(os.path.basename(p).lower(), os.path.getsize(p)) for p in big if os.path.exists(p)}
    mine, found = {os.path.realpath(p) for p in files if not os.path.islink(p)}, []
    for root in [os.path.join(HOME, n) for n in ("Downloads", "Desktop", "Documents")]:
        depth = root.count(os.sep)
        for folder, inside, names in os.walk(root):
            inside[:] = [d for d in inside if not d.startswith(".") and d not in ("node_modules", "venv")] \
                if folder.count(os.sep) - depth < 3 else []
            for name in names:
                path = os.path.join(folder, name)
                if not re.search(r"\.(gguf|safetensors)$", name, re.I) or os.path.islink(path) or os.path.realpath(path) in mine:
                    continue
                info = os.stat(path)
                if (info.st_dev, info.st_ino) in same or (name.lower(), info.st_size) in alike:
                    found.append(path)
    return found


def forget_models(gone, left):
    """Remove deleted models from local-ai's notes and from OpenCode's settings."""
    pairs, state = [[m["app"], m["id"]] for m in gone], read_state()
    changes = {"times": {k: v for k, v in (state.get("times") or {}).items() if not any(":%s:" % i in k + ":" for _, i in pairs)},
               "files": {k: v for k, v in (state.get("files") or {}).items() if ["llamacpp", k] not in pairs}}
    if state.get("last") in pairs:
        changes["last"] = None
    if state.get("reader") and not os.path.isfile(state["reader"]):     # online pictures go on using the same kind of reader
        changes.update(reader=None, reader_was=os.path.basename(state["reader"]))
    change_state(**{k: v for k, v in changes.items() if v or k in state})
    if not left:        # with models left, the file is written again at the next start
        remove_editor_file()
    if not os.path.isfile(settings_path()):
        return
    names = {"%s/%s" % tuple(p) for p in pairs}

    def edit(settings):
        providers = settings.get("providers") if isinstance(settings.get("providers"), dict) else {}
        for app, name in pairs:
            entries = (providers.get(app) or {}).get("models") or {}
            if entries.pop(name, None) is not None and not entries:
                del providers[app]
        for key in ("model", "small_model"):
            if settings.get(key) in names:
                del settings[key]
        spare = next((m for m in left if m["fits"] and in_opencode(m, settings)), None)
        for name, agent in (settings.get("agents") or {}).items():
            if isinstance(agent, dict) and agent.get("model") in names:
                del agent["model"]
                if name == "title" and spare:       # chat titles stay on this computer
                    agent["model"] = "%s/%s" % (spare["app"], spare["id"])
    try:
        before = load_settings()
        if change_opencode(edit, quiet=True) != before:
            print("  %s Removed from OpenCode's list. Restart OpenCode if it's open" % mark("ok"))
    except Problem as problem:
        note("OpenCode's settings weren't changed: %s" % problem)


def choose_to_delete(models, extra, lms, words):
    """Which models to delete. Never guesses: a job such as "code" doesn't count as a name."""
    everything = models + extra
    if not words:
        if models:
            show_models(models, running_pairs(lms))
        else:
            heading("Your models")
        for i, m in enumerate(extra, len(models) + 1):
            print("  %d. %s\n       %.1f GB, the files local-ai downloaded to make pictures on this computer" % (i, m["id"], m["size"] / GB))
        words = input('\nWhich one do you want to delete? Type a number or a name, or "all" (Enter to cancel): ').strip()
        if not words:
            return []
    if words.lower() == "all":
        return everything
    if words.isdigit():
        if 1 <= int(words) <= len(everything):
            return [everything[int(words) - 1]]
        raise Problem("there's no model number %s." % words, ("local-ai delete", "Choose from the list"))
    found = [m for m in everything if m["id"].lower() == words.lower()] or [m for m in everything if words.lower() in m["id"].lower()]
    if len(found) != 1:
        raise Problem("'%s' matches %s." % (words, "more than one model: " + ", ".join(m["id"] for m in found) if found else "none of your models"),
                      ("local-ai delete", "Choose from the list"))
    return found


def do_delete(pc, models, lms, words):
    """Delete models for good, after a clear warning."""
    if not interactive():
        raise Problem("deleting needs someone at the keyboard, so I deleted nothing.",
                      "Type local-ai delete in a Terminal, without --yes.")
    files = picture_files()
    extra = [{"app": "pictures", "id": PICTURES, "size": space_freed(files)}] if files else []
    if not models and not extra:
        raise Problem("there are no models to delete.", TIP_INSTALL)
    chosen = choose_to_delete(models, extra, lms, words)
    if not chosen:
        return cancelled()
    others = [m for m in chosen if m["app"] not in MANAGED and m["app"] != "pictures"]
    if others and len(others) == len(chosen):
        raise Problem("%s belongs to another app (%s), so I can't delete it." % (others[0]["id"], app_name(others[0])), "Delete it in that app.")
    chosen = [m for m in chosen if m not in others]

    # Find everything first. Nothing is deleted until all of it is known.
    plan, ollama = [], []
    for m in chosen:
        if m["app"] == "ollama":
            ollama += [n for n in ollama_names(m, models) if n not in ollama]
            continue
        plan.append((m, files if m["app"] == "pictures" else lmstudio_files(m, lms) if m["app"] == "lmstudio" else
                     file_parts(read_state()["files"][m["id"]]["path"])))
    paths = list(dict.fromkeys(p for _, group in plan for p in group))
    reader = os.path.realpath(read_state().get("reader") or "")
    if picture_running() and (any(m["app"] == "pictures" for m in chosen) or reader in paths):
        raise Problem("a picture is being made with these files right now.", "Wait until it's finished, then try again.")
    ids = {(m["app"], m["id"]) for m in chosen} | {("ollama", n) for n in ollama}
    active = [x for x in running(lms) if (x["app"], x["id"]) in ids]

    heading("This will be deleted")
    for m, group in plan:
        print("  %s  (%.1f GB, %s)" % (paint(m["id"], "bold"), sum(os.lstat(p).st_size for p in group) / GB,
                                       "%d files" % len(group) if len(group) > 1 else "1 file"))
        for path in sorted(group, key=lambda p: -os.lstat(p).st_size)[:3]:
            print("    " + short(path))
        if len(group) > 3:
            print("    and %d smaller files" % (len(group) - 3))
        if m["app"] == "llamacpp" and not any(p.startswith(MODEL_DIR + os.sep) for p in group):
            print("    " + paint("This is the file you downloaded yourself", "yellow"))
    for name in ollama:
        print("  %s  (Ollama, up to %.1f GB)" % (paint(name, "bold"), next(m["size"] for m in models if m["app"] == "ollama" and m["id"] == name) / GB))
    for x in active:
        print("  %s %s is running, so it will be stopped first" % (mark("warn"), x["id"]))
    if reader in paths:
        print("  %s Making pictures on this computer needs this file, so it would have to be downloaded again" % mark("warn"))
    if others:
        note("Left alone, because they belong to other apps: " + ", ".join(m["id"] for m in others))

    with waiting("Looking for the files you downloaded"):
        originals = downloaded_originals(paths)
    if originals:
        heading("The file you downloaded is still here too")
        for path in originals:
            print("  %s  (%.1f GB)" % (short(path), os.path.getsize(path) / GB))
        gain = space_freed(paths + originals) - space_freed(paths)
        print("  If you keep it, %.1f GB stays in use, but you can install the model again without downloading it." % (gain / GB))
        if ask("Delete it too? [y/N] ").lower() in ("y", "yes"):
            paths += originals
        else:
            originals = []

    freed = space_freed(paths) + sum(m["size"] for m in chosen if m["app"] == "ollama")
    word = "delete all" if len(chosen) > 1 else "delete"
    print("\n%s This can't be undone. The files don't go to the trash." % paint("WARNING:", "red"))
    print("%s Your chats, pictures and apps are kept." % ("It frees %s%.1f GB." % ("up to " if ollama else "about ", freed / GB)
                                                          if freed > GB / 20 else "It frees almost no space, because the other copy stays."))
    if ask('Type "%s" to go ahead (Enter to cancel): ' % word).lower().strip("\"' ") != word:
        return cancelled()

    print()
    if active:
        stop_items(active, lms)
    before, stuck = shutil.disk_usage(HOME).free, []
    with Loader("Deleting", quiet=True) if terminal_works() else contextlib.suppress():
        for path in paths:
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
            except OSError as error:
                stuck.append("%s (%s)" % (path, error.strerror))
        for name in ollama:
            request = urllib.request.Request(server_url(OLLAMA_PORT) + "/api/delete", json.dumps({"model": name}).encode(),
                                             {"Content-Type": "application/json"}, method="DELETE")
            try:
                urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=60).close()
            except OSError as error:
                stuck.append("%s in Ollama (%s)" % (name, error))
        # Tidy up folders that are empty now. rmdir never removes a folder with something in it.
        tops = [IMAGE_DIR] + ([os.path.realpath(lms_folder(lms))] if lms else [])
        for folder in sorted({os.path.dirname(p) for p in paths if p not in originals}, key=len, reverse=True):
            while any(folder.startswith(top + os.sep) for top in tops):
                with contextlib.suppress(OSError):
                    os.rmdir(folder)
                if os.path.isdir(folder):
                    break
                folder = os.path.dirname(folder)
        with contextlib.suppress(OSError):
            os.rmdir(IMAGE_DIR)
    gone = [m for m, group in plan if not any(os.path.lexists(p) for p in group)]
    gone += [{"app": "ollama", "id": n} for n in ollama if not any(s.startswith(n + " in Ollama") for s in stuck)]
    for m in gone:
        print("  %s Deleted %s" % (mark("ok"), m["id"]))
    left = [m for m in models if (m["app"], m["id"]) not in {(g["app"], g["id"]) for g in gone}]
    forget_models([m for m in gone if m["app"] != "pictures"], left)
    if stuck:
        raise Problem("some files couldn't be deleted:\n  " + "\n  ".join(stuck[:5]), "Close the app that uses them, then run local-ai delete again.")
    if lms and any(m["app"] == "lmstudio" for m in gone):
        names = {m["id"] for m in gone}
        if not wait_for(lambda: not names & {m["id"] for m in lmstudio_models(lms)}, 20):
            note("LM Studio may still show it until you restart LM Studio.")
    now = shutil.disk_usage(HOME).free
    done("Deleted. Free space: %.1f GB before, %.1f GB now" % (before / GB, now / GB))
    if background_on() and not left:
        background(False)
        print("  The start at login is off too, because there are no models left.")
    elif background_on() and not read_state().get("last"):
        note("Start another model once, so local-ai knows which one to start at login.")
    steps("Next steps", [TIP_LIST, TIP_START] if left else [TIP_ALL, TIP_INSTALL])


def do_llm_setup(pc, models, lms, words):
    apps = installed_apps(lms)
    if "--runner" in OPTS and OPTS["--runner"] not in MANAGED:
        raise Problem("--runner must be one of: " + ", ".join(MANAGED))
    if not apps:
        raise Problem("you need an app that runs models first.", TIP_ALL,
                      "Or install one of these, open it once, then try again:",
                      ("LM Studio", "https://lmstudio.ai (easiest)"), ("Ollama", "https://ollama.com/download"),
                      ("llama.cpp", "https://github.com/ggml-org/llama.cpp"))
    heading("Step 1 of 4: Find the model file")
    if words:
        m = inspect_file(clean_path(words))
    else:
        if not interactive():
            raise Problem("say which file to install.", ('local-ai llm-setup "/path/to/model.gguf"', "Use your file's path"))
        known = {os.path.basename(f.get("path", "")).lower() for f in (read_state().get("files") or {}).values()}
        if lms:
            known |= {os.path.basename((x.get("path") or "").replace("\\", "/")).lower() for x in lms_json(lms, "ls")}
        with Loader("Looking in Downloads, Desktop, Documents and this folder"):
            files = find_files(pc, known)
        best = best_for(files, "code", pc)
        for i, f in enumerate(files, 1):
            print("  %d. %s\n       %.1f GB, %s%s%s" % (i, f["parts"][0], f["size"] / GB, good_at(f),
                                                     "" if f["fits"] else ", TOO BIG for this computer",
                                                     ", RECOMMENDED" if f is best else ""))
        if not files:
            print("  No new model files found.")
        answer = input("\n%saste the full path of the file%s: " % (
            "Type a number, or p" if files else "P", " (Enter for the recommended one, q to cancel)" if best else " (q to cancel)")).strip()
        if answer.lower() == "q" or (not answer and not best):
            cancelled()
            return
        if answer.isdigit():
            if not 1 <= int(answer) <= len(files):
                raise Problem("that isn't one of the numbers in the list.", "Run the command again and choose a number shown.")
            m = files[int(answer) - 1]
        else:
            m = inspect_file(clean_path(answer)) if answer else best
    m["fits"] = not pc["limit"] or m["size"] <= pc["limit"]
    print("  %s (%.1f GB, %s)" % (m["id"], m["size"] / GB, good_at(m)))
    if re.search(r"qwen-?image|flux|stable-?diffusion|sdxl|z-?image", m["id"].lower()):
        note("This file is one part of a picture model. To make pictures with it, use: local-ai image")
    if not m["fits"] and "--include-big" not in OPTS:
        raise Problem("this model is too big. This computer can run up to about %.0f GB." % (pc["limit"] / GB),
                      "Download a smaller version of it, such as Q4.", "To try anyway, add --include-big")

    heading("Step 2 of 4: Choose the app that will run it")
    app = OPTS.get("--runner") or apps[0]
    if app not in apps:
        raise Problem("%s isn't installed on this computer." % MANAGED[app],
                      "Installed: " + ", ".join(MANAGED[a] for a in apps))
    if len(apps) > 1 and "--runner" not in OPTS and interactive():
        for i, a in enumerate(apps, 1):
            print("  %d. %s%s" % (i, MANAGED[a], " (recommended)" if i == 1 else ""))
        answer = input("Type a number (Enter for the recommended one): ").strip()
        if answer and (not answer.isdigit() or not 1 <= int(answer) <= len(apps)):
            raise Problem("that isn't one of the numbers in the list.", "Run the command again and choose a number shown.")
        app = apps[int(answer) - 1] if answer else app
    print("  Using " + MANAGED[app])

    heading("Step 3 of 4: Install it")
    m = dict(install_file(m, app, lms, pc), fits=m["fits"])
    print("  Installed as %s. Your original file is still in place." % m["id"])
    print("  Best settings for this computer:")
    show_settings(m, best_settings(m, lms, pc), pc)

    heading("Step 4 of 4: Start it")
    models = [x for x in models if (x["app"], x["id"]) != (m["app"], m["id"])] + [m]
    m = start_model(m, models, lms, pc, "--alongside" in OPTS)
    sync_apps(m, models, lms, pc)
    done("Ready: %s is running" % m["id"])
    if interactive() and yes("Test it now?"):
        do_test(pc, models + [m], lms, "")
    steps("Next steps", [TIP_TEST] + ([] if in_opencode(m) else [TIP_SETUP]) + [("local-ai health", "Check everything")])


def connect_opencode(chosen, models, lms, pc):
    def edit(settings):
        add_models(settings, models, lms, pc, "--include-big" in OPTS)
        add_safety(settings, chosen)
    change_opencode(edit)


# --- everything in one go ---

# Free models that suit different computers: its maker's licence, then file, address, size and fingerprint.
# The addresses point at one exact version, so the fingerprints stay right.
def free_model(repo, version, name, size, fingerprint, about):
    return {"part": (name, FACE + "unsloth/%s/resolve/%s/" % (repo, version), size, fingerprint), "about": about}


CATALOG = [
    free_model("Qwen3.5-2B-GGUF", "f6d5376be1edb4d416d56da11e5397a961aca8ae", "Qwen3.5-2B-Q4_K_M.gguf", 1280835840,
               "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223", "small and quick, for simple questions"),
    free_model("Qwen3.5-4B-GGUF", "e87f176479d0855a907a41277aca2f8ee7a09523", "Qwen3.5-4B-Q4_K_M.gguf", 2740937888,
               "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4", "light, for everyday questions"),
    free_model("Qwen3.5-9B-GGUF", "3885219b6810b007914f3a7950a8d1b469d598a5", "Qwen3.5-9B-Q4_K_M.gguf", 5680522464,
               "03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8", "smarter, best with a graphics card"),
    free_model("gemma-4-26B-A4B-it-GGUF", "c099eb48e663fd284577b04978a94ffccb261841", "gemma-4-26B-A4B-it-UD-IQ4_NL.gguf", 13613037280,
               "eeb867f279ea5a3d52a0dc15fe8ada677b3328a328530957f3f9a5da93cb10b8", "much smarter, and quick for its size"),
    free_model("Qwen3.6-35B-A3B-GGUF", "a483e9e6cbd595906af30beda3187c2663a1118c", "Qwen3.6-35B-A3B-UD-Q4_K_M.gguf", 22134528992,
               "ac0e2c1189e055faa36eff361580e79c5bd6f8e76bffb4ce547f167d53e31a61", "the strongest here, and quick for its size"),
]
# The program that runs them: llama.cpp. Newer versions aren't made for Intel Macs.
LLAMA_TAG, INTEL_MAC_TAG = "b13800", "b13171"
LLAMA_URL = "https://github.com/ggml-org/llama.cpp/releases/download/"
LLAMAS = {      # (system, chip, with a graphics card): (end of the file name, size, fingerprint)
    ("Linux", "x64", False): ("ubuntu-x64.tar.gz", 24876252, "7c3d012802bdb004a4b0a07fdd750e6aff465504d827337c91697bec0888aa08"),
    ("Linux", "x64", True): ("ubuntu-vulkan-x64.tar.gz", 33063504, "2833d67e7b3ab068c9188d0713b8882784367c6ac7e8c2a515598755a0abdc35"),
    ("Linux", "arm64", False): ("ubuntu-arm64.tar.gz", 20308371, "168fa8aded1d099a6d1e08b406ac4703f6034bd9fa648b1f4ad37aa05a794517"),
    ("Linux", "arm64", True): ("ubuntu-vulkan-arm64.tar.gz", 28483701, "8e3a8549c684a10cf918b8110be2c1207d5e51dac722e38b2ac3d5f0845cfb76"),
    ("macOS", "arm64", False): ("macos-arm64.tar.gz", 17971367, "e161a1fbccdbb485384f97a6fde84aeff79f9de22802e675d36a60fc8f32c971"),
    ("macOS", "x64", False): ("macos-x64.tar.gz", 12864698, "bae9cd399cb4d676a85c736edbc7c0ef4e186a5be615efd0b8d17bdaaff04b86"),
    ("Windows", "x64", False): ("win-cpu-x64.zip", 27821078, "a019e2390e76e5dcc7a09d851feff3f2cd707192878ac02ccdea655294060822"),
    ("Windows", "x64", True): ("win-vulkan-x64.zip", 31226267, "cecb2f90529c985f5b77e02c87a3a676648b4389340748d8db9008f9fba46b12"),
    ("Windows", "arm64", False): ("win-cpu-arm64.zip", 15643131, "e1ab6a6648af4219a5c99e195604529c12a17d02bcf97adb137cae4d38a894f6"),
    ("Windows", "arm64", True): ("win-vulkan-arm64.zip", 20415131, "2fbb632f1bb571ebfe77a45572966bac8cd24ebbc5f4f8ec09ac423e699967a0"),
}


def llama_downloads(pc):
    """The llama.cpp downloads that suit this computer, best first."""
    chip = {"x86_64": "x64", "amd64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(platform.machine().lower())
    chip = "arm64" if pc["apple"] else chip
    found = []
    for card in ([True, False] if pc["card_limit"] else [False]):
        if (SYSTEM, chip, card) in LLAMAS:
            end, size, fingerprint = LLAMAS[SYSTEM, chip, card]
            tag = INTEL_MAC_TAG if (SYSTEM, chip) == ("macOS", "x64") else LLAMA_TAG
            found.append((card, tag, ("llama-%s-bin-%s" % (tag, end), LLAMA_URL + tag + "/", size, fingerprint)))
    return found


def unpack(archive, folder):
    if archive.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            z.extractall(folder)
        return
    with tarfile.open(archive) as t:        # the fingerprint was checked, so these are the makers' own files
        t.extractall(folder, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))


def install_llama(pc):
    """Download llama.cpp, and keep it only if it runs here."""
    details = "there's no download for this kind of computer (%s, %s)" % (SYSTEM, platform.machine())
    for card, tag, part in llama_downloads(pc):
        archive, trial = os.path.join(LLAMA_DIR, part[0]), os.path.join(LLAMA_DIR, "trial")
        PART_NAMES[part[0]] = "llama.cpp"
        download(part, archive)
        shutil.rmtree(trial, ignore_errors=True)
        try:
            unpack(archive, trial)
            os.remove(archive)
            program = llama_in(glob.escape(trial))
            works, _, details = run([program[0], "--version"], 60) if program else (False, "", "the program is missing")
            if works and card:      # does it really see the graphics card?
                works = "vulkan" in run([program[0], "--list-devices"], 60)[2].lower()
                details = "it doesn't see the graphics card"
            if works:
                shutil.rmtree(os.path.join(LLAMA_DIR, tag), ignore_errors=True)
                os.replace(trial, os.path.join(LLAMA_DIR, tag))
                print("  %s llama.cpp is ready" % mark("ok"))
                return
        finally:
            shutil.rmtree(trial, ignore_errors=True)
    raise Problem("llama.cpp doesn't run on this computer.\n  Details: " + details[-300:],
                  "Install LM Studio from https://lmstudio.ai instead and open it once. Then run local-ai setup again.")


def setup_choices(pc, models, lms, active):
    """Models to offer: the ones already here, then downloads that fit. Best first."""
    free, sizes = free_memory(), {(m["app"], m["id"]): m["size"] for m in models}
    room = free + sum(sizes.get((x["app"], x["id"]), 0) for x in active) if free else None     # those will be stopped
    here = [dict(m, part=None, about="already on this computer") for m in models]
    known = {re.sub(r"[^a-z0-9]", "", re.sub(r"(-ud)?-i?q\d.*$", "", m["id"].lower().split("/")[-1])) for m in models}
    more = []
    for item in CATALOG:
        name, size = item["part"][0][:-5], item["part"][2]
        if re.sub(r"[^a-z0-9]", "", re.sub(r"(-ud)?-i?q\d.*$", "", name.lower())) in known:
            continue
        m = dict(make_model("file", name, size=size), part=item["part"], about=item["about"])
        m["fits"] = not pc["limit"] or size * 1.05 + GB <= pc["limit"]      # 1 GB for the conversation
        more.append(m)
    rated = []
    for m in here + more:
        points = score(m, "code", pc)
        if points is not None:
            if m["part"] and m["work"] > 4 * GB and not on_card(m, pc):
                points -= 2         # it would run, but too slowly to enjoy
            running_now = any((m["app"], m["id"]) == (x["app"], x["id"]) for x in active)
            m["room"] = running_now or not room or bool(pc["card_limit"]) or m["size"] + GB <= room
            rated.append(((m["part"] is None and m["tools"], m["room"], points), m))
    return [m for _, m in sorted(rated, key=lambda x: x[0], reverse=True)]


def do_setup_all(pc, models, lms, words):
    """Everything in one go. Asks all its questions first, then does the work without stopping."""
    if not interactive() and "--yes" not in OPTS:
        raise Problem("this needs your OK first.", "Run it in a Terminal window, or add --yes to accept the recommended choices.")
    if find_lms() and not lms:
        raise Problem("LM Studio is installed but isn't answering.", "Open the LM Studio app, then run local-ai setup again.")
    apps, active = installed_apps(lms), running(lms)
    if "--runner" in OPTS and OPTS["--runner"] not in apps:
        raise Problem("--runner must be an app on this computer: " + (", ".join(apps) or "there are none yet"))
    if any(x["busy"] for x in active):
        raise Problem("a model is still answering.", "Wait for it to finish, then try again.")
    choices = setup_choices(pc, models, lms, active)
    if not choices:
        raise Problem("I don't know a model that's small enough for this computer.",
                      "local-ai setup needs about 6 GB of memory in total.")

    heading("Choose a model")
    for i, m in enumerate(choices, 1):
        print("  %d. %-32s %5.1f GB  %s%s" % (i, m["id"][:32], m["size"] / GB, m["about"], "" if m["room"] else ". Close other apps first"))
    answer = ask("Type a number (Enter for number 1, recommended; q to cancel): ")
    if answer.lower() == "q":
        return cancelled()
    if answer and (not answer.isdigit() or not 1 <= int(answer) <= len(choices)):
        raise Problem("that isn't one of the numbers in the list.", "Run the command again and choose a number shown.")
    m = choices[int(answer or 1) - 1]
    if not m["room"]:
        raise Problem("%s needs about %.0f GB of free memory, and there isn't that much right now." % (m["id"], (m["size"] + GB) / GB),
                      "Close other apps, then run local-ai setup again.", "Or run it again and choose a smaller model from the list.")

    found, version = opencode_version() if find_opencode() else (False, "")
    old = bool(version) and int(version.split(".")[0]) < 2
    opencode = found and not old and yes("Connect it to OpenCode?")
    editors, chosen = [], []
    if interactive():
        with waiting("Looking for your code editors"):
            editors = find_editors()
    if editors:
        heading("Use it in a code editor too?")
        show_editors(editors)
        chosen = choose_editors(editors, "", "Type a number, several like 1,3, or all (Enter to skip): ")

    # One summary, one yes.
    app = m["app"] if not m["part"] else OPTS.get("--runner") or (apps[0] if apps else "llamacpp")
    llama = llama_downloads(pc) if not apps else []
    if not apps and not llama:
        install_llama(pc)       # explains what to do instead
    path = os.path.join(MODEL_DIR, m["part"][0]) if m["part"] else ""
    have = next((os.path.getsize(p) for p in (path, path + ".part") if path and os.path.isfile(p)), 0)
    size = (max(m["size"] - have, 0) if m["part"] else 0) + (llama[0][2][2] if llama else 0)
    need_disk(INSTALL_DIR, size)
    heading("This will happen")
    if llama:
        print("  %s Download llama.cpp, the free program that runs models (%.0f MB)" % (mark("ok"), llama[0][2][2] / 1e6))
    if m["part"]:
        print("  %s Download %s (%.1f GB%s)" % (mark("ok"), m["id"], m["size"] / GB, ", %.1f GB of it is already here" % (have / GB) if have else ""))
        print("    from huggingface.co. It's free, with the Apache 2.0 licence")
    print("  %s Start %s in %s and test it" % (mark("ok"), m["id"], MANAGED.get(app, "its own app")))
    others = [x["id"] for x in active if (x["app"], x["id"]) != (app, m["id"])]
    if others:
        print("  %s Stop %s, which is running now" % (mark("ok"), ", ".join(others)))
    if opencode:
        print("  %s Connect it to OpenCode, with a backup of your settings first" % mark("ok"))
    if chosen:
        print("  %s Connect %s, with the free %s add-on" % (mark("ok"), names_of(chosen), ADD_ON_NAME))
    if not yes("\nGo ahead?"):
        return cancelled()

    if size:
        heading("Downloading")
    if llama:
        install_llama(pc)
    if m["part"]:
        part = m["part"]
        PART_NAMES[part[0]] = m["id"]
        if not os.path.isfile(path) or os.path.getsize(path) != part[2]:
            download(part, path)
        print("  %s %s is downloaded" % (mark("ok"), m["id"]))
        m = dict(install_file(inspect_file(path), app, lms, pc), fits=True)
        if app != "llamacpp" and os.path.isfile(path):      # that app has its own copy now
            os.remove(path)
            with contextlib.suppress(OSError):
                os.rmdir(MODEL_DIR)
        models = [x for x in models if (x["app"], x["id"]) != (m["app"], m["id"])] + [m]
    heading("Starting and testing")
    m = start_model(m, models, lms, pc)
    models = [x for x in models if (x["app"], x["id"]) != (m["app"], m["id"])] + [m]
    answered = test_model(m)[0]
    if opencode:
        connect_opencode(m, models, lms, pc)
    sync_apps(m, models, lms, pc)
    trouble = None
    if chosen:
        try:
            do_ide(pc, models, lms, "", chosen)
        except Problem as problem:
            trouble = problem
    if not answered:
        note("The model started but didn't answer the test question. Try: local-ai test")
    done("Everything is set up. %s is running" % m["id"] if answered and not trouble else "Set up, except for what's marked above")
    rows = [("local-ai run", "Chat with it here in the Terminal")]
    if opencode:
        rows.append('In OpenCode, choose the model named "%s". Restart OpenCode if you don\'t see it.' % opencode_name(m))
    elif old:
        rows.append("Your OpenCode is version %s. Update it, then type: local-ai setup open-code" % version)
    elif not found:
        rows.append("To write code with it, install OpenCode from https://opencode.ai, then type: local-ai setup open-code")
    steps("Next steps", rows + [("local-ai stop", "Stop it when you finish"), ("local-ai", "Start it again another day")])
    if trouble:
        raise trouble

def do_setup(pc, models, lms, words):
    show_models(models, running_pairs(lms))
    big = "--include-big" in OPTS
    active, last = running_pairs(lms), read_state().get("last")
    chosen = (next((m for m in models if (m["app"], m["id"]) in active), None)
              or next((m for m in models if [m["app"], m["id"]] == last and score(m, "code", pc) is not None), None)
              or best_for(models, "code", pc))

    connect_opencode(chosen, models, lms, pc)
    skipped = [m["id"] for m in models if not m["fits"]]
    if skipped and not big:
        print("  Too big, so turned off in OpenCode: %s" % ", ".join(skipped))
    if not chosen:
        note("None of these is a good fit for OpenCode. Try a smaller model that supports tools.")
        return
    if "--no-start" in OPTS:
        done("OpenCode is set up")
        steps("Next steps", [TIP_START])
        return
    heading("Starting a model")
    chosen = start_model(chosen, models, lms, pc, alongside=(chosen["app"], chosen["id"]) in active)
    sync_apps(chosen, models, lms, pc)
    tell_ready(chosen, [("local-ai open-code status", "Check the connection (quick)"),
                        ("local-ai open-code test", "Get a real answer through OpenCode (slow)")])


def do_list(pc, models, lms, words):
    show_models(models, running_pairs(lms))
    steps("Next steps", [("local-ai start 1", "Start a model by its number"),
                         ("local-ai recommend", "See the best model for each job")])


def do_recommend(pc, models, lms, words):
    if words:
        m, job = choose(models, words, pc)
        print("\nFor %s, use: %s" % (JOBS[job][0] if job else "this choice", m["id"]))
        print("     Why:           " + why(m, job or "code", pc))
        show_settings(m, best_settings(m, lms, pc), pc)
        steps("Next steps", [('local-ai start "%s"' % words.replace('"', "'"), "Start it")])
        return
    heading("Best model for each job")
    for job, (meaning, _) in JOBS.items():
        m = best_for(models, job, pc)
        print("  %-9s %s\n            -> %s" % (job, meaning, "%s (%s)" % (m["id"], why(m, job, pc)) if m
                                               else "none of your models can do this"))
    heading("Best settings for each model")
    for m in models:
        print("  " + m["id"])
        if m["fits"]:
            show_settings(m, best_settings(m, lms, pc), pc)
        else:
            print("     Too big for this computer")
    steps("Next steps", [("local-ai start code", "Start the best model for a job"),
                         ("local-ai tune", "Save these settings in OpenCode")])


def do_tune(pc, models, lms, words):
    change_opencode(lambda settings: add_models(settings, models, lms, pc, "--include-big" in OPTS, retune=True))
    done("Your models now use the recommended settings")
    steps("Next steps", [("local-ai start", "Restart the model to apply them")])


# --- code editors ---

# Every VS Code style editor gets the same free add-on, Continue. It adds a chat that talks straight to this computer.
# Why not the editors' own chat: Cursor sends requests through its servers, Antigravity has a fixed list of models, and
# VS Code's chat sends about nine times more instructions, which takes many minutes to read without a graphics card.
ADD_ON = "Continue.continue"
ADD_ON_NAME = "Continue"
ADD_ON_SIZE = 0.24 * GB
CONTINUE_DIR = os.environ.get("CONTINUE_GLOBAL_DIR") or os.path.join(HOME, ".continue")
CONTINUE_FILE = ("models", "local-ai.yaml")     # a file of our own, so other settings of Continue are never touched
PROGRAM_DIRS = ("/snap/bin", "/usr/bin", "/usr/local/bin")
EDITORS = [     # name in commands, name to show, programs, app on macOS, folders on Windows, folder with its add-ons
    ("vscode", "VS Code", ("code",), "Visual Studio Code", ("Microsoft VS Code",), ".vscode"),
    ("vscode-insiders", "VS Code Insiders", ("code-insiders",), "Visual Studio Code - Insiders", ("Microsoft VS Code Insiders",), ".vscode-insiders"),
    ("cursor", "Cursor", ("cursor",), "Cursor", ("cursor", "Cursor"), ".cursor"),
    ("antigravity", "Antigravity", ("antigravity-ide", "antigravity-ide-snap.antigravity-ide"), "Antigravity IDE",
     ("Antigravity IDE",), ".antigravity-ide"),
    ("windsurf", "Windsurf", ("windsurf",), "Windsurf", ("Windsurf",), ".windsurf"),
    ("vscodium", "VSCodium", ("codium",), "VSCodium", ("VSCodium",), ".vscode-oss"),
]
OTHER_EDITORS = [       # these can use the model too, but local-ai can't set them up
    ("Zed", ("zed", "zeditor"), ("Zed.app",), "In Zed, open the Agent settings, choose LM Studio and press Connect."),
    ("JetBrains", ("idea", "pycharm", "webstorm", "phpstorm", "goland", "clion", "rider", "rubymine", "studio"),
     ("IntelliJ IDEA.app", "PyCharm.app", "WebStorm.app", "Android Studio.app"),
     "In a JetBrains editor, open Settings > Tools > AI Assistant > Providers & API keys and choose LM Studio."),
]


def editor_program(names, app, folders):
    """The editor's command-line program, or None if the editor isn't installed."""
    places = []
    if SYSTEM == "macOS":
        places = [os.path.join(top, "Applications", app + ".app", "Contents", "Resources", "app", "bin", n)
                  for top in ("/", HOME) for n in names]
    elif SYSTEM == "Windows":
        tops = [os.path.join(os.environ.get("LOCALAPPDATA") or HOME, "Programs"), os.environ.get("ProgramFiles") or "C:\\Program Files"]
        places = [os.path.join(top, folder, *(middle + ("bin", n + ".cmd"))) for top in tops for folder in folders
                  for middle in ((), ("resources", "app")) for n in names]
    else:
        places = [os.path.join(top, n) for top in PROGRAM_DIRS for n in names]
    # The usual places come first: one editor's "code" command can belong to another editor.
    return next((p for p in places if os.path.isfile(p)), None) or next(filter(None, map(shutil.which, names)), None)


def find_editors():
    """The installed editors that local-ai can connect."""
    connected, found = read_state().get("editors") or {}, []
    for key, name, names, app, folders, home in EDITORS:
        program = editor_program(names, app, folders)
        if program:
            found.append({"key": key, "name": name, "program": program, "home": os.path.join(HOME, home),
                          "connected": key in connected, "ours": bool(connected.get(key))})
    return found


def other_editors():
    """Installed editors that need a few clicks by hand: (name, what to do)."""
    return [(name, help_text) for name, names, apps, help_text in OTHER_EDITORS if any(map(shutil.which, names)) or (
        SYSTEM == "macOS" and any(os.path.isdir(os.path.join(top, "Applications", a)) for top in ("/", HOME) for a in apps))]


def has_add_on(editor):
    """True if Continue is in this editor. The editor keeps a list of its add-ons."""
    try:
        with open(os.path.join(editor["home"], "extensions", "extensions.json"), encoding="utf-8") as f:
            return any(x["identifier"]["id"].lower() == ADD_ON.lower() for x in json.load(f))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def editor_file():
    return os.path.join(CONTINUE_DIR, *CONTINUE_FILE)


def write_editor_file(models, first, lms, pc):
    """Tell Continue about the models. JSON text is also correct YAML, so names with odd characters are safe."""
    usable = [m for m in models if m["fits"] or m["id"] == first["id"]]
    usable.sort(key=lambda m: (m["app"], m["id"]) != (first["app"], first["id"]))       # Continue starts with the first one
    rows = ["# Written by local-ai. It's replaced each time a model starts, so don't change it here.",
            "name: Local AI", "version: 1.0.0", "schema: v1", "models:"]
    for m in usable:
        best = best_settings(m, lms, pc)
        context = (first if m["id"] == first["id"] else m).get("context") or best["context"]
        rows += ["  - name: " + json.dumps(m["id"] + " (local)"),
                 "    provider: lmstudio",       # right for every app: they all speak the same language as LM Studio
                 "    model: " + json.dumps(m["id"]),
                 "    apiBase: " + json.dumps(server_url(m["port"]) + "/v1"),
                 "    roles: [chat, edit, apply]"]
        abilities = [name for name, has in (("tool_use", m["tools"]), ("image_input", m["vision"])) if has]
        rows += ["    capabilities: [%s]" % ", ".join(abilities)] if abilities else []
        rows += ["    defaultCompletionOptions:", "      contextLength: %d" % context,
                 "      maxTokens: %d" % min(best["output"], context // 4)]
        rows += ["      %s: %s" % (ours, best["style"][theirs]) for theirs, ours in (("temperature", "temperature"), ("top_p", "topP"))
                 if theirs in best["style"]]
    text = "\n".join(rows) + "\n"
    if read_text(editor_file()) != text:
        write_file(editor_file(), text)


def sync_apps(m, models, lms, pc):
    """After a start: tell OpenCode and the connected code editors which model is running."""
    sync_opencode(m, lms, pc)
    if read_state().get("editors"):
        try:
            write_editor_file(models, m, lms, pc)
        except OSError as error:
            note("The model is running, but your code editors weren't updated: %s" % error)


def remove_editor_file():
    """Remove our file, and the folder if nothing else is in it."""
    with contextlib.suppress(OSError):
        os.remove(editor_file())
        os.rmdir(os.path.dirname(editor_file()))


def choose_editors(editors, words, question):
    """Editors from a typed answer such as 1,3 or cursor or all."""
    words = words.strip() or ask(question)
    if words.lower() in ("", "q"):
        return []
    if words.lower() == "all":
        return editors
    if any(e["name"].lower() == words.lower() for e in editors):
        return [e for e in editors if e["name"].lower() == words.lower()]
    chosen = []
    for word in re.split(r"[,\s]+(?:and\s+)?", words.strip(" ,")):
        squeezed = re.sub(r"[^a-z0-9]", "", word.lower())
        if word.isdigit():
            match = editors[int(word) - 1:int(word)] if int(word) else []
        else:
            names = [(e, re.sub(r"[^a-z0-9]", "", e["name"].lower())) for e in editors]
            match = [e for e, name in names if name == squeezed] or [e for e, name in names if squeezed and squeezed in name][:1]
        if not match:
            raise Problem("'%s' isn't one of your editors." % word, "Type a number, a name, or all.", ("local-ai ide", "See the list"))
        chosen += [e for e in match if e not in chosen]
    return chosen


def show_editors(editors):
    for i, e in enumerate(editors, 1):
        print("  %2d. %-18s %s" % (i, e["name"], paint("connected", "green") if e["connected"] else paint("not connected", "grey")))


def names_of(editors):
    names = [e["name"] for e in editors]
    return " and ".join([", ".join(names[:-1])] * (len(names) > 1) + names[-1:])


def ide_model(models, lms, pc):
    """The model that is running now, or one the person picks. Returns (model, True if it's running with enough room)."""
    active = {(x["app"], x["id"]): x for x in running(lms)}
    m = next((m for m in models if (m["app"], m["id"]) in active), None)
    if not m:
        return pick_model(models, lms, pc, "Which model do you want in your editor?"), False
    context = active[m["app"], m["id"]]["context"]
    if context:
        m["context"] = context
    return m, not context or context >= MIN_CONTEXT


def do_ide(pc, models, lms, words, chosen=None):
    """Connect a local model to the code editors on this computer. With chosen, everything was agreed already."""
    agreed = bool(chosen)
    typed = words.split()
    if typed and typed[0].lower() in ("remove", "disconnect"):
        return ide_remove(" ".join(typed[1:]))
    if not models:
        raise Problem("no models found, so there's nothing to connect yet.", TIP_INSTALL)
    with waiting("Looking for your code editors"):
        editors, others = find_editors(), other_editors()
    if not editors:
        raise Problem("I couldn't find a code editor that I can connect.", *(
            [text for _, text in others] or ["It works with " + ", ".join(e[1] for e in EDITORS) + "."]))
    if not words and not agreed and not interactive():
        raise Problem("please say which editor to connect.", *[("local-ai ide " + e["key"], "Connect " + e["name"]) for e in editors])
    if not words and not agreed:
        heading("Code editors on this computer")
        show_editors(editors)
        for name, text in others:
            print("   -  %-18s %s" % (name, paint("by hand: " + text, "grey")))
        print()
    chosen = chosen or choose_editors(editors, words, "Which one? Type a number, several like 1,3, or all (Enter to cancel): ")
    if not chosen:
        return cancelled()
    m, ready = ide_model(models, lms, pc)
    if not m:
        return cancelled()

    missing = [e for e in chosen if not has_add_on(e)]
    heading("This will happen")
    if missing:
        print("  %s Add %s to %s\n    (a free chat add-on, about %.0f MB for each editor)" % (
            mark("ok"), ADD_ON_NAME, names_of(missing), ADD_ON_SIZE / 1e6))
    print("  %s Connect it to %s, on this computer only" % (mark("ok"), m["id"]))
    if not ready:
        print("  %s Start %s" % (mark("ok"), m["id"]))
    print("  Your editor's own settings, add-ons and AI are kept. But Continue uses the keys Ctrl+L and Ctrl+I,")
    print("  so in some editors those will open Continue instead of the editor's own AI.")
    print("  Good to know: Continue's makers no longer update it. It works today, but may stop working one day.")
    if not agreed and not yes("\nGo ahead?"):
        return cancelled()

    print()
    failed, state = [], dict(read_state().get("editors") or {})
    for e in chosen:
        if e in missing:
            with waiting("Adding %s to %s" % (ADD_ON_NAME, e["name"])):
                worked, _, text = run([e["program"], "--install-extension", ADD_ON], 600)
            if not worked:
                failed.append((e, text.strip().splitlines()[-1][:200] if text.strip() else "no reason given"))
                print("  %s %s: %s couldn't be added" % (mark("fail"), e["name"], ADD_ON_NAME))
                continue
        state[e["key"]] = bool(state.get(e["key"]) or e in missing)       # True: we added it, so we may remove it
        change_state(editors=state)
        print("  %s %s has %s" % (mark("ok"), e["name"], ADD_ON_NAME))
    connected = [e for e in chosen if e["key"] in state and e not in [f for f, _ in failed]]
    if connected:
        if not ready:
            m = start_model(m, models, lms, pc)
            sync_apps(m, models, lms, pc)
        write_editor_file(models, m, lms, pc)
        done("%s can now use %s" % (names_of(connected), m["id"]))
        steps("Next steps", [
            "1. If the editor is open, close it and open it again.",
            "2. Click the Continue icon (a ring) in the bar on the left. If you don't see it, press\n"
            "     Ctrl+Shift+P (Cmd+Shift+P on a Mac), type Show Continue and press Enter.",
            "3. If it asks for an API key, close that box. You don't need one.",
            '4. Under the message box, check the model name. It should end with "(local)".',
            "5. Type your question. Chat is for questions. Agent can also read and change your files. You\n"
            "     switch between them at the bottom left of the box.",
            "6. When Agent changes a file, wait until you see the red and green lines, then click Accept.\n"
            "     If you accept sooner, nothing changes."])
        if not on_card(m, pc):
            print("\n  Without a graphics card, the first answer can take a minute or two. Later ones are quicker.")
        print("  The model has to be running: after a restart, type local-ai start.")
        print("  The editor's own AI (Copilot, Cursor or Gemini) is separate and still works online.")
        steps("Also useful", [("local-ai ide remove", "Disconnect an editor"), TIP_STOP])
    if failed:
        raise Problem("these editors weren't connected:\n  " + "\n  ".join("%s: %s" % (e["name"], text) for e, text in failed),
                      "Check your internet connection, then run local-ai ide again.",
                      "Or open the editor's Extensions page, search for Continue and install it there.")


def ide_remove(words):
    editors = [e for e in find_editors() if e["connected"]]
    state = dict(read_state().get("editors") or {})
    if not editors:
        remove_editor_file()        # an editor that was uninstalled may have left it behind
        change_state(editors={})
        raise Problem("no code editor is connected.", ("local-ai ide", "Connect one"))
    if not words and not interactive():
        raise Problem("please say which editor to disconnect.", *[("local-ai ide remove " + e["key"], e["name"]) for e in editors])
    if not words:
        heading("Connected editors")
        show_editors(editors)
        print()
    chosen = choose_editors(editors, words, "Which one do you want to disconnect? (Enter to cancel): ")
    if not chosen:
        return cancelled()
    ours = [e for e in chosen if e["ours"]]
    if ours and not yes("Remove the %s add-on from %s?" % (ADD_ON_NAME, names_of(ours))):
        return cancelled()
    stuck = []
    for e in chosen:
        if e["ours"] and has_add_on(e):
            with waiting("Removing %s from %s" % (ADD_ON_NAME, e["name"])):
                worked = run([e["program"], "--uninstall-extension", ADD_ON], 120)[0]
            if not worked:
                stuck.append(e["name"])
                continue
        state.pop(e["key"], None)
        change_state(editors=state)
        print("  %s %s is disconnected%s" % (mark("ok"), e["name"], "" if e["ours"] else ". You added Continue yourself, so it's still there"))
    if not state:
        remove_editor_file()
    if stuck:
        raise Problem("%s couldn't be removed from %s." % (ADD_ON_NAME, " and ".join(stuck)),
                      "Close the editor and try again, or remove Continue on its Extensions page.")
    done("Done. Your models and the editors themselves are unchanged")
    steps("Next steps", [("local-ai ide", "Connect an editor again")])


def check_editors():
    editors = [e for e in find_editors() if e["connected"]]
    if not editors:
        return
    heading("Code editors")
    for e in editors:
        fine = has_add_on(e) and os.path.isfile(editor_file())
        line("ok" if fine else "warn", e["name"], "connected" if fine else "the connection is incomplete",
             None if fine else "local-ai ide " + e["key"])


def current_model(models, lms):
    active, last = running_pairs(lms), read_state().get("last")
    mine = [m for m in models if (m["app"], m["id"]) in active] or [m for m in models if m["app"] not in MANAGED]
    if not mine:
        raise Problem("no model is running.", TIP_START)
    if any(x["busy"] for x in running(lms)):
        raise Problem("the model is busy answering something, probably in OpenCode.", "Try again when it has finished.",
                      TIP_STATUS)
    return next((m for m in mine if [m["app"], m["id"]] == last), mine[0])


def test_model(m):
    """Ask the running model two things. Returns (it answered, it can use tools)."""

    def chat(text, **more):
        begin, what = time.time(), "Checking its tools" if more else "Asking it a question"
        with Loader(what, "test:%s:%s" % (m["id"], "tools" if more else "answer"), quiet=terminal_works(), words=Loader.THINKING if not more else ()):
            reply = get_json(server_url(m["port"]) + "/v1/chat/completions", dict(
                {"model": m["id"], "messages": [{"role": "user", "content": text}], "max_tokens": 1500}, **more), 900)
        try:
            return reply["choices"][0]["message"], reply.get("usage") or {}, time.time() - begin
        except (KeyError, IndexError, TypeError):
            raise Problem("the model didn't answer properly. Restarting it often helps:",
                          TIP_STOP, ("local-ai start", "Start it again"))
    message, usage, seconds = chat("Say hello in five words.")
    answer = (message.get("content") or "").strip()
    line("ok" if answer else "warn", "Answer", answer[:200] or "it was still thinking when time ran out")
    if usage.get("completion_tokens"):
        line("ok", "Speed", "%.0f seconds, about %.0f tokens per second" % (
            seconds, usage["completion_tokens"] / max(seconds, 0.01)))
    tool = {"type": "function", "function": {"name": "list_files", "description": "List the files in a folder",
            "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}}
    message = chat("Use the tool to list the files in the folder src.", tools=[tool])[0]
    works = any((c.get("function") or {}).get("name") == "list_files" for c in message.get("tool_calls") or [])
    line("ok" if works else "warn", "Tools", "working" if works else "it didn't use the tool, so OpenCode may struggle with it")
    return bool(answer), works


def do_test(pc, models, lms, words):
    m = current_model(models, lms)
    heading("Testing " + m["id"])
    answered, works = test_model(m)
    if answered and works:
        done("The model works")
        steps("Next steps", [("local-ai open-code test", "Try it through OpenCode (slow)") if in_opencode(m) else TIP_SETUP])
    else:
        steps("What to do", [("local-ai test", "Try again; models don't answer the same way every time"),
                             ("local-ai recommend", "See if another model suits you better")])


# --- health checks ---

def fix_rows():
    """What to do about the problems found, without repeats."""
    rows = []
    for name, fix in FIXES:
        row = (fix, name) if fix.startswith("local-ai") else "%s: %s" % (name, fix)
        same = next((x for x in rows if isinstance(x, tuple) and isinstance(row, tuple) and x[0] == fix), None)
        if same:
            rows[rows.index(same)] = (fix, same[1] + ", " + name.lower())
        elif row not in rows:
            rows.append(row)
    return [(row[0], "Fixes: " + row[1]) if isinstance(row, tuple) else row for row in rows]


def suggestions(models, active, pc=None):
    """The most useful thing to do next, based on how things are now."""
    if not models:
        return [TIP_ALL, TIP_INSTALL]
    if not active:
        return [TIP_START]
    here = [m for m in models if (m["app"], m["id"]) in [(x["app"], x["id"]) for x in active]]
    if here and not in_opencode(here[0]):
        return [TIP_TEST, TIP_SETUP]
    rows = [("local-ai run", "Chat with it here in the Terminal"), ("local-ai stop", "Stop the model when you finish")]
    if not background_on():
        rows.append(("local-ai enable background", "Start it automatically when you log in"))
    return rows


def check_apps(models, lms):
    heading("Model apps")
    apps = installed_apps(lms)
    for app, port in (("lmstudio", LMS_PORT), ("ollama", OLLAMA_PORT), ("llamacpp", LLAMA_PORT)):
        if app == "lmstudio" and not lms and find_lms():
            line("fail", MANAGED[app], "installed, but not answering", "open the app, then check again")
            continue
        if app not in apps:
            line("off", MANAGED[app], "not installed")
            continue
        on = get_json(server_url(port) + ("/api/tags" if app == "ollama" else "/v1/models"), timeout=2) is not None
        if on and open_to_network(port):
            line("fail", MANAGED[app], "other devices on your network can reach it", "turn off network access in its settings")
        else:
            line("ok" if on else "off", MANAGED[app], "on, only reachable from this computer" if on else "installed, not running")
    if not apps and not find_lms():
        line("fail", "Any app", "no app to run models", "local-ai setup")
    for port in sorted({m["port"] for m in models if m["app"] not in MANAGED}):
        line("ok", "Port %d" % port, "another model app is running")


def check_models(models, lms, active):
    heading("Models")
    if not models:
        line("fail", "Installed", "none found", "local-ai setup")
    else:
        big = sum(not m["fits"] for m in models)
        line("ok", "Installed", "%d%s" % (len(models), " (%d too big for this computer)" % big if big else ""))
    for x in active:
        size = " with room for %s tokens" % format(x["context"], ",") if x["context"] else ""
        if x["context"] and x["context"] < MIN_CONTEXT:
            line("warn", "Running", "%s%s, too small for OpenCode" % (x["id"], size), 'local-ai start "%s"' % x["id"])
        else:
            line("ok", "Running", "%s%s%s" % (x["id"], size, ", busy answering" if x["busy"] else ""))
    if not active:
        line("off", "Running", "no model is running")


def check_opencode(models, active):
    heading("OpenCode")
    program = find_opencode()
    version = opencode_version()[1]
    if not program and not os.path.isdir(CONFIG_DIR):
        line("off", "App", "not installed. Get it from https://opencode.ai")
        return
    if version and int(version.split(".")[0]) < 2:
        line("fail", "App", "version %s is too old" % version, "update OpenCode to version 2")
    else:
        line("ok" if program else "warn", "App", "version " + version if version else "installed" if program else "not found")
    try:
        settings = load_settings()
    except Problem as problem:
        line("fail", "Settings", str(problem).replace("\n", " "))
        return
    listed = [m for m in models if in_opencode(m, settings)]
    if not listed:
        line("fail", "Models", "none of your models are connected", "local-ai setup open-code")
        return
    line("ok" if len(listed) == len(models) else "warn", "Models", "%d of %d connected" % (len(listed), len(models)),
         None if len(listed) == len(models) else "local-ai setup open-code")
    for m in listed:
        address = str(((settings["providers"][m["app"]].get("settings") or {}).get("baseURL")) or "")
        if address and not LOCAL_ADDRESS.match(address):
            line("fail", "Address", "%s isn't on this computer: %s" % (m["app"], address), "correct it in OpenCode's settings")
            break
    for x in active:
        m = next((m for m in models if (m["app"], m["id"]) == (x["app"], x["id"])), None)
        if m and not in_opencode(m, settings):
            line("warn", "Connection", x["id"] + " is running but not connected", "local-ai setup open-code")
        elif m and x["context"] and saved_context(settings, m) > x["context"]:
            line("warn", "Connection", "OpenCode expects more room than %s has" % x["id"], 'local-ai start "%s"' % x["id"])
        elif m:
            line("ok", "Connection", x["id"] + " is ready to use")
    if not active:
        line("off", "Connection", "ready, but no model is running")
    rules = settings.get("permissions", settings.get("permission"))
    rules = rules if isinstance(rules, list) else []
    last = next((r.get("effect") for r in reversed(rules) if isinstance(r, dict) and r.get("action") in ("shell", "*")), None)
    if last in ("ask", "deny"):
        line("ok", "Safety", "asks before running commands" if last == "ask" else "commands are blocked")
    else:
        line("warn", "Safety", "may run commands without asking", "set shell to ask in OpenCode's permission settings")
    title = str(((settings.get("agents") or {}).get("title") or {}).get("model") or "")
    if OUR_MODEL.match(title):
        line("ok", "Chat titles", "made on this computer")
    else:
        line("warn", "Chat titles", "may be made by an online model", "local-ai setup open-code")


def finish_checks(rows=()):
    problems, warnings = COUNTS["fail"], COUNTS["warn"]
    if not problems and not warnings:
        done("Everything looks good (%d checks passed)" % COUNTS["ok"])
        steps("Next steps", rows)
        return
    parts = ["%d %s%s" % (n, word, "" if n == 1 else "s") for n, word in ((problems, "problem"), (warnings, "warning")) if n]
    print("\n%s %s" % (mark("fail" if problems else "warn"), paint("Found " + " and ".join(parts), "bold")))
    steps("How to fix it", fix_rows())
    if problems:
        sys.exit(1)


def do_health(pc, models, lms, words):
    print(paint("LOCAL AI HEALTH", "bold"))
    heading("Computer")
    line("ok", "System", "%s (%s)" % (SYSTEM, platform.machine()))
    ram, free = total_memory(), free_memory()
    line("ok", "Memory", "%.0f GB%s" % (ram / 1024 ** 3, ", %.0f GB available" % (free / 1024 ** 3) if free else ""))
    line("ok", "Model size", "up to about %.0f GB fits" % (pc["limit"] / GB))
    space = shutil.disk_usage(HOME).free
    line("ok" if space > SPARE_DISK else "warn", "Disk", "%.0f GB free" % (space / GB),
         None if space > SPARE_DISK else "free up some space before you download more models")
    active = running(lms)
    check_apps(models, lms)
    check_models(models, lms, active)
    check_opencode(models, active)
    check_editors()
    heading("Pictures")
    job, needs = picture_running(), missing_parts(lms)
    if engine_program() and not needs:
        line("ok", "Picture maker", IMAGE_NAME + " is ready")
        added = MARKER in read_text(image_command_path())
        line("ok" if added else "off", "In OpenCode", "type /image and a description" if added
             else "not added. To add it: local-ai setup images")
    elif engine_program() or have_part(DRAWER):
        line("warn", "Picture maker", "some files are missing", "local-ai setup images")
    else:
        line("off", "Picture maker", "not set up. To set it up: local-ai setup images")
    if job:
        line("ok", "Working on", os.path.basename(job["path"]))
    heading("The local-ai command")
    line("ok" if is_installed() else "warn", "Command", "installed, version " + VERSION if is_installed() else "not installed",
         None if is_installed() else "local-ai install")
    on = background_on()
    line("ok" if on else "off", "At login", "your last model starts by itself" if on
         else "off, so you start the model yourself")
    finish_checks(suggestions(models, active))


def do_status(pc, models, lms, words):
    active, known = running(lms), {(m["app"], m["id"]): m for m in models}
    print(paint("LOCAL AI STATUS", "bold"))
    for x in active:
        m, small = known.get((x["app"], x["id"])), bool(x["context"] and x["context"] < MIN_CONTEXT)
        heading(x["id"])
        if small:
            line("warn", "State", "running, but with too little room for OpenCode", 'local-ai start "%s"' % x["id"])
        else:
            line("ok", "State", "busy answering" if x["busy"] else "running and ready")
        line("ok", "App", MANAGED[x["app"]])
        if x["context"]:
            line("warn" if small else "ok", "Conversation", "up to %s tokens" % format(x["context"], ","))
        if m and m["size"]:
            line("ok", "Memory", "about %.1f GB" % (m["size"] / GB))
        connected = bool(m) and in_opencode(m)
        line("ok" if connected else "off", "OpenCode", 'choose "%s"' % opencode_name(m) if connected else "not connected")
    if not active:
        heading("Models")
        line("off", "Running", "no model is running")
        line("ok" if models else "off", "Installed", str(len(models)) if models else "none yet")
    job = picture_running()
    if job:
        spent = time.time() - job["began"]
        heading("Picture being made")
        line("ok", "Time so far", in_words(spent))
        if job.get("guess"):
            left = job["guess"] - spent
            line("ok", "Time left", "about %s, ready around %s" % (in_words(left), time.strftime(
                "%H:%M", time.localtime(time.time() + left))) if left > 0 else "almost done")
        line("ok", "Saving to", job["path"])
    elif read_state().get("picture"):
        path = read_state()["picture"]["path"]
        heading("Last background picture")
        if os.path.exists(path):
            line("ok", "Finished", path)
        else:       # moved, deleted or never finished
            line("off", "Picture", "not there any more, or it didn't finish. Details: " + os.path.join(DATA_DIR, "picture.log"))
    if time.time() - (read_state().get("online_card") or 0) < 3600 and os.path.isfile(online_tool()):
        heading("Google graphics card")
        with Loader("Asking Google", quiet=True) if terminal_works() else contextlib.suppress():
            worked, text = online("sessions")
        card = our_card(text)
        line("ok" if card else "off", "Card", "%s, on and using your Colab units. To switch it off: local-ai online stop" % card if card
             else "off" if worked and signed_in(text) else "couldn't ask Google")
    check_editors()
    heading("In general")
    for app, port in (("lmstudio", LMS_PORT), ("ollama", OLLAMA_PORT), ("llamacpp", LLAMA_PORT)):
        if open_to_network(port):
            line("fail", "Privacy", "other devices on your network can reach " + MANAGED[app],
                 "turn off network access in %s's settings" % MANAGED[app])
    for port in sorted({m["port"] for m in models if m["app"] not in MANAGED}):
        line("ok", "Other app", "models are available on port %d" % port)
    line("ok" if background_on() else "off", "At login", "your last model starts by itself" if background_on() else "off")
    if FIXES:
        steps("How to fix it", fix_rows())
    else:
        steps("Next steps", suggestions(models, active) + [("local-ai health", "Check everything")])


def do_open_code_status(pc, models, lms, words):
    check_opencode(models, running(lms))
    finish_checks()


def do_open_code_test(pc, models, lms, words):
    m = current_model(models, lms)
    check_opencode(models, running(lms))
    program = find_opencode()
    if COUNTS["fail"] or not program or not in_opencode(m):
        raise Problem("OpenCode isn't ready yet.", *(fix_rows() or [TIP_SETUP]))
    heading("Asking %s for one word through OpenCode" % m["id"])
    print("  This can take 10 minutes or more without a graphics card. Press Ctrl+C to cancel.", flush=True)
    begin, word = time.time(), "PINEAPPLE"
    with tempfile.TemporaryDirectory() as folder:
        extra = {"creationflags": 0x08000000} if SYSTEM == "Windows" else {}
        try:
            with Loader("Waiting for the answer", "opencode:" + m["id"], words=Loader.THINKING):
                r = subprocess.run([program, "--standalone", "run", "--archived", "--format", "json", "--title", "local-ai test",
                                    "--model", "%s/%s" % (m["app"], m["id"]),
                                    "Reply with only this word and nothing else: " + word], cwd=folder, timeout=2400,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   encoding="utf-8", errors="replace", **extra)
        except subprocess.TimeoutExpired:
            raise Problem("there was no answer after 40 minutes.", "Try a smaller model.", TIP_TEST)
    answer = opencode_answer(r.stdout)
    if not answer:
        raise Problem("OpenCode didn't get an answer.\n  Details: " + (r.stderr or r.stdout)[-400:].strip(), TIP_TEST, TIP_HEALTH)
    took = "%d seconds" % (time.time() - begin)
    line("ok" if word in answer.upper() else "warn", "Real answer",
         "%s (%s)" % (answer[:100], took) if word in answer.upper() else "it answered, but not as asked: " + answer[:100])


def opencode_answer(output):
    """The model's written answer from OpenCode's step-by-step output."""
    texts = []
    for row in output.splitlines():
        try:
            event = json.loads(row)
        except ValueError:
            continue
        part = event.get("part") if isinstance(event, dict) else None
        if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str):
            texts.append(part["text"])
    return " ".join(texts).strip()


# --- help ---

def show_commands():
    group = ""
    for title, usage, meaning, _ in COMMANDS.values():
        if title != group:
            heading(title)
            group = title
        print("  %s %s" % (paint("local-ai %-20s" % usage, "blue"), meaning))


def do_guide():
    print(paint("LOCAL AI GUIDE", "bold") + "  (version %s)" % VERSION)
    print("\nlocal-ai sets up AI models on your own computer and connects them to OpenCode.")
    steps("First time", [("local-ai setup", "Gets a model that suits this computer and connects everything")])
    steps("Or step by step, with a model file you downloaded", [
        ("1. local-ai llm-setup", "Install the file"),
        ("2. local-ai setup open-code", "Connect it to OpenCode"),
        ("3. local-ai health", "Check that everything works")])
    print("\n  After that, just type local-ai. It starts your last model and shows a menu.")
    show_commands()
    steps("I want to...", [
        ("local-ai run", "Chat in the Terminal, or make pictures"),
        ('local-ai image "a red bicycle"', "Make a picture"),
        ('local-ai image "a red bicycle" --online', "Make it faster, with a Google graphics card"),
        ("local-ai start code", "Use my best model for writing code"),
        ('local-ai start "explain this screenshot"', "Describe the job and let it choose"),
        ("local-ai start 2 --alongside", "Run a second model at the same time"),
        ('local-ai llm-setup "/path/to/model.gguf"', "Install one exact file"),
        ("local-ai stop all", "Stop everything"),
        ("local-ai ide", "Use my model in VS Code, Cursor or Antigravity"),
        ("local-ai delete", "Delete a model and free its disk space")])
    steps("Jobs for start and recommend", [(name, meaning) for name, (meaning, _) in JOBS.items()])
    steps("Options", list(OPTIONS.items()) + [(k, "with image: " + v) for k, v in PICTURE_OPTIONS.items()])
    steps("If something goes wrong", [
        ("local-ai health", "Shows what's wrong and how to fix it"),
        ("local-ai start", "Reloads a model that has too little room"),
        ("local-ai clear-memory", "Helps when the computer is slow"),
        ("local-ai update", "Gets the newest fixes")])
    steps("How it chooses a model", [
        "- It skips models that are too big for your memory or graphics card.",
        "- It prefers models that can use tools, because OpenCode needs that.",
        "- It weighs size (smarter) against speed on your computer.",
        "- It matches words in your request to a job. That's a good guess, not a guarantee.",
        "- It doesn't switch models by itself while you chat."])
    steps("Stay safe", [
        '- In OpenCode, check that the model name says "(local)" before sharing private work.',
        "- Read every approval prompt. Reject anything you don't understand.",
        "- Only security-test apps you own or have permission to test."])
    steps("More help", [("local-ai help start", "Explains one command, with examples")])


def do_help(command):
    title, usage, meaning, more = COMMANDS[command]
    more = more.replace("@PICTURE@", "\n".join("  %-10s %s" % i for i in PICTURE_OPTIONS.items()))
    print("%s\n%s" % (paint("local-ai " + usage, "bold"), meaning))
    print("\n" + more)
    steps("Related commands", [("local-ai " + u.split(" [")[0], text) for name, (group, u, text, _) in COMMANDS.items()
                               if group == title and name != command][:4])


# --- updating ---

def download_newest():
    """The newest version of this script from GitHub, as text."""
    try:
        with urllib.request.urlopen("https://raw.githubusercontent.com/%s/main/setup-local-ai.py" % REPO, timeout=30) as reply:
            return reply.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise Problem("GitHub couldn't send the update (error %d)." % error.code, "Try again later.")
    except (OSError, ValueError, http.client.HTTPException):
        raise Problem("I couldn't reach GitHub.", "Check your internet connection, then try again.")
    if shutil.which("gh"):          # a private project needs you to be signed in
        ok, text, _ = run([shutil.which("gh"), "api", "-H", "Accept: application/vnd.github.raw",
                           "repos/%s/contents/setup-local-ai.py" % REPO], 60)
        if ok:
            return text
    raise Problem("the update isn't available to you. The project may be private.",
                  "If you have access, sign in with GitHub's own tool: gh auth login")


def version_number(text):
    found = re.search(r'^VERSION = "(\d+)\.(\d+)\.(\d+)"', text, re.M)
    return tuple(int(x) for x in found.groups()) if found else None


def update():
    if not is_installed():
        raise Problem("the local-ai command isn't installed yet.", "To install it, run setup-local-ai.py")
    with Loader("Checking for a newer version", quiet=terminal_works()):
        text = download_newest()
    newest, mine = version_number(text), version_number('VERSION = "%s"' % VERSION)
    if not newest or MARKER not in text:
        raise Problem("the download doesn't look right, so nothing was changed.", "Try again later.")
    if newest <= mine:
        done("You already have the newest version (%s)" % VERSION)
        return
    number = ".".join(str(x) for x in newest)
    print("  Updating from %s to %s..." % (VERSION, number), flush=True)
    trial = script_path() + ".new"
    write_file(trial, text)
    try:        # make sure it runs on this computer before replacing the old one
        if not run([python_path(), "-I", trial, "--version"], 60)[1].startswith("local-ai " + number):
            raise Problem("the new version doesn't run on this computer, so I kept version %s." % VERSION,
                          "You may need a newer Python: https://www.python.org/downloads/")
        os.replace(trial, script_path())
    finally:
        if os.path.exists(trial):
            os.remove(trial)
    details = run([python_path(), "-I", script_path(), "install"], 60)
    if not details[0]:
        raise Problem("version %s is in place, but setting up its command failed.\n  Details: %s" % (number, details[2][-300:]),
                      ("local-ai install", "Try that part again"))
    done("Updated to version " + number)
    news = run([python_path(), "-I", script_path(), "--version"], 60)[1].strip().splitlines()[1:]
    print("\n".join(news))
    steps("Next steps", [TIP_HEALTH[:1] + ("Check that everything still works",)])


def ask_menu():
    names = [n for n in COMMANDS if n not in ("menu", "install", "uninstall")]
    heading("What would you like to do?")
    for i, name in enumerate(names, 1):
        if i == 1 or COMMANDS[name][0] != COMMANDS[names[i - 2]][0]:
            print("  " + paint(COMMANDS[name][0], "grey"))
        print("  %2d. %s" % (i, COMMANDS[name][2]))
    answer = input("\nType a number (Enter to finish): ").strip()
    if not answer:
        return None
    if not answer.isdigit() or not 1 <= int(answer) <= len(names):
        raise Problem("that isn't one of the numbers in the list.", "Run the command again and choose a number shown.")
    print()
    return names[int(answer) - 1]


def welcome(pc, ports):
    """The first run, right after installing."""
    models, lms = find_models(pc, ports)
    if models:
        show_models(models, running_pairs(lms))
    if not interactive():
        steps("Next steps", [TIP_SETUP if models else TIP_ALL, TIP_GUIDE])
        return
    if not models:
        if yes("\nNo models yet. Set everything up now? You'll see the sizes before anything is downloaded."):
            return do_setup_all(pc, models, lms, "")
        steps("Next steps", [TIP_ALL, TIP_INSTALL, TIP_GUIDE])
        return
    if models and find_opencode() and yes("\nConnect your models to OpenCode and start one?"):
        do_setup(pc, models, lms, "")
    steps("From now on", [("local-ai", "Start your model and show the menu"), TIP_GUIDE])


def power_up(pc, ports):
    """Plain 'local-ai': start the last model, then offer the menu."""
    models, lms = find_models(pc, ports, quiet=True)
    if not models and find_lms() and not lms:
        raise Problem("LM Studio isn't answering.", "Open the LM Studio app, then type local-ai again.", TIP_HEALTH)
    if not models:
        return welcome(pc, ports)
    active = running(lms)
    for x in active:        # OpenCode can load a model with too little room; put that right
        m = next((m for m in models if (m["app"], m["id"]) == (x["app"], x["id"])), None)
        if m and x["context"] and x["context"] < min(MIN_CONTEXT, m["max"]) and not x["busy"]:
            print("%s has too little room for OpenCode" % x["id"])
            m = start_model(m, models, lms, pc, alongside=True)
            sync_apps(m, models, lms, pc)
    if active:
        print("%s Running: %s" % (mark("ok"), ", ".join(x["id"] for x in active)))
    else:
        last = read_state().get("last")
        m = next((m for m in models if [m["app"], m["id"]] == last), None) or pick_model(models, lms, pc)
        if m:
            heading("Starting")
            m = start_model(m, models, lms, pc)
            sync_apps(m, models, lms, pc)
            tell_ready(m)
    if interactive():
        command = ask_menu()
        if command:
            return execute(command, "", pc, ports)
    else:
        steps("Next steps", [TIP_STATUS, TIP_GUIDE])


ACTIONS = {"start": do_start, "stop": do_stop, "clear-memory": do_clear_memory, "delete": do_delete, "llm-setup": do_llm_setup,
           "setup": do_setup, "setup-all": do_setup_all, "ide": do_ide, "tune": do_tune, "enable-background": do_enable_background,
           "disable-background": do_disable_background, "health": do_health, "status": do_status, "test": do_test,
           "open-code-status": do_open_code_status, "open-code-test": do_open_code_test, "list": do_list,
           "recommend": do_recommend, "run": do_run, "image": do_image,
           "setup-images": do_setup_images, "setup-online": do_setup_online, "online-stop": do_online_stop}
TAKES_WORDS = ("ide", "delete", "run", "image", "start", "stop", "llm-setup", "recommend")
WITHOUT_MODELS = ("setup-all", "ide", "delete", "run", "image", "setup-images", "setup-online", "online-stop", "stop", "clear-memory", "llm-setup", "disable-background", "health", "status", "open-code-status")


def find_command(words):
    """Match what was typed to a command. Returns (command, the remaining words)."""
    for n in (3, 2, 1):
        phrase = re.sub(r"open ?code", "open-code", " ".join(words[:n]).lower())
        if len(words) >= n and (phrase in PHRASES or phrase in COMMANDS or phrase in ("version", "autostart", "help")):
            return PHRASES.get(phrase, phrase), words[n:]
        if n == 1 and phrase in ("open-code", "enable", "disable", "background"):
            raise Problem("that command needs another word.", *[
                ("local-ai " + p, COMMANDS[PHRASES[p]][2]) for p in (
                    "open-code status", "open-code test", "enable background", "disable background") if phrase in p])
    typed = re.sub(r"open ?code", "open-code", " ".join(words).lower())
    choices = [n for n in list(COMMANDS) + list(PHRASES) if not n.startswith("-")]
    near = []
    for guess in difflib.get_close_matches(typed, choices, 4, 0.6) or difflib.get_close_matches(words[0].lower(), choices, 4, 0.6):
        name = PHRASES.get(guess, guess)
        if name not in near:
            near.append(name)
    raise Problem("there's no command called '%s'." % " ".join(words), *(["Did you mean:"] if near else []),
                  *[("local-ai " + COMMANDS[n][1].split(" [")[0], COMMANDS[n][2]) for n in near[:2]], TIP_GUIDE)


def execute(command, rest, pc=None, ports=None):
    if command == "version":
        print("local-ai " + VERSION)
        return steps("What's new", ["- " + x for x in WHATS_NEW])
    if command == "guide" or (command == "help" and not rest):
        return do_guide()
    if command == "help":
        name = find_command(rest.split())[0]
        return do_help(name if name in COMMANDS else "guide")
    if rest and command not in TAKES_WORDS:
        raise Problem("this command doesn't take extra words: " + rest,
                      ("local-ai help " + command, "See how to use it"))
    if command not in ONLY_LOOKS:
        get_permission()
    if command == "install":
        return install()
    if command == "uninstall":
        return uninstall()
    if command == "update":
        return update()
    if command == "menu":
        if not interactive():
            return do_guide()
        command = ask_menu()
        if not command:
            return cancelled()
        return execute(command, rest, pc, ports)
    pc = pc or look_at_computer(quiet=command not in ("list", "recommend", "setup-all"))
    if command == "autostart":
        return autostart(pc, ports)
    if command in ("list", "setup"):
        models, lms = find_models(pc, ports)
    else:
        models, lms = find_models(pc, ports, quiet=True)
    if not models and command not in WITHOUT_MODELS:
        raise Problem("no models found.", TIP_ALL, TIP_INSTALL)
    ACTIONS[command](pc, models, lms, rest)


OPTION_NAMES = [name.split()[0] for name in OPTIONS] + list(PICTURE_OPTIONS)


def main():
    args, words, ports = sys.argv[1:], [], dict(OTHER_PORTS)
    while args:
        a = args.pop(0)
        if a in ("--port", "--runner"):
            value = args.pop(0).lower() if args else ""
            if a == "--runner":
                OPTS[a] = re.sub(r"[^a-z]", "", value)
            elif not value.isdigit() or not 0 < int(value) < 65536:
                raise Problem("--port needs a number, such as --port 9000")
            elif int(value) not in (LMS_PORT, OLLAMA_PORT, LLAMA_PORT):
                ports[int(value)] = "your choice"
        elif a in PICTURE_OPTIONS or a == "--style":
            if not args or args[0].startswith("--"):
                raise Problem("%s needs a value." % a, ("local-ai help image", "See the choices"))
            OPTS["--type" if a == "--style" else a] = args.pop(0)
        elif a in OPTIONS:
            OPTS[a] = True
        elif a.startswith("-") and a not in PHRASES:
            near = difflib.get_close_matches(a, OPTION_NAMES, 1)
            raise Problem("there's no option called %s." % a, *(["Did you mean %s?" % near[0]] if near else []), TIP_GUIDE)
        else:
            words.append(a)
    if words:
        command, rest = find_command(words)
        return execute(command, " ".join(rest), None, ports)
    if is_installed() and os.path.realpath(__file__) == os.path.realpath(script_path()):
        return power_up(look_at_computer(quiet=True), ports)
    get_permission()
    install()
    print()
    welcome(look_at_computer(), ports)


if __name__ == "__main__":
    if sys.argv[1:2] == ["autostart"] or sys.stdout is None or sys.stderr is None:     # no window to write to
        os.makedirs(DATA_DIR, exist_ok=True)
        sys.stdout = sys.stderr = open(os.path.join(DATA_DIR, "background.log"), "w", encoding="utf-8")
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")  # older Windows terminals can't show every character
    try:
        main()
    except Problem as problem:
        show_problem(problem)
        sys.exit(1)
    except (KeyboardInterrupt, EOFError):
        print("\nStopped at your request.")
        sys.exit(130)
    except OSError as error:
        print("\n%s A file couldn't be read or saved: %s" % (mark("fail"), error))
        steps("What to do", ["Check that the disk isn't full and that you can change files in your home folder."])
        sys.exit(1)
