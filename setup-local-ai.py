#!/usr/bin/env python3
"""local-ai: set up AI models on your own computer and use them in OpenCode.

Works on Linux, macOS and Windows. Needs Python 3.8 or newer, nothing else.

First time only (this installs the "local-ai" command):
  Linux / macOS:   python3 setup-local-ai.py
  Windows:         py setup-local-ai.py

After that, just type:  local-ai
To see every command:   local-ai guide
"""
import ctypes
import difflib
import glob
import http.client
import json
import math
import os
import platform
import plistlib
import re
import shlex
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

VERSION = "1.1.0"
WHATS_NEW = ["local-ai update gets the newest version", "Clearer messages that suggest what to do next",
             "Easier to read health, status and guide"]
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
    "clear-memory": ("Every day", "clear-memory", "Stop every model and give the memory back",
                     "Unloads all models from LM Studio, Ollama and llama.cpp, and stops the model servers it can.\n"
                     "Your downloaded model files are kept."),
    "llm-setup": ("Set up", "llm-setup [FILE]", "Install a model file you downloaded (.gguf)",
                  "  local-ai llm-setup                          choose from the files it finds, or paste a path\n"
                  '  local-ai llm-setup "/path/to/model.gguf"    use this exact file\n'
                  "It checks the file, installs it in LM Studio, Ollama or llama.cpp, picks good settings and\n"
                  "starts it. Your original file stays where it is.\n"
                  "To choose the app yourself, add --runner lmstudio, --runner ollama or --runner llamacpp"),
    "setup": ("Set up", "setup open-code", "Connect your models to OpenCode with good settings",
              "Backs up your OpenCode settings, adds your models, turns on approval prompts if you have none,\n"
              "and starts a model. Settings you already have are kept. Run it again after adding a model."),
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
               "This is the only local-ai command that goes online. It never checks for updates by itself."),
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
}
# Other ways to type a command. The longest match wins.
PHRASES = {
    "setup open-code": "setup", "open-code setup": "setup", "enable background": "enable-background",
    "disable background": "disable-background", "background enable": "enable-background",
    "background disable": "disable-background", "clear memory": "clear-memory", "llm setup": "llm-setup",
    "setup llm": "llm-setup", "open-code test": "open-code-test", "open-code status": "open-code-status", "upgrade": "update", "stats": "status",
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


def colours_work():
    """True in a real Terminal window that can show colours."""
    try:
        if not sys.stdout.isatty() or os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
            return False
        if os.name == "nt":     # switch colours on in Windows' own Terminal
            console, mode = ctypes.windll.kernel32, ctypes.c_ulong()
            handle = console.GetStdHandle(-11)
            return bool(console.GetConsoleMode(handle, ctypes.byref(mode))
                        and console.SetConsoleMode(handle, mode.value | 4))
        return True
    except (AttributeError, OSError, ValueError):
        return False


def paint(text, colour):
    return "\033[%sm%s\033[0m" % (COLOURS[colour], text) if colours_work() else text


def mark(state):
    fancy, simple, colour = MARKS[state]
    try:
        fancy.encode(getattr(sys.stdout, "encoding", None) or "ascii")
    except (UnicodeError, LookupError):
        fancy = simple          # older Terminals can't show every character
    return paint(fancy, colour)


def heading(text):
    print("\n" + paint(text, "bold"))


def done(text):
    print("\n%s %s" % (mark("ok"), paint(text, "bold")))


def note(text):
    print("  %s %s" % (mark("warn"), text))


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
TIP_INSTALL = ("local-ai llm-setup", "Install a model file you downloaded")
TIP_HEALTH = ("local-ai health", "Find out what's wrong")
TIP_GUIDE = ("local-ai guide", "See every command")
TIP_STATUS = ("local-ai status", "See what's running")
TIP_TEST = ("local-ai test", "Check that the model answers")
TIP_CLOSE = "Close other apps to free some memory, then try again."


# ---------- helpers ----------

def run(cmd, timeout=60):
    """Run a program. Returns (worked, normal output, all output)."""
    extra = {"creationflags": 0x08000000} if SYSTEM == "Windows" else {}  # no pop-up window
    try:
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=timeout, encoding="utf-8", errors="replace", **extra)
        return r.returncode == 0, r.stdout, (r.stdout + r.stderr).replace("\r", "\n").strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, "", str(e)


