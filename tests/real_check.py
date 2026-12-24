"""Use every command for real, with llama.cpp and a tiny model. Made for GitHub's test machines.

It installs the local-ai command for the current user, so don't run it on your own computer.
Usage:  python tests/real_check.py FOLDER_WITH_LLAMA_CPP MODEL.gguf
"""
import glob
import os
import subprocess
import sys
import time

if not os.environ.get("CI"):
    sys.exit("This is only meant for automatic test machines.")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME, WINDOWS, MAC = os.path.expanduser("~"), os.name == "nt", sys.platform == "darwin"
program = glob.glob(os.path.join(sys.argv[1], "**", "llama-server" + (".exe" if WINDOWS else "")), recursive=True)[0]
os.environ["PATH"] = os.path.dirname(os.path.abspath(program)) + os.pathsep + os.environ["PATH"]
LAUNCHER = (os.path.join(os.environ["LOCALAPPDATA"], "local-ai", "local-ai.cmd") if WINDOWS
            else os.path.join(HOME, ".local", "bin", "local-ai"))


def run(command, expect=(), code=0):
    print("\n$ %s" % command, flush=True)
    r = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       timeout=900, encoding="utf-8", errors="replace")
    print(r.stdout, "(exit %d)" % r.returncode, flush=True)
    if r.returncode != code or any(x not in r.stdout for x in expect):
        log = os.path.join(HOME, ".config", "local-ai", "llama.log")
        if os.path.exists(log):
            with open(log, encoding="utf-8", errors="replace") as f:
                print("llama.cpp log:\n" + f.read()[-3000:])
        sys.exit("FAILED: expected exit %d and %s" % (code, list(expect)))
    return r.stdout


def ai(*words, **more):
    return run([LAUNCHER] + list(words), **more)


run([sys.executable, os.path.join(ROOT, "setup-local-ai.py"), "--yes"], ["The local-ai command is installed"])

# Does a new Terminal window find the command?
if WINDOWS:
    run(["powershell", "-NoProfile", "-Command",
         "$env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + "
         "[Environment]::GetEnvironmentVariable('Path','User'); local-ai --version"], ["local-ai 1."])
else:
    run([os.environ.get("SHELL") or "/bin/bash", "-ic" if not MAC else "-ilc", "local-ai --version"], ["local-ai 1."])

ai("guide", expect=["LOCAL AI GUIDE"])
ai("llm-setup", os.path.abspath(sys.argv[2]), expect=["Ready:"])
ai("status", expect=["Qwen3", "running and ready"])
ai("test", expect=["Answer", "Speed"])
ai("setup", "open-code", expect=["Settings: updated"])
ai("open-code", "status", expect=["1 of 1 connected"])
ai("health", expect=["Computer"])
ai("stop", expect=["All models are stopped"])
ai("start", expect=["Ready:"])
ai("clear-memory", expect=["1 model unloaded"])

# Start at login: run exactly what the system would run.
ai("enable", "background", expect=["Background start is on"])
if WINDOWS:
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
        entry = winreg.QueryValueEx(key, "local-ai")[0]
    print(entry)
    subprocess.Popen(entry)
elif MAC:
    entry = os.path.join(HOME, "Library", "LaunchAgents", "local-ai.start.plist")
    run(["plutil", "-lint", entry])
    run(["launchctl", "bootstrap", "gui/%d" % os.getuid(), entry])
else:
    with open(os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config"),
                           "autostart", "local-ai.desktop"), encoding="utf-8") as f:
        entry = next(x for x in f.read().splitlines() if x.startswith("Exec="))[5:]
    subprocess.run(["env", "-i", "HOME=" + HOME, "PATH=" + os.environ["PATH"], "sh", "-c", entry], check=True)
log = os.path.join(HOME, ".config", "local-ai", "background.log")
for _ in range(90):
    time.sleep(2)
    if os.path.exists(log) and "Ready:" in open(log, encoding="utf-8").read():
        break
print(open(log, encoding="utf-8").read())
time.sleep(5)       # the model must stay on after the start-up program has ended
ai("status", expect=["Qwen3", "running and ready"])
ai("disable", "background", expect=["Background start is off"])
ai("stop", "all", expect=["All models are stopped"])
ai("uninstall", "--yes", expect=["Removed the local-ai command"])
print("\nEVERYTHING WORKED")