def get_json(url, body=None, timeout=5):
    """Talk to a server on this computer, ignoring any proxy. Returns None if it doesn't answer."""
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
        with socket.create_connection((address, port), timeout=2):
            return True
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
    say = (lambda *a: None) if quiet else print
    if not quiet:
        heading("Looking for models")
    models, lms = [], find_lms()
    if lms:
        try:
            try:
                found = lmstudio_models(lms)
            except Problem:         # it may be asleep, such as right after the computer starts
                run([lms, "daemon", "up"], 90)
                time.sleep(2)
                found = lmstudio_models(lms)
            say("  LM Studio:  %d found" % len(found))
            models += found
        except Problem as e:
            print("  LM Studio:  " + str(e))
            lms = None
    else:
        say("  LM Studio:  not installed, or never opened")
    found = ollama_models()
    if found is not None:
        say("  Ollama:     %d found" % len(found))
        models += found
    elif shutil.which("ollama"):
        say("  Ollama:     installed but not running. Open it, then run this again to include its models")
    else:
        say("  Ollama:     not installed")
    models += llama_models()
    found = other_models(ports)
    for port in sorted({m["port"] for m in found}):
        say("  Port %-6d %d found (%s?)" % (port, sum(m["port"] == port for m in found), ports[port]))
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
        notes = ["%.1f GB" % (m["size"] / GB) if m["size"] else "size unknown", app_name(m), good_at(m)]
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
        return "--yes" not in OPTS and sys.stdin.isatty() and sys.stdout.isatty()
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
        print("  Starting LM Studio...", flush=True)
        command = [lms, "server", "start", "--port", str(LMS_PORT), "--bind", "127.0.0.1"]
        details = run(command, 120)[2]
        if not wait_for(lmstudio_on, 15):
            run([lms, "daemon", "up"], 60)
            details = run(command, 120)[2]
            if not wait_for(lmstudio_on, 30):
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
        print("  Starting Ollama...", flush=True)
        spawn([program, "serve"], "ollama.log")
        if not wait_for(lambda: get_json(server_url(OLLAMA_PORT) + "/api/tags") is not None, 40):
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
        if m["app"] == "lmstudio":
            details = run([lms, "load", m["id"], "--parallel", "1", "--identifier", m["id"], "-y", "-c", str(size)]
                          + gpu_option(m, pc), 900)[2]
            done = any(x["app"] == "lmstudio" and x["handle"] == m["id"] for x in running(lms))
        elif m["app"] == "ollama":
            reply = get_json(server_url(OLLAMA_PORT) + "/api/generate", {"model": m["id"], "keep_alive": -1}, 900)
            done = reply is not None and "error" not in reply
            size = next((x["context"] for x in running(None) if x["app"] == "ollama" and x["id"] == m["id"]), None) or size
        else:
            done, details = start_llama_server(m, pc, size)
        if done:
            if size < context:
                note("There was only room for %s tokens, so keep chats short. To try for more later,\n"
                     "    close other apps, run local-ai tune, then local-ai start" % format(size, ","))
            return size
        if m["app"] == "ollama":
            break
    raise Problem("the model didn't load." + ("\n  Details: " + details[-300:] if details else ""), TIP_CLOSE,
                  ("local-ai recommend", "See which model suits this computer"))


def start_llama_server(m, pc, context):
    program = shutil.which("llama-server")
    if not program:
        raise Problem("llama.cpp's llama-server program wasn't found. See https://github.com/ggml-org/llama.cpp")
    path = (read_state().get("files") or {}).get(m["id"], {}).get("path", "")
    if not os.path.isfile(path):
        raise Problem("the model file is missing: %s" % path, "Put the file back, or install it again.", TIP_INSTALL)
    if get_json(server_url(LLAMA_PORT) + "/v1/models", timeout=2) is not None:
        raise Problem("another program is already using port %d." % LLAMA_PORT, "Close that program, then try again.")
    pid = spawn([program, "-m", path, "--alias", m["id"], "--host", "127.0.0.1", "--port", str(LLAMA_PORT),
                 "-c", str(context), "-ngl", "999" if on_card(m, pc) else "0", "--parallel", "1", "--jinja"], "llama.log")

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
            print("  Stopping %s..." % x["id"], flush=True)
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
    print("  Loading %s. This can take a few minutes..." % m["id"], flush=True)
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
                      "Choose a chat model instead. Picture models need a different app, such as ComfyUI.")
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
            get_json(server_url(OLLAMA_PORT) + "/api/tags")), ("llamacpp", shutil.which("llama-server"))) if there]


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
                print("  Copying the file. This can take a few minutes...", flush=True)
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
        print("  Copying the file into Ollama. This can take a few minutes...", flush=True)
        with tempfile.TemporaryDirectory() as folder:
            recipe = os.path.join(folder, "Modelfile")
            with open(recipe, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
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
    background(False)
    windows_path(False) if SYSTEM == "Windows" else unix_path(False)
    os.remove(script_path())
    if SYSTEM != "Windows":
        os.remove(launcher_path())
    done("Removed the local-ai command")
    print("  Your models, apps and OpenCode settings are still there.")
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
        sync_opencode(start_model(m, models, lms, pc), lms, pc)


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
            sync_opencode(start_model(m, models, lms, pc), lms, pc)
            print("Ready: " + m["id"])
            return
        except Problem as problem:
            print("Attempt %d: %s" % (attempt + 1, problem), flush=True)
            if attempt < 4:
                time.sleep(20)
    sys.exit(1)


# ---------- 7. commands ----------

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
    sync_opencode(m, lms, pc)
    tell_ready(m)


def stop_items(items, lms):
    for x in items:
        if x["busy"]:
            print("  Note: %s was still answering. Its answer is cut off." % x["id"])
        unload(x, lms)
        print("  Stopped " + x["id"])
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


def do_clear_memory(pc, models, lms, words):
    active = running(lms)
    sizes = {(m["app"], m["id"]): m["size"] for m in models}
    print()
    stop_items(active, lms)
    freed = sum(sizes.get((x["app"], x["id"]), 0) for x in active)
    done("Memory cleared: %s" % ("%d model%s unloaded, about %.1f GB given back" % (
        len(active), "" if len(active) == 1 else "s", freed / GB) if active else "no models were loaded"))
    others = sorted({"port %d" % m["port"] for m in models if m["app"] not in MANAGED})
    if others:
        print("Models in other apps (%s) must be closed in those apps." % ", ".join(others))
    steps("Next steps", [("local-ai start", "Start a model again")])


def do_llm_setup(pc, models, lms, words):
    apps = installed_apps(lms)
    if "--runner" in OPTS and OPTS["--runner"] not in MANAGED:
        raise Problem("--runner must be one of: " + ", ".join(MANAGED))
    if not apps:
        raise Problem("you need an app that runs models first.",
                      "Install one of these, open it once, then try again:",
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
        print("  Looking in Downloads, Desktop, Documents and this folder...", flush=True)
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
        note("This name belongs to a model that makes pictures. Here it can only answer in text.")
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
    sync_opencode(m, lms, pc)
    done("Ready: %s is running" % m["id"])
    if interactive() and yes("Test it now?"):
        do_test(pc, models + [m], lms, "")
    steps("Next steps", [TIP_TEST] + ([] if in_opencode(m) else [TIP_SETUP]) + [("local-ai health", "Check everything")])


def do_setup(pc, models, lms, words):
    show_models(models, running_pairs(lms))
    big = "--include-big" in OPTS
    active, last = running_pairs(lms), read_state().get("last")
    chosen = (next((m for m in models if (m["app"], m["id"]) in active), None)
              or next((m for m in models if [m["app"], m["id"]] == last and score(m, "code", pc) is not None), None)
              or best_for(models, "code", pc))

    def edit(settings):
        add_models(settings, models, lms, pc, big)
        add_safety(settings, chosen)
    change_opencode(edit)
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
    sync_opencode(chosen, lms, pc)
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


def current_model(models, lms):
    active, last = running_pairs(lms), read_state().get("last")
    mine = [m for m in models if (m["app"], m["id"]) in active] or [m for m in models if m["app"] not in MANAGED]
    if not mine:
        raise Problem("no model is running.", TIP_START)
    if any(x["busy"] for x in running(lms)):
        raise Problem("the model is busy answering something, probably in OpenCode.", "Try again when it has finished.",
                      TIP_STATUS)
    return next((m for m in mine if [m["app"], m["id"]] == last), mine[0])


def do_test(pc, models, lms, words):
    m = current_model(models, lms)
    heading("Testing " + m["id"])
    print("  This can take a few minutes...", flush=True)

    def chat(text, **more):
        begin = time.time()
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
    if answer and works:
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
        return [TIP_INSTALL]
    if not active:
        return [TIP_START]
    here = [m for m in models if (m["app"], m["id"]) in [(x["app"], x["id"]) for x in active]]
    if here and not in_opencode(here[0]):
        return [TIP_TEST, TIP_SETUP]
    rows = [("local-ai stop", "Stop the model when you finish")]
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
        line("fail", "Any app", "no app to run models", "install LM Studio from https://lmstudio.ai")
    for port in sorted({m["port"] for m in models if m["app"] not in MANAGED}):
        line("ok", "Port %d" % port, "another model app is running")


def check_models(models, lms, active):
    heading("Models")
    if not models:
        line("fail", "Installed", "none found", "local-ai llm-setup")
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
    steps("First time", [("1. local-ai llm-setup", "Install a model file you downloaded"),
                         ("2. local-ai setup open-code", "Connect it to OpenCode"),
                         ("3. local-ai health", "Check that everything works")])
    print("\n  After that, just type local-ai. It starts your last model and shows a menu.")
    show_commands()
    steps("I want to...", [
        ("local-ai start code", "Use my best model for writing code"),
        ('local-ai start "explain this screenshot"', "Describe the job and let it choose"),
        ("local-ai start 2 --alongside", "Run a second model at the same time"),
        ('local-ai llm-setup "/path/to/model.gguf"', "Install one exact file"),
        ("local-ai stop all", "Stop everything")])
    steps("Jobs for start and recommend", [(name, meaning) for name, (meaning, _) in JOBS.items()])
    steps("Options", list(OPTIONS.items()))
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
    print("Checking for a newer version...", flush=True)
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
        steps("Next steps", [TIP_SETUP if models else TIP_INSTALL, TIP_GUIDE])
        return
    if not models:
        if not installed_apps(lms):
            steps("Next steps", ["1. Install an app that runs models. LM Studio is the easiest: https://lmstudio.ai",
                                 "2. Open it once.", "3. Type: local-ai llm-setup"])
            return
        if yes("\nNo models yet. Set up a model file you downloaded?"):
            do_llm_setup(pc, models, lms, "")
            models, lms = find_models(pc, ports, quiet=True)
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
            sync_opencode(start_model(m, models, lms, pc, alongside=True), lms, pc)
    if active:
        print("%s Running: %s" % (mark("ok"), ", ".join(x["id"] for x in active)))
    else:
        last = read_state().get("last")
        m = next((m for m in models if [m["app"], m["id"]] == last), None) or pick_model(models, lms, pc)
        if m:
            heading("Starting")
            m = start_model(m, models, lms, pc)
            sync_opencode(m, lms, pc)
            tell_ready(m)
    if interactive():
        command = ask_menu()
        if command:
            return execute(command, "", pc, ports)
    else:
        steps("Next steps", [TIP_STATUS, TIP_GUIDE])


ACTIONS = {"start": do_start, "stop": do_stop, "clear-memory": do_clear_memory, "llm-setup": do_llm_setup,
           "setup": do_setup, "tune": do_tune, "enable-background": do_enable_background,
           "disable-background": do_disable_background, "health": do_health, "status": do_status, "test": do_test,
           "open-code-status": do_open_code_status, "open-code-test": do_open_code_test, "list": do_list,
           "recommend": do_recommend}
TAKES_WORDS = ("start", "stop", "llm-setup", "recommend")
WITHOUT_MODELS = ("stop", "clear-memory", "llm-setup", "disable-background", "health", "status", "open-code-status")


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
    pc = pc or look_at_computer(quiet=command not in ("list", "recommend"))
    if command == "autostart":
        return autostart(pc, ports)
    models, lms = find_models(pc, ports, quiet=command not in ("list", "setup"))
    if not models and command not in WITHOUT_MODELS:
        raise Problem("no models found.", "Download a .gguf model file, for example from https://huggingface.co/models",
                      TIP_INSTALL)
    ACTIONS[command](pc, models, lms, rest)


OPTION_NAMES = [name.split()[0] for name in OPTIONS]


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
        text = str(problem)
        print("\n%s %s" % (mark("fail"), paint(text[:1].upper() + text[1:], "bold")))
        steps("What to do", problem.tips)
        sys.exit(1)
    except (KeyboardInterrupt, EOFError):
        print("\nStopped at your request.")
        sys.exit(130)
    except OSError as error:
        print("\n%s A file couldn't be read or saved: %s" % (mark("fail"), error))
        steps("What to do", ["Check that the disk isn't full and that you can change files in your home folder."])
        sys.exit(1)
