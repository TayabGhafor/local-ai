"""Simulated tests: pretend to be Linux, macOS and Windows with fake model apps.

Run with:  python3 tests/test_local_ai.py
"""
import contextlib
import hashlib
import http.server
import importlib.util
import io
import json
import os
import platform
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import types
import unittest
import unittest.mock
import zlib

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "setup-local-ai.py")
GB = 10 ** 9


def lm(key, gb, tools=True, vision=False, longest=131072):
    return {"modelKey": key, "displayName": key.title(), "sizeBytes": int(gb * GB), "trainedForToolUse": tools,
            "vision": vision, "maxContextLength": longest, "path": "x/y/%s.gguf" % key}


CODER, GEMMA, TINY, BIG = (lm("qwen3-coder-30b-a3b", 12, longest=262144), lm("gemma-4-e4b", 5, vision=True),
                           lm("tiny-1b", 1, longest=32768), lm("big-uncensored-70b", 42))
ALL = [BIG, CODER, GEMMA, TINY]     # big=1, gemma=2, coder=3, tiny=4 when sorted by name


def gguf(path, kind="llama", extra=b"", count=0, magic=b"GGUF"):
    def text(s):
        return struct.pack("<Q", len(s)) + s.encode()
    body = (text("general.architecture") + struct.pack("<I", 8) + text(kind)
            + text("tokenizer.ggml.tokens") + struct.pack("<IIQ", 9, 8, 2) + text("a") + text("b")
            + text(kind + ".context_length") + struct.pack("<II", 4, 40960)
            + text("tokenizer.chat_template") + struct.pack("<I", 8) + text("{% if tools %}") + extra)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(magic + struct.pack("<IQQ", 3, 0, 4 + count) + body + b"\0" * 1000)
    return path


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, value):
        data = json.dumps(value).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        s = self.server
        if s.kind == "other":
            return self.send({"object": "list", "data": [
                {"id": "/m/Devstral-Small.gguf", "meta": {"n_ctx": 40000, "size": 3 * GB}}, {"id": "text-embed"}]})
        if s.kind == "web":
            return self.send({"object": "list", "data": "hello"})
        if self.path == "/file":
            start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
            self.send_response(206 if start else 200)
            self.end_headers()
            s.starts.append(start)
            return self.wfile.write(s.file[start:])
        if "/api/ps" in self.path:
            return self.send({"models": [{"name": n, "context_length": s.ollama[n]} for n in s.on]})
        if "/api/tags" in self.path:
            return self.send({"models": [{"name": n, "size": int(5.2 * GB)} for n in s.ollama] + [
                {"name": "nomic-embed:latest", "size": 3e8}, {"name": "big:cloud", "size": 300, "remote_host": "x"}]})
        self.send({"data": []})

    def do_DELETE(self):
        name = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["model"]
        self.server.ollama.pop(name)
        self.server.on.discard(name)
        self.send({})

    def do_POST(self):
        s, q = self.server, json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        name = q["model"]
        if "generate" in self.path:
            (s.on.discard if q.get("keep_alive") == 0 else s.on.add)(name)
            return self.send({"done": True})
        if "create" in self.path:
            s.ollama[name + ":latest" if ":" not in name else name] = q["parameters"]["num_ctx"]
            return self.send({"status": "success"})
        if "chat" in self.path and q.get("stream"):
            self.send_response(200)
            self.end_headers()
            s.chats.append(q["messages"])
            for part in ({"reasoning_content": "hmm"}, {"content": "Hel"}, {"content": "lo\x1b[31m!"}):
                self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": part}]}).encode() + b"\n\n")
            return self.wfile.write(b'data: {"choices": [], "usage": {"completion_tokens": 3}}\n\ndata: [DONE]\n\n')
        if "chat" in self.path:
            calls = [{"function": {"name": "list_files"}}] if q.get("tools") else []
            return self.send({"choices": [{"message": {"content": "hi there", "tool_calls": calls}}],
                              "usage": {"completion_tokens": 5}})
        self.send({"capabilities": ["embedding"]} if "embed" in name else
                  {"capabilities": ["completion", "tools"], "model_info": {"qwen3.context_length": 40960}})


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class World:
    """A pretend computer."""

    def __init__(self, test, system="Linux", ram=32, machine="x86_64", vram=0, models=ALL, loaded=(), busy=(),
                 ollama=None, other=None, config=None, name="opencode.json", version="2.4.3", exposed=False,
                 only16=False, fail=(), free=None, apps=()):
        self.test, self.system, self.models = test, system, list(models) if models is not None else None
        self.loaded = [{"type": "llm", "identifier": k, "modelKey": k, "contextLength": 32768,
                        "status": "generating" if k in busy else "idle"} for k in loaded]
        self.only16, self.fail, self.version, self.exposed = only16, fail, version, exposed
        self.ram, self.vram, self.machine, self.commands, self.apps = ram, vram, machine, [], apps
        self.home = tempfile.mkdtemp()
        test.addCleanup(shutil.rmtree, self.home, True)
        real = platform.system, platform.machine
        platform.system, platform.machine = lambda: system, lambda: machine
        try:
            spec = importlib.util.spec_from_file_location("local_ai", SCRIPT)
            self.m = m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
        finally:
            platform.system, platform.machine = real
        m.platform = types.SimpleNamespace(system=lambda: system, machine=lambda: machine, release=lambda: "1",
                                           processor=lambda: "", mac_ver=lambda: ("26.0",))
        m.HOME, m.DATA_DIR = self.home, os.path.join(self.home, "data")
        m.CONFIG_DIR = os.path.join(self.home, "opencode")
        m.IMAGE_DIR = os.path.join(self.home, "images")
        m.INSTALL_DIR, m.MODEL_DIR, m.LLAMA_DIR = [os.path.join(self.home, *x) for x in (["app"], ["app", "models"], ["app", "llama.cpp"])]
        m.CONTINUE_DIR, m.PROGRAM_DIRS = os.path.join(self.home, ".continue"), ()
        self.settings_file = os.path.join(m.CONFIG_DIR, name)
        m.LMS_PORT, m.OLLAMA_PORT, m.LLAMA_PORT, other_port = [free_port() for _ in range(4)]
        self.other_port, m.OTHER_PORTS = other_port, {other_port: "llama.cpp"}
        m.run, m.free_memory = self.run_program, lambda: free
        m.total_memory = lambda: ram * 2 ** 30
        m.find_lms = lambda: "LMS" if models is not None else None
        m.shutil = types.SimpleNamespace(**dict(vars(shutil)))
        m.shutil.which = lambda n: SCRIPT if (n == "opencode" and version) or n in apps else None
        m.background_on = lambda: False
        m.is_installed = lambda: True
        self.server = self.serve(m.LMS_PORT) if loaded else None
        self.ollama = self.serve(m.OLLAMA_PORT, ollama=ollama) if ollama else None
        if other:
            self.serve(other_port, kind=other)
        if config is not None:
            os.makedirs(m.CONFIG_DIR)
            with open(self.settings_file, "w", encoding="utf-8") as f:
                f.write(config if isinstance(config, str) else json.dumps(config))

    def serve(self, port, host="127.0.0.1", kind="", ollama=None):
        server = http.server.ThreadingHTTPServer((host, port), Handler)
        server.kind, server.on, server.ollama = kind, set(), dict(ollama or {})
        server.chats, server.starts, server.file = [], [], b""
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.test.addCleanup(server.server_close)
        self.test.addCleanup(server.shutdown)
        return server

    def run_program(self, cmd, timeout=60):
        text = " ".join(cmd)
        self.commands.append(text)

        def ok(t=""):
            return True, t, t
        bad = (False, "", "not found")
        if cmd[0] == "LMS":
            verb = cmd[1]
            if verb == "ls":
                return ok(json.dumps(self.models))
            if verb == "ps":
                return ok(json.dumps(self.loaded))
            if verb == "server":
                if "stop" in cmd:
                    if self.server:
                        self.server.shutdown()
                        self.server.server_close()
                        self.server = None
                elif not self.server:
                    self.server = self.serve(self.m.LMS_PORT, "0.0.0.0" if self.exposed else "127.0.0.1")
                return ok()
            if verb == "import":
                self.models.append(lm(os.path.basename(cmd[2])[:-5], 1))
                return ok()
            if verb == "unload":
                self.loaded = [x for x in self.loaded if x["identifier"] != cmd[2]]
                return ok()
            size = int(cmd[cmd.index("-c") + 1])
            if "--estimate-only" in cmd:
                m = next(x for x in self.models if x["modelKey"] == cmd[2])
                return ok("Estimated Total Memory: %.2f GiB" % ((m["sizeBytes"] + size * 1e5) / 2 ** 30))
            if cmd[2] in self.fail or (self.only16 and size > 16384):
                return False, "", "out of memory"
            self.loaded.append({"type": "llm", "identifier": cmd[2], "modelKey": cmd[2], "contextLength": size,
                                "status": "idle"})
            return ok()
        if cmd[1].endswith("install-extension"):
            home = {"code": ".vscode", "cursor": ".cursor"}[os.path.basename(cmd[0]).split(".")[0]]
            if home in self.fail:
                return False, "", "noise\ngetaddrinfo ENOTFOUND"
            self.add_ons(home, ["other.thing"] + ([cmd[2]] if cmd[1] == "--install-extension" else []))
            return ok()
        if "--version" in cmd:
            return ok(self.version)
        if "nvidia-smi" in text and self.vram:
            return ok("NVIDIA RTX, %d\n" % (self.vram * 1024))
        if "hw.optional.arm64" in text and self.machine == "arm64":
            return ok("1\n")
        if "qwMemorySize" in text:
            return ok("Radeon iGPU|536870912\r\n")
        return bad

    def __call__(self, *args, answers=None):
        """Run a command. Returns (what it printed, the problem or None)."""
        waiting, out, problem = list(answers or []), io.StringIO(), None
        self.m.interactive = lambda: answers is not None
        self.m.input = lambda question="": waiting.pop(0) if waiting else ""
        self.m.OPTS.clear()
        self.m.FIXES.clear()
        self.m.COUNTS.update(ok=0, warn=0, fail=0, off=0)
        old, sys.argv = sys.argv, ["local-ai"] + list(args)
        try:
            with contextlib.redirect_stdout(out):
                self.m.main()
        except self.m.Problem as e:
            problem = str(e)
            self.tips = " | ".join(x if isinstance(x, str) else " ".join(x) for x in e.tips)
        except SystemExit as e:
            problem = "exit %s" % e.code
        finally:
            sys.argv = old
        return out.getvalue(), problem

    def add_ons(self, home, names):
        path = os.path.join(self.home, home, "extensions", "extensions.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump([{"identifier": {"id": n.lower()}} for n in names], f)

    @property
    def running(self):
        return [x["modelKey"] for x in self.loaded]

    @property
    def settings(self):
        with open(self.settings_file, encoding="utf-8") as f:
            return json.load(f)

    @property
    def backups(self):
        return [f for f in os.listdir(self.m.CONFIG_DIR) if "backup" in f] if os.path.isdir(self.m.CONFIG_DIR) else []

    @property
    def loads(self):
        return [c for c in self.commands if c.startswith("LMS load") and "--estimate" not in c]


class Setup(unittest.TestCase):
    def test_mac_with_two_apps(self):
        w = World(self, "Darwin", machine="arm64", ollama={"qwen3:8b": 40960})
        out, problem = w("setup", "open-code")
        self.assertIsNone(problem)
        providers = w.settings["providers"]
        self.assertEqual(list(providers["ollama"]["models"]), ["qwen3:8b"])     # no embedding or cloud models
        self.assertTrue(providers["lmstudio"]["models"]["big-uncensored-70b"]["disabled"])
        self.assertIn("--gpu max", w.loads[0])
        self.assertEqual(w.settings["permissions"][0]["effect"], "ask")

    def test_phrases(self):
        for words in (["setup", "open-code"], ["setup", "opencode"], ["setup", "open", "code"], ["OpenCode", "setup"]):
            self.assertIsNone(World(self)(*words, "--no-start")[1], words)

    def test_windows_settings_kept(self):
        config = '{ // mine\n "model": "x/y", "permission": {"bash": "allow"},\n "providers": {},\n}'
        w = World(self, "Windows", machine="AMD64", vram=24, config=config, name="opencode.jsonc")
        out, problem = w("setup", "open-code")
        self.assertIsNone(problem)
        self.assertEqual((w.settings["model"], w.settings["permission"]), ("x/y", {"bash": "allow"}))
        self.assertNotIn("permissions", w.settings)
        with open(os.path.join(w.m.CONFIG_DIR, w.backups[0]), encoding="utf-8") as f:
            self.assertEqual(f.read(), config)
        self.assertIn("--gpu max", w.loads[0])

    def test_second_run_changes_nothing(self):
        w = World(self)
        w("setup", "open-code")
        before = w.settings
        out, _ = w("setup", "open-code")
        self.assertIn("already up to date", out)
        self.assertEqual((w.settings, w.backups, len(w.loads)), (before, [], 1))

    def test_problems_are_explained(self):
        for config in ('{"a": oops}', "[1]", {"providers": 5}):
            w = World(self, config=config)
            self.assertIn("left", w("setup", "open-code")[1])
            self.assertEqual(w.backups, [])
        self.assertIn("version 1", World(self, version="1.2.3")("setup", "open-code")[1])
        self.assertIn("no models found", World(self, models=[])("setup", "open-code")[1])

    def test_other_apps(self):
        w = World(self, other="other")
        w("setup", "open-code", "--no-start")
        provider = w.settings["providers"]["local-%d" % w.other_port]
        self.assertEqual(list(provider["models"]), ["/m/Devstral-Small.gguf"])
        self.assertEqual(provider["models"]["/m/Devstral-Small.gguf"]["limit"]["context"], 40000)
        self.assertNotIn("Port", World(self, other="web")("list")[0])

    def test_tune(self):
        w = World(self, config={"providers": {"lmstudio": {"models": {"tiny-1b": {
            "name": "Mine", "limit": {"context": 999, "output": 9}}}}}})
        self.assertIsNone(w("tune")[1])
        models = w.settings["providers"]["lmstudio"]["models"]
        self.assertEqual((models["tiny-1b"]["name"], models["tiny-1b"]["limit"]["context"]), ("Mine", 32768))
        self.assertEqual(models["qwen3-coder-30b-a3b"]["body"]["top_p"], 0.8)


class StartAndStop(unittest.TestCase):
    def test_choosing(self):
        for words, expected in (("code", "qwen3-coder"), ("fix the bug in my login function", "qwen3-coder"),
                                ("explain this screenshot of code", "gemma"), ("find xss", "qwen3-coder"),
                                ("2", "gemma"), ("GEMMA", "gemma")):
            w = World(self, loaded=["tiny-1b"])
            self.assertIsNone(w("start", words)[1], words)
            self.assertEqual(len(w.running), 1)
            self.assertTrue(w.running[0].startswith(expected), words)

    def test_unclear_choices(self):
        w = World(self)
        for words, reason in (("banana bread", "couldn't match"), ("70b", "too big"), ("b", "more than one"),
                              ("99", "no model number")):
            self.assertIn(reason, w("start", words)[1])
        self.assertEqual(w.loads, [])
        self.assertIn("none of your models", World(self, models=[CODER])("start", "images")[1])

    def test_picker(self):
        w = World(self)
        self.assertIn("Nothing was changed", w("start", answers=["q"])[0])
        w("start", answers=["4"])
        self.assertEqual(w.running, ["tiny-1b"])
        w("start", answers=[""])        # Enter picks the recommended one
        self.assertEqual(w.running, ["qwen3-coder-30b-a3b"])

    def test_alongside(self):
        w = World(self, loaded=["tiny-1b"])
        self.assertIsNone(w("start", "gemma", "--alongside")[1])
        self.assertEqual(sorted(w.running), ["gemma-4-e4b", "tiny-1b"])
        self.assertIn("enough memory", w("start", "coder", "--alongside")[1])
        self.assertEqual(len(w.running), 2)

    def test_stop(self):
        both = ["gemma-4-e4b", "tiny-1b"]
        w = World(self, loaded=both)
        self.assertIn("several models", w("stop")[1])
        w("stop", answers=[""])
        self.assertEqual(w.running, both)
        self.assertIn("Still running: gemma-4-e4b", w("stop", answers=["2"])[0])
        self.assertIsNotNone(w.server)
        w("stop")
        self.assertEqual((w.running, w.server), ([], None))
        for args, answers in ((["stop"], ["all"]), (["stop", "all"], None), (["clear-memory"], None)):
            w = World(self, loaded=both)
            self.assertIsNone(w(*args, answers=answers)[1])
            self.assertEqual(w.running, [])
        w = World(self, loaded=both)
        w("stop", "gemma")
        self.assertEqual(w.running, ["tiny-1b"])
        self.assertIn("no running model", w("stop", "banana")[1])

    def test_failures_bring_the_old_model_back(self):
        for extra in ({"fail": ["qwen3-coder-30b-a3b"]}, {"free": 4 * GB}):
            w = World(self, loaded=["tiny-1b"], **extra)
            self.assertIn("running again", w("start", "coder")[1])
            self.assertEqual(w.running, ["tiny-1b"])

    def test_busy_model_is_not_interrupted(self):
        w = World(self, loaded=["gemma-4-e4b"], busy=["gemma-4-e4b"])
        self.assertIn("still answering", w("start", "tiny")[1])
        self.assertIn("busy", w("test")[1])
        self.assertEqual(w.running, ["gemma-4-e4b"])

    def test_too_little_room_is_fixed(self):
        w = World(self, loaded=["tiny-1b"])
        w.loaded[0]["contextLength"] = 8192
        self.assertIn("too small for OpenCode", w("health")[0])
        w("start", "tiny")
        self.assertEqual([x["contextLength"] for x in w.loaded], [32768])

        # The same, found by plain "local-ai", with another model running
        w = World(self, loaded=["tiny-1b", "gemma-4-e4b"])
        w("setup", "open-code")
        self.assertEqual(len(w.running), 2)     # setting up OpenCode doesn't stop anything
        w.m.script_path = lambda: SCRIPT
        w.loaded[0]["contextLength"] = 8192
        self.assertIsNone(w()[1])
        self.assertEqual([x["contextLength"] for x in w.loaded], [32768, 32768])
        # Too small and busy: explain, and don't save the small size
        w = World(self, models=[TINY])
        w("setup", "open-code")
        w.loaded[0].update(contextLength=8192, status="generating")
        self.assertIn("still answering", w("start")[1])
        limit = w.settings["providers"]["lmstudio"]["models"]["tiny-1b"]["limit"]
        self.assertEqual(limit["context"], 32768)

    def test_network_access_is_refused(self):
        w = World(self, models=[TINY])
        w.m.open_to_network = lambda port: True
        self.assertIn("network", w("start")[1])
        self.assertEqual((w.loads, w.server), ([], None))
        w = World(self, models=[TINY], loaded=["tiny-1b"])
        w.m.open_to_network = lambda port: True
        self.assertIn("network", w("start")[1])
        self.assertIn("other devices", w("health")[0])

    def test_sleeping_lm_studio_is_woken(self):
        for wakes in (True, False):
            w = World(self, models=[TINY])
            w.m.script_path, w.m.time = lambda: SCRIPT, types.SimpleNamespace(**dict(vars(w.m.time), sleep=lambda n: None))
            real, awake = w.run_program, []

            def run(cmd, timeout=60):
                if cmd[:2] == ["LMS", "daemon"]:
                    awake.append(wakes)
                    return True, "", ""
                if cmd[0] == "LMS" and not any(awake):
                    return False, "", "Waking up"
                ok, out, everything = real(cmd, timeout)
                return ok, "Waking up...\n" + out if "ls" in cmd else out, everything
            w.m.run = run
            out, problem = w()
            if wakes:
                self.assertIn("Ready: tiny-1b", out)
            else:
                self.assertIn("isn't answering", problem)
                self.assertIn("installed, but not answering", w("health")[0])

    def test_less_memory_lowers_opencodes_limit(self):
        w = World(self, only16=True, models=[TINY])
        w("setup", "open-code")
        self.assertEqual(w.settings["providers"]["lmstudio"]["models"]["tiny-1b"]["limit"]["context"], 16384)
        w("start")
        self.assertEqual(len(w.loads), 2)       # not reloaded the second time

    def test_ollama(self):
        w = World(self, ollama={"qwen3:8b": 4096}, loaded=["tiny-1b"])
        w("setup", "open-code", "--no-start")
        self.assertIsNone(w("start", "qwen3:8b")[1])
        self.assertEqual((w.running, w.ollama.on), ([], {"qwen3:8b-32k"}))
        self.assertIn("qwen3:8b-32k", w.settings["providers"]["ollama"]["models"])
        self.assertEqual(w.settings["agents"]["title"]["model"], "ollama/qwen3:8b-32k")
        w("clear-memory")
        self.assertEqual(w.ollama.on, set())

    def test_plain_command(self):
        w = World(self, models=[TINY])
        w.m.script_path = lambda: SCRIPT
        self.assertIn("Ready", w()[0])
        self.assertIn("Running: tiny-1b", w()[0])
        self.assertIn("Model apps", w(answers=["17"])[0])

    def test_opencode_untouched_until_set_up(self):
        w = World(self)
        w("start", "tiny")
        self.assertFalse(os.path.exists(w.settings_file))


class Install(unittest.TestCase):
    def test_paths(self):
        w = World(self, models=[TINY])
        path = gguf(os.path.join(w.home, "my models", "new-model.gguf"))
        for typed in (path, '"%s"' % path, "'%s'" % path, " %s " % path) + (
                () if os.name == "nt" else (path.replace(" ", "\\ "), "file://" + path.replace(" ", "%20"))):
            self.assertEqual(os.path.realpath(w.m.clean_path(typed)), os.path.realpath(path), typed)

    def test_whole_setup(self):
        w = World(self, models=[TINY])
        path = gguf(os.path.join(w.home, "my models", "new-model.gguf"))
        out, problem = w("llm-setup", path)
        self.assertIsNone(problem)
        self.assertEqual(w.running, ["new-model"])
        self.assertIn("--hard-link", next(c for c in w.commands if "import" in c))
        self.assertTrue(os.path.exists(path))

    def test_finds_downloads(self):
        w = World(self, models=[TINY])
        gguf(os.path.join(w.home, "Downloads", "sub", "found-me.gguf"))
        gguf(os.path.join(w.home, "Downloads", "tiny-1b.gguf"))             # already installed
        gguf(os.path.join(w.home, "Downloads", "mmproj-x.gguf"))            # only an add-on
        out, problem = w("llm-setup", answers=["", "n"])
        self.assertIsNone(problem)
        self.assertNotIn("mmproj", out)
        self.assertEqual(w.running, ["found-me"])
        self.assertIn("Nothing was changed", w("llm-setup", answers=["q"])[0])

    def test_bad_files(self):
        w = World(self, models=[TINY])
        at = lambda n: os.path.join(w.home, n)
        short = gguf(at("short.gguf"))
        with open(short, "r+b") as f:
            f.truncate(60)
        for path, reason in ((at("none.gguf"), "no file"), (w.home, "folder"), (short, "damaged"),
                             (gguf(at("a.gguf"), magic=b"<htm"), "isn't a GGUF"), (gguf(at("b.gguf"), "clip"), "add-on"),
                             (gguf(at("c.gguf"), "bert"), "searching"), (gguf(at("d.gguf.part")), "downloading"),
                             (gguf(at("e-00001-of-00002.gguf")), "missing")):
            self.assertIn(reason, w("llm-setup", path)[1], path)
        self.assertEqual(w.loads, [])

    def test_needs_an_app(self):
        w = World(self, models=None)
        self.assertIn("need an app", w("llm-setup", "x.gguf")[1])
        self.assertIn("lmstudio.ai", w.tips)
        w = World(self, models=None, apps=["llama-server"])
        self.assertIn("isn't installed", w("llm-setup", gguf(os.path.join(w.home, "a.gguf")), "--runner", "ollama")[1])


class SetupAll(unittest.TestCase):
    """local-ai setup: everything in one go, with pretend downloads."""

    def world(self, works=("",), **more):
        w = World(self, **dict({"models": None}, **more))
        w.got, real_run = [], w.m.run

        def download(part, path):
            w.got.append(part[0])
            if part[0].endswith(".gguf"):
                gguf(path)
            else:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                open(path, "w").close()

        def unpack(archive, folder):
            program = os.path.join(folder, "llama", "llama-server" + (".exe" if w.system == "Windows" else ""))
            os.makedirs(os.path.dirname(program))
            open(program, "w").close()
            open(os.path.join(os.path.dirname(program), "llama-server-impl.dll"), "w").close()

        def run(cmd, timeout=60):
            if "llama-server" in cmd[0]:
                if cmd[0].endswith(".dll"):
                    return False, "", "not a program"
                kind = "vulkan" if "vulkan" in w.got[-1] else ""
                if "--list-devices" in cmd:
                    return True, "", "Vulkan0: card" if "vulkan" in works else "none"
                return kind in works or "" in works, "", "GLIBC is too old"
            return real_run(cmd, timeout)

        def server(m, pc, context):
            w.llama = getattr(w, "llama", None) or w.serve(w.m.LLAMA_PORT)
            w.started = (m["id"], context)
            w.m.llama_loaded = lambda: {"id": m["id"], "pid": 1, "context": context}
            return True, ""
        w.m.download, w.m.unpack, w.m.run, w.m.start_llama_server = download, unpack, run, server
        w.m.need_disk = lambda folder, size: w.sizes.append(size)
        w.sizes = []
        return w

    def test_nothing_installed(self):
        for system, machine, end in (("Linux", "x86_64", "ubuntu-x64.tar.gz"), ("Linux", "aarch64", "ubuntu-arm64.tar.gz"),
                                     ("Windows", "AMD64", "win-cpu-x64.zip"), ("Darwin", "arm64", "macos-arm64.tar.gz"),
                                     ("Darwin", "x86_64", "b13171-bin-macos-x64.tar.gz")):
            w = self.world(system=system, machine=machine, ram=8)
            out, problem = w("setup", "--yes")
            self.assertIsNone(problem, out)
            self.assertTrue(w.got[0].endswith(end), w.got)
            self.assertTrue(w.got[1].startswith("Qwen3.5-"), w.got)
            self.assertEqual(w.started[0] + ".gguf", w.got[1])
            self.assertIn("Everything is set up", out)
            self.assertIn(w.started[0], w.settings["providers"]["llamacpp"]["models"])
            self.assertEqual(w.settings["permissions"][0]["effect"], "ask")
            self.assertGreater(w.sizes[0], 1.2 * GB)
        w.m.llama_loaded = lambda: None
        w.got.clear()
        self.assertIsNone(w("setup", "--yes")[1])       # a second time, everything is here already
        self.assertEqual(w.got, [])

    def test_model_suits_the_computer(self):
        for ram, vram, model in ((6, 0, "Qwen3.5-2B"), (8, 0, "Qwen3.5-4B"), (16, 0, "Qwen3.5-4B"), (32, 0, "gemma-4-26B-A4B"), (64, 0, "Qwen3.6-35B-A3B"), (16, 12, "Qwen3.5-9B")):
            w = self.world(ram=ram, vram=vram)
            w("setup", "--yes")
            self.assertTrue(w.got[-1].startswith(model), (ram, vram, w.got))
        self.assertIn("small enough", self.world(ram=2)("setup", "--yes")[1])
        w = self.world(ram=32, free=8 * GB)             # other apps use the memory now
        out, _ = w("setup", "--yes")
        self.assertTrue(w.got[-1].startswith("Qwen3.5-"), w.got)
        self.assertIn("Close other apps first", out)

    def test_card(self):
        for works, kept in ((("", "vulkan"), "vulkan"), (("",), "ubuntu-x64")):
            w = self.world(works=works, vram=12)
            self.assertIsNone(w("setup", "--yes")[1])
            self.assertIn(kept, [x for x in w.got if "llama" in x][-1])
        w = self.world(works=())
        self.assertIn("doesn't run on this computer", w("setup", "--yes")[1])
        self.assertEqual(os.listdir(w.m.LLAMA_DIR), [])
        self.assertIsNone(w.m.llama_program())

    def test_uses_what_is_there(self):
        w = self.world(models=[TINY, GEMMA])
        out, problem = w("setup", "--yes")
        self.assertIsNone(problem)
        self.assertEqual((w.got, w.running), ([], ["gemma-4-e4b"]))
        w = self.world(models=[CODER], free=4 * GB)      # there, but no room now: say so, and don't download another
        self.assertIn("free memory", w("setup", "--yes")[1])
        self.assertEqual((w.got, w.loads), ([], []))
        w = self.world(models=[], ram=8)                # LM Studio without models
        self.assertIsNone(w("setup", "--yes")[1])
        self.assertEqual(len(w.got), 1)
        self.assertEqual(w.running[0] + ".gguf", w.got[0])
        self.assertFalse(os.path.exists(os.path.join(w.m.MODEL_DIR, w.got[0])))      # LM Studio has it now

    def test_questions(self):
        w = self.world(ram=16)
        for answers in (["q"], ["1", "y", "n"]):
            self.assertIn("Nothing was changed", w("setup", answers=answers)[0])
        self.assertIn("numbers", w("setup", answers=["99"])[1])
        self.assertIn("OK first", w("setup")[1])
        self.assertEqual((w.got, os.path.exists(w.settings_file)), ([], False))
        out, problem = w("setup", answers=["2", "n", "y"])          # another model, without OpenCode
        self.assertIsNone(problem)
        self.assertNotIn("Settings:", out)
        self.assertIn("one go", w("help", "setup")[0])
        self.assertIn("OpenCode", w("help", "setup", "open-code")[0])

    def test_old_or_no_opencode(self):
        w = self.world(ram=8, version="1.2.3")
        self.assertIn("Update it", w("setup", "--yes")[0])
        w = self.world(ram=8, version="")
        w.m.find_opencode = lambda: None
        out, problem = w("setup", "--yes")
        self.assertIsNone(problem)
        self.assertIn("install OpenCode", out)

    def test_editors(self):
        w = self.world(ram=8, apps=["code"])
        w.m.find_editors = lambda: [{"key": "code", "name": "VS Code", "connected": False}]
        seen = []
        w.m.do_ide = lambda pc, models, lms, words, chosen=None: seen.append(chosen[0]["name"])
        w("setup", "--yes")
        self.assertEqual(seen, [])                      # never without being chosen
        w("setup", answers=["", "", "1", ""])
        self.assertEqual(seen, ["VS Code"])

    def test_fingerprints_and_addresses(self):
        m = World(self).m
        for name, address, size, fingerprint in [x["part"] for x in m.CATALOG]:
            self.assertRegex(address, r"^https://huggingface\.co/unsloth/[\w.-]+/resolve/[0-9a-f]{40}/$")
            self.assertRegex(fingerprint, r"^[0-9a-f]{64}$")
        self.assertEqual(len({x[2] for x in m.LLAMAS.values()}), len(m.LLAMAS))

    def test_unpack(self):
        import tarfile
        w = World(self)
        folder = os.path.join(w.home, "x")
        os.makedirs(os.path.join(folder, "llama"))
        with open(os.path.join(folder, "llama", "llama-server"), "w") as f:
            f.write("hi")
        os.chmod(f.name, 0o755)
        with tarfile.open(folder + ".tar.gz", "w:gz") as t:
            t.add(folder, ".")
        w.m.unpack(folder + ".tar.gz", os.path.join(w.m.LLAMA_DIR, "b1"))
        self.assertEqual(os.access(w.m.llama_program(), os.X_OK) if os.name != "nt" else True, True)


class Messages(unittest.TestCase):
    def test_every_problem_says_what_to_do(self):
        w = World(self, models=[TINY, GEMMA], loaded=["tiny-1b", "gemma-4-e4b"])
        for args, tip in ((["helth"], "local-ai health"), (["strat"], "local-ai start"), (["open-code", "tst"], "open-code test"),
                          (["start", "gema"], "gemma-4-e4b"), (["start", "77"], "local-ai list"), (["stop"], "stop tiny-1b"),
                          (["--alongsid"], "--alongside"), (["health", "x"], "help health"), (["llm-setup", "/no/file"], "drag"),
                          (["enable"], "enable background")):
            self.assertIsNotNone(w(*args)[1], args)
            self.assertIn(tip, w.tips, args)

    def test_next_steps_match_the_situation(self):
        w = World(self, models=[TINY])
        self.assertIn("local-ai start", w("status")[0])
        w("start")
        self.assertIn("local-ai setup open-code", w("status")[0])
        w("setup", "open-code")
        out = w("status")[0]
        self.assertIn("enable background", out)
        self.assertNotIn("setup open-code", out)
        self.assertIn("llm-setup", World(self, models=[])("status")[0])

    def test_health_lists_fixes_once(self):
        out = World(self, models=[TINY], loaded=["tiny-1b"], config={
            "permissions": [], "providers": {"lmstudio": {"models": {"other": {}}}}})("health")[0]
        self.assertIn("How to fix it", out)
        self.assertEqual(out.count("local-ai setup open-code"), 1)

    def test_plain_text_when_not_in_a_terminal(self):
        self.assertNotIn("\033", World(self)("guide")[0])

    def test_picture_models(self):
        w = World(self, models=[TINY])
        self.assertIn("pictures", w("llm-setup", gguf(os.path.join(w.home, "a.gguf"), "flux"))[1])
        self.assertIn("part of a picture model", w("llm-setup", gguf(os.path.join(w.home, "Qwen-Image-x.gguf"), "qwen3vl"))[0])


def png(path, width=40, height=30, method=4):
    """Write a small picture: red on the left, blue on the right."""
    rows, above = b"", bytearray(width * 3)
    for y in range(height):
        row = bytearray(b"".join(bytes((200, 10, y) if x < width // 2 else (10, 20, 220)) for x in range(width)))
        out = bytearray()
        for i, value in enumerate(row):
            a, b, c = (row[i - 3], above[i], above[i - 3]) if i >= 3 else (0, above[i], 0)
            p = a + b - c
            near = min((abs(p - a), 0, a), (abs(p - b), 1, b), (abs(p - c), 2, c))[2]
            out.append((value - (0, a, b, (a + b) // 2, near)[method]) & 255)
        rows, above = rows + bytes([method]) + bytes(out), row

    def block(name, body):
        return struct.pack(">I", len(body)) + name + body + struct.pack(">I", zlib.crc32(name + body))
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + block(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                + block(b"IDAT", zlib.compress(rows)) + block(b"IEND", b""))
    return path


class Pictures(unittest.TestCase):
    def world(self, fail=False, **more):
        """A computer where the picture parts are ready, with a pretend picture program."""
        if os.name == "nt":
            self.skipTest("the pretend program needs Linux or macOS")
        w = World(self, **more)
        sample = png(os.path.join(w.home, "sample.png"))
        w.log = os.path.join(w.home, "asked.json")
        program = os.path.join(w.home, "sd-cli")
        with open(program, "w", encoding="utf-8") as f:
            f.write("""#!%s
import json, shutil, sys
json.dump(sys.argv[1:], open(%r, "w"))
print("[I] sampling started: method=euler, steps=8")
for i in range(1, 9):
    sys.stdout.write("\\r  |==>   | %%d/8 -  0.01s/it - ETA 00:00\\x1b[K" %% i)
    sys.stdout.flush()
if %r:
    print("\\n[E] out of memory")
    sys.exit(1)
shutil.copy(%r, sys.argv[sys.argv.index("-o") + 1])
""" % (sys.executable, w.log, fail, sample))
        os.chmod(program, 0o755)
        w.m.engine_program = lambda: program
        w.m.missing_parts, w.m.find_reader = lambda lms: [], lambda lms: "reader.gguf"
        old = os.getcwd()
        self.addCleanup(os.chdir, old)
        os.chdir(w.home)
        return w

    def asked(self, w):
        with open(w.log, encoding="utf-8") as f:
            args = json.load(f)
        return {a: b for a, b in zip(args, args[1:]) if a.startswith("-")}

    def saved(self, w):
        return [f for f in os.listdir(w.home) if f.endswith(".png") and f != "sample.png"]

    def test_direct(self):
        w = self.world()
        out, problem = w("image", "a", "red", "bicycle", "--type", "cartoon", "--light", "neon", "--shape", "wide", "--seed", "5")
        self.assertIsNone(problem, out)
        asked = self.asked(w)
        self.assertEqual(asked["-p"], "A colourful cartoon of a red bicycle, night, glowing neon lights.")
        self.assertEqual((asked["-W"], asked["-H"], asked["-s"]), ("640", "416", "5"))
        self.assertIn("Step 7 of 8 done", out)
        self.assertEqual(len(self.saved(w)), 1)
        w("image", "a red bicycle", "--seed", "5")
        self.assertEqual(len(self.saved(w)), 2)         # never replaces a picture

    def test_screen(self):
        w = self.world()
        out, problem = w("image", answers=[
            "a lighthouse at sunset", "1", "3", "4", "0", "6", "3", "7", "HELLO", "x", "", "a", ""])
        self.assertIsNone(problem, out)
        self.assertIn("Golden sunset", out)             # suggested from the words
        prompt = self.asked(w)["-p"]
        self.assertTrue(prompt.startswith("A detailed painting of a lighthouse at sunset"), prompt)
        self.assertIn('"HELLO"', prompt)
        self.assertEqual(out.count("Your picture is ready"), 2)
        self.assertIn("Nothing was changed", w("image", "a cat", answers=["q"])[0])
        w("image", "a cat", answers=["1", "3", "5", "2", "", "c", "2", "8", "", ""])      # change one thing, keep the rest
        asked = self.asked(w)
        self.assertTrue(asked["-p"].startswith("A detailed painting of a cat, black and white"), asked["-p"])
        self.assertEqual(asked["-W"], "640")

    def test_problems(self):
        w = self.world(fail=True)
        self.assertIn("out of memory", w("image", "a cat")[1])
        self.assertEqual(self.saved(w), [])
        for args, reason in ((["image"], "say what"), (["image", "x", "--size", "giant"], "--size must"),
                             (["image", "x", "--type", "zzz"], "isn't one of"), (["image", "x", "--seed", "a"], "whole number"),
                             (["image", "x", "--look"], "needs a value")):
            self.assertIn(reason, w(*args)[1])
        w = self.world(free=2 * GB, loaded=["tiny-1b"])
        self.assertIn("needs about 6 GB", w("image", "a cat")[1])
        self.assertEqual(w.running, ["tiny-1b"])
        w.m.free_memory = lambda: 8 * GB
        self.assertIn("needs about 11 GB", w("image", "a cat", "--size", "large")[1])
        self.assertIsNone(w("image", "a cat")[1])
        w.m.free_memory = lambda: 2 * GB if w.running else 40 * GB
        w("image", "a cat", answers=["", "y", ""])
        self.assertEqual((w.running, len(os.listdir(os.path.join(w.home, "local-ai")))), ([], 1))

    def test_finding_the_reader(self):
        w = World(self, models=[TINY])
        m, folder = w.m, os.path.join(w.home, "lms", "models")
        os.makedirs(folder)
        names = ["a/Qwen3-VL-8B-other.gguf", "a/Qwen-Image-2.1-x.gguf"]
        facts = {names[0]: {"general.architecture": "llama"},
                 names[1]: {"general.architecture": "qwen3vl", "qwen3vl.embedding_length": 4096}}
        os.makedirs(os.path.join(folder, "a"))
        for name in names:
            open(os.path.join(folder, name), "w").close()
        m.lms_json = lambda lms, *a: [{"path": n} for n in ["gone/qwen-image-2.1.gguf"] + names]
        m.read_gguf = lambda path: facts[os.path.relpath(path, folder).replace(os.sep, "/")]
        lms = os.path.join(w.home, "lms", "bin", "lms")
        self.assertEqual(m.missing_parts(lms), [m.DRAWER, m.DECODER])
        self.assertEqual(m.find_reader(lms), os.path.join(folder, *names[1].split("/")))
        m.read_state = lambda: {}
        self.assertIn(m.READER, m.missing_parts(None))

    def test_background(self):
        w, started = self.world(), []
        w.m.spawn = lambda command, log: started.append(command) or os.getpid()
        out, problem = w("image", 'a "cat"; rm x', "--background", "--type", "photo")
        self.assertIsNone(problem)
        self.assertIn("in the background", out)
        self.assertIn('a "cat"; rm x', started[0])      # passed on as one piece, never through a shell
        self.assertIn("Picture being made", w("status")[0])
        self.assertIn("already being made", w("image", "a dog", "--background")[1])

    def test_showing_pictures(self):
        w = World(self)
        for method in range(5):
            width, height, dot, rows = w.m.read_png(png(os.path.join(w.home, "x.png"), method=method))
            self.assertEqual((width, height, dot, tuple(rows[7][:3]), tuple(rows[7][-3:])), (40, 30, 3, (200, 10, 7), (10, 20, 220)))
        w.m.colours_work, w.m.can_show, out = lambda: True, lambda text: True, io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertTrue(w.m.show_picture(os.path.join(w.home, "x.png")))
            self.assertFalse(w.m.show_picture(SCRIPT))
        self.assertIn("\u2580", out.getvalue())

    def test_setup_and_opencode(self):
        w = self.world(config={})
        self.assertIsNone(w("setup", "images")[1])
        path = os.path.join(w.m.CONFIG_DIR, "commands", "image.md")
        with open(path, encoding="utf-8") as f:
            self.assertIn("--background", f.read())
        with open(path, "w", encoding="utf-8") as f:
            f.write("mine")
        self.assertIn("left it alone", w("setup", "images")[0])
        self.assertIn("aren't set up", World(self)("image", "a cat")[1])

    def test_downloads(self):
        w = World(self)
        port = free_port()
        server, data = w.serve(port), os.urandom(3000000)
        server.file, path = data, os.path.join(w.home, "images", "file")
        part = ("file", "http://127.0.0.1:%d/" % port, len(data), hashlib.sha256(data).hexdigest())
        os.makedirs(os.path.dirname(path))
        with open(path + ".part", "wb") as f:
            f.write(data[:1000])
        with contextlib.redirect_stdout(io.StringIO()):
            w.m.download(part, path)
            with open(path, "rb") as f:
                self.assertEqual((f.read() == data, server.starts), (True, [1000]))
            with self.assertRaises(w.m.Problem):
                w.m.download(part[:3] + ("0" * 64,), path + "2")
        self.assertEqual(os.listdir(os.path.dirname(path)), ["file"])


FAKE_COLAB = r"""#!@PYTHON@
import json, os, shutil, sys
home, args = "@HOME@", sys.argv[1:]
on = home + "/sessions"
open(home + "/calls", "a").write(json.dumps(args) + "\n")
if args[0] == "sessions":
    print(open(on).read())
elif args[0] == "usage":
    print("Current balance: 123.45 compute units")
elif args[0] == "new":
    if args[-1] in "@ALLOWED@".split():
        open(on, "a").write("[local-ai] x | Hardware: %s | Shape: Standard\n" % args[-1])
        print("Session READY.")
    else:
        print("Allocation refused (precondition failed)." if open(on).read() else "Backend returned HTTP 503")
elif args[0] == "stop":
    kept = [x for x in open(on) if not x.startswith("[%s]" % args[2])]
    open(on, "w").writelines(kept)
elif args[0] == "exec":
    shutil.copy(args[-1], home + "/sent.py")
    print("LA:" + json.dumps({"stage": "download", "part": 0.5}))
    print("LA:" + json.dumps({"stage": "draw", "step": 3}))
    print("LA:" + json.dumps({"stage": "@END@", "text": "boom"}))
elif args[0] == "download":
    shutil.copy(home + "/sample.png", args[-1])
"""


class Online(unittest.TestCase):
    """--online, with a pretend version of Google's Colab tool."""
    def world(self, sessions="", allowed="L4 T4", end="done", ready=True):
        if os.name == "nt":
            self.skipTest("--online isn't for Windows")
        w = World(self)
        m = w.m
        m.ONLINE_DIR = os.path.join(w.home, "colab")
        png(os.path.join(w.home, "sample.png"))
        w.log, w.on = os.path.join(w.home, "calls"), os.path.join(w.home, "sessions")
        with open(w.on, "w") as f:
            f.write(sessions)
        os.makedirs(os.path.join(m.ONLINE_DIR, "bin"))
        text = FAKE_COLAB
        for name, value in (("PYTHON", sys.executable), ("HOME", w.home), ("ALLOWED", allowed), ("END", end)):
            text = text.replace("@%s@" % name, value)
        with open(m.online_tool(), "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(m.online_tool(), 0o755)
        m.keep_awake, pretend = lambda pid: None, m.run

        def run(cmd, timeout=60):
            if cmd[0] != m.online_tool():
                return pretend(cmd, timeout)
            r = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
            return r.returncode == 0, r.stdout, r.stdout
        m.run = run
        real_sleep = m.time.sleep
        m.time.sleep = lambda seconds: None
        self.addCleanup(setattr, m.time, "sleep", real_sleep)
        if ready:
            m.change_state(online_accepted="2026-01-01")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(w.home)
        return w

    def calls(self, w, name):
        with open(w.log) as f:
            return [x for x in map(json.loads, f) if x[0] == name]

    def test_wanted_card(self):
        other = "[mine] y | Hardware: CPU | Shape: Standard\n"
        w = self.world(sessions=other + "[local-ai] x | Hardware: T4 | Shape: Standard\n")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(w.m.start_card(), "T4")            # any card will do
            self.assertEqual(w.m.start_card("L4"), "L4")        # changes our own card only
            self.assertEqual([c[-1] for c in self.calls(w, "stop")], ["local-ai"])
            w, busy = self.world(allowed="T4"), []
            with self.assertRaisesRegex(w.m.Problem, "no free L4 card"):
                w.m.start_card("L4", busy.append)
            self.assertEqual(busy, ["L4"] * 3)
            self.assertEqual({c[-1] for c in self.calls(w, "new")}, {"L4"})     # never quietly another card

    def test_picture(self):
        w = self.world(allowed="T4")
        text = "a \"cat\" 'and' \\ {dog} \u00e9 $(ls) ''' \"\"\" x"
        out, problem = w("image", text, "--online", "--output", "x.png", "--seed", "4", "--size", "large")
        self.assertIsNone(problem, out)
        self.assertTrue(os.path.isfile("x.png"))
        self.assertEqual([c[-1] for c in self.calls(w, "new")], ["L4", "T4"])
        with open("sent.py", encoding="utf-8") as f:        # what was sent is right, whatever was typed
            sent, seen = f.read().rstrip() + ")\n", []
        exec(sent.replace("\nlocal_ai_follow(", "\nseen.append(("), {"seen": seen})
        exec(seen[0][0].replace("\nlocal_ai_worker(json", "\nseen.append(json"), {"seen": seen})
        asked = seen[1]
        self.assertEqual((asked["prompt"], asked["width"], asked["seed"], len(asked["sigmas"])), (text + ".", 1024, 4, 9))
        self.assertTrue(all("/main/" not in p["url"] and len(p["sha256"]) == 64 for p in asked["parts"]))
        w("image", "a dog", "--online")
        self.assertEqual(len(self.calls(w, "new")), 2)      # the card is used again
        self.assertIn("Google graphics card", w("status")[0])

    def test_other_cards_are_left_alone(self):
        other = "[mine] y | Hardware: A100 | Shape: Standard\n"
        w = self.world(sessions=other, allowed="")
        self.assertIn("because one (A100) is already on", w("image", "a cat", "--online")[1])
        w = self.world(sessions=other)
        w("image", "a cat", "--online")
        self.assertIsNone(w("online", "stop")[1])
        self.assertEqual(self.calls(w, "stop"), [["stop", "-s", "local-ai"]])
        with open(w.on) as f:
            self.assertEqual(f.read(), other)

    def test_problems(self):
        w = self.world(end="error")
        self.assertIn("boom", w("image", "a cat", "--online")[1])
        self.assertEqual([f for f in os.listdir(w.home) if f.endswith(".png")], ["sample.png"])
        self.assertIn("connection to Google Colab was lost", self.world(end="draw")("image", "a cat", "--online")[1])
        self.assertIn("no free graphics card", self.world(allowed="")("image", "a cat", "--online")[1])
        w = self.world(ready=False)
        self.assertIn("needs your permission", w("image", "a cat", "--online")[1])
        self.assertIn("Nothing was changed", w("image", "a cat", "--online", answers=["no"])[0])
        self.assertFalse(os.path.exists(w.log))             # nothing went online
        w = self.world()
        w.m.online = lambda *a, **k: (False, "visit https://accounts.google.com/...")
        self.assertIn("not signed in", w("image", "a cat", "--online")[1])
        w.m.SYSTEM = "Windows"
        self.assertIn("doesn't work on Windows", w("image", "a cat", "--online")[1])

    def test_background_and_setup(self):
        w, started = self.world(), []
        w.m.spawn = lambda command, log: started.append(command) or os.getpid()
        self.assertIsNone(w("image", "a cat", "--background", "--online")[1])
        self.assertIn("--online", started[0])
        self.assertIn("123.45", w("setup", "online")[0])

    def test_never_online_by_itself(self):
        w = self.world()
        w("image", "a cat")
        w("status")
        self.assertFalse(os.path.exists(w.log))


class Run(unittest.TestCase):
    def test_chat(self):
        w = World(self, models=[TINY])
        out, problem = w("run", answers=["1", "hi", "again", "/new", "third", "/what", "/exit"])
        self.assertIsNone(problem, out)
        self.assertIn("Hello", out)
        self.assertNotIn("\x1b[31m", out)               # hidden codes are removed
        self.assertEqual([len(c) for c in w.server.chats], [1, 3, 1])

    def test_picture_in_a_chat_brings_the_model_back(self):
        w = World(self, models=[TINY])
        w.m.do_image = lambda *a: w.running.clear()
        out, problem = w("run", "tiny", answers=["/image a cat", "hi", "/exit"])
        self.assertIsNone(problem, out)
        self.assertEqual((w.running, len(w.server.chats)), (["tiny-1b"], 1))

    def test_requests(self):
        w, seen = World(self, models=[TINY]), []
        w.m.do_image = lambda pc, models, lms, words: seen.append(words)
        for text in ("draw a red bicycle", "make me a picture of a red bicycle", "create an image", "please paint a cat"):
            w("run", text, answers=[])
        self.assertEqual(seen, ["a red bicycle", "a red bicycle", "", "a cat"])

    def test_picks_the_right_screen(self):
        seen, picture = [], lm("qwen-image-2.1-turbo-uncensored-ad", 5)
        w = World(self, models=[TINY, picture])
        w.m.do_image, w.m.do_chat = lambda *a: seen.append("image"), lambda *a: seen.append("chat")
        for args, answers in ((["run", "qwen-image"], []), (["run"], ["1"]), (["run", "tiny"], []), (["run", "image"], []),
                              (["run", "draw a red bicycle"], [])):
            self.assertIsNone(w(*args, answers=answers)[1])
        self.assertEqual(seen, ["image", "image", "chat", "image", "image"])
        self.assertIn("makes pictures", w("list")[0])
        self.assertIsNotNone(w("run", "tiny")[1])


class Loaders(unittest.TestCase):
    def test_times(self):
        m = World(self).m
        self.assertEqual([m.clock(x) for x in (5, 75, 3900)], ["0:05", "1:15", "1:05:00"])
        self.assertEqual([m.in_words(x) for x in (1, 60, 660)], ["1 second", "60 seconds", "11 minutes"])
        m.remember_time("a", 10)
        m.remember_time("a", 40)
        self.assertEqual(m.usual_time("a"), 30)
        loader = m.Loader("Working", "a")
        self.assertIn("0:30 left", loader.rows(0)[0])
        self.assertIn("ready around", loader.rows(0)[1])
        self.assertTrue(all(len(x) < 80 for x in loader.rows(0)))
        self.assertEqual(len(m.Loader("Unknown").rows(0)), 1)       # no bar without an estimate
        loader.begin -= 31
        self.assertIn("almost done", loader.rows(0)[0])
        loader.begin -= 20
        loader.count = 1200
        self.assertIn("longer than usual, 1,200 tokens", loader.rows(0)[0])
        long = m.Loader("x" * 200, guess=9)
        self.assertTrue(all(len(x) < 80 for x in long.rows(5)))
        m.can_show = lambda text: False         # an older Windows terminal
        self.assertTrue(all(len(x) < 80 for x in long.rows(5)))
        m.remember_time("picture:512x512", 100)
        self.assertGreater(m.picture_time(1024, 1024), 400)


    def test_one_at_a_time(self):
        """A loader inside another one stays quiet, and the screen is clean afterwards."""
        m, out = World(self).m, io.StringIO()
        m.terminal_works = lambda: True
        with contextlib.redirect_stdout(out):
            with m.Loader("Outer") as outer:
                with m.Loader("Inner"):
                    m.time.sleep(0.4)
                    self.assertIs(m.Loader.current, outer)
                m.say("a message")
            self.assertIsNone(m.Loader.current)
            with self.assertRaises(m.Problem):
                with m.Loader("Broken"):
                    m.time.sleep(0.2)
                    raise m.Problem("no")
            self.assertIsNone(m.Loader.current)
        text = out.getvalue()
        self.assertNotIn("Inner", text)
        self.assertIn("a message\n", text)
        self.assertNotIn("Broken  ", text.rsplit("\033[J", 1)[1])
        self.assertTrue(text.endswith("\033[?25h"))        # the cursor is back

    def test_clear_memory(self):
        w = World(self, loaded=["tiny-1b", "gemma-4-e4b"])
        out = w("clear-memory")[0]
        for words in ("Memory to clear", "tiny-1b", "5.0 GB", "Total", "6.0 GB", "2 models unloaded"):
            self.assertIn(words, out)
        self.assertLess(out.index("Total"), out.index("Stopped"))
        self.assertEqual(w.running, [])
        self.assertIn("No models are loaded", w("clear-memory")[0])

    @unittest.skipUnless(platform.system() == "Linux", "Linux only")
    def test_kept_files(self):
        w = World(self)
        path = os.path.join(os.path.dirname(SCRIPT), ".test-kept.gguf")     # needs a real disk
        self.addCleanup(os.remove, path)
        with open(path, "wb") as f:
            f.write(b"x" * 5000000)
            f.flush()
            os.fsync(f.fileno())
        self.assertGreater(w.m.kept_in_memory([path]), 4000000)
        w.m.let_go([path])
        self.assertLess(w.m.kept_in_memory([path]), 1000000)
        self.assertEqual(os.path.getsize(path), 5000000)


class Permission(unittest.TestCase):
    def world(self):
        w = World(self, models=[TINY])
        w.m.is_installed, w.installs = lambda: False, []
        w.m.install, w.m.welcome = lambda: w.installs.append(1), lambda *a: None
        return w

    def test_saying_no_changes_nothing(self):
        for answer in ("", "n", "no", "what"):
            w = self.world()
            out, problem = w(answers=[answer])
            self.assertEqual((problem, w.installs, w.m.read_state()), ("exit 1", [], {}))
            self.assertIn("Nothing was changed", out)
        w = self.world()
        w("setup", "open-code", answers=["no"])
        self.assertFalse(os.path.exists(w.m.CONFIG_DIR))

    def test_asked_once(self):
        w = self.world()
        self.assertIn("NEEDS YOUR PERMISSION", w(answers=["yes"])[0])
        out, _ = w("install", answers=[])
        self.assertNotIn("PERMISSION", out)
        self.assertEqual(len(w.installs), 2)

    def test_without_a_person(self):
        w = self.world()
        self.assertIn("needs your permission", w("install")[1])
        self.assertEqual(w.installs, [])
        self.assertIsNone(w("install", "--yes")[1])
        self.assertEqual(len(w.installs), 1)

    def test_looking_needs_no_permission(self):
        for command in ("guide", "list", "status", "--version"):
            self.assertNotIn("PERMISSION", self.world()(command)[0])

    def test_sudo(self):
        w = self.world()
        with unittest.mock.patch.dict(os.environ, SUDO_USER="someone"), \
                unittest.mock.patch.object(os, "geteuid", lambda: 0, create=True):
            self.assertIn("without sudo", w("install", "--yes")[1])
        self.assertEqual(w.installs, [])


class Update(unittest.TestCase):
    def prepare(self, new, runs=True):
        w = World(self)
        path = os.path.join(w.home, "local-ai.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write("old")
        w.m.script_path, w.m.download_newest = lambda: path, lambda: new
        w.m.run = lambda cmd, timeout=60: (runs, "local-ai 99.0.0\nnews" if runs else "", "")
        return w, path

    def content(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def test_newer(self):
        new = 'MARKER = "local-ai launcher"\nVERSION = "99.0.0"\n'
        w, path = self.prepare(new)
        out, problem = w("update")
        self.assertIsNone(problem)
        self.assertIn("Updated to version 99.0.0", out)
        self.assertEqual(self.content(path), new)

    def test_nothing_changes_when_it_should_not(self):
        with open(SCRIPT, encoding="utf-8") as f:
            same = f.read()
        w, path = self.prepare(same)
        self.assertIn("already have the newest", w("update")[0])
        self.assertEqual(self.content(path), "old")
        for text, runs in (("<html>", True), ('local-ai launcher\nVERSION = "99.0.0"\n', False)):
            w, path = self.prepare(text, runs)
            self.assertIsNotNone(w("update")[1])
            self.assertEqual((self.content(path), os.listdir(w.home)), ("old", ["local-ai.py"]))


class Delete(unittest.TestCase):
    """local-ai delete: only the chosen files, and only after a clear yes."""
    def world(self, **more):
        w = World(self, **more)
        w.models_dir = os.path.join(w.home, "lm", "models")
        w.m.find_lms = lambda: "LMS"
        w.m.lms_folder = lambda lms: w.models_dir
        for m in w.models:
            m["path"] = "maker/%s-GGUF/%s.gguf" % (m["modelKey"], m["modelKey"])
            gguf(self.file(w, m["path"]))
        real = w.m.lms_json

        def listed(lms, *args):     # LM Studio lists what is on the disk
            rows = real(lms, *args)
            return [x for x in rows if os.path.exists(self.file(w, x["path"]))] if args[0] == "ls" else rows
        w.m.lms_json = listed
        w.m.picture_running = lambda: None
        return w

    def file(self, w, *names):
        return os.path.join(w.models_dir, *"/".join(names).split("/"))

    def test_deletes_everything_of_one_model(self):
        w = self.world(loaded=["tiny-1b"])
        w("setup", "open-code")
        w("start", "tiny")
        folder = self.file(w, "maker/tiny-1b-GGUF")
        gguf(os.path.join(folder, "mmproj-tiny.gguf"))
        gguf(os.path.join(folder, ".cache", "x", "y.lock"))
        self.assertEqual(w.settings["agents"]["title"]["model"], "lmstudio/tiny-1b")
        out, problem = w("delete", "tiny", answers=["delete"])
        self.assertIsNone(problem, out)
        self.assertFalse(os.path.exists(folder))
        self.assertTrue(os.path.isfile(self.file(w, "maker/gemma-4-e4b-GGUF/gemma-4-e4b.gguf")))
        self.assertEqual(w.running, [])
        self.assertNotIn("tiny-1b", w.settings["providers"]["lmstudio"]["models"])
        self.assertIn("gemma-4-e4b", w.settings["providers"]["lmstudio"]["models"])
        self.assertNotIn("tiny", w.settings["agents"]["title"]["model"])
        self.assertTrue(w.backups)
        self.assertIsNone(w.m.read_state().get("last"))
        for text in ("can't be undone", "is running", "Deleted tiny-1b"):
            self.assertIn(text, out)

    def test_nothing_happens_without_a_clear_yes(self):
        w = self.world()
        before = sorted(w.m.files_in(w.home))
        for args, answers in ((["delete", "tiny"], [""]), (["delete", "tiny"], ["y"]), (["delete", "tiny"], ["yes"]), (["delete"], [""]),
                              (["delete", "all"], ["delete"]), (["delete"], ["2", "no"])):
            out, problem = w(*args, answers=answers)
            self.assertIsNone(problem)
            self.assertIn("ancelled", out)
        for args, answers in ((["delete", "tiny"], None), (["delete", "images"], ["delete"]), (["delete", "99"], ["delete"]),
                              (["delete", "b"], ["delete"]), (["delete", "tiny", "--yes"], None)):
            self.assertIsNotNone(w(*args, answers=answers)[1], args)
        self.assertEqual(sorted(p for p in w.m.files_in(w.home) if "state.json" not in p), [p for p in before if "state.json" not in p])

    def test_other_files_are_kept(self):
        w = self.world()
        folder = self.file(w, "maker/tiny-1b-GGUF")
        other, notes = gguf(os.path.join(folder, "other-7b.gguf")), os.path.join(folder, "my notes.txt")
        helper = gguf(os.path.join(folder, "mmproj.gguf"))
        open(notes, "w").close()
        self.assertIsNone(w("delete", "tiny", answers=["delete"])[1])
        self.assertEqual(sorted(os.listdir(folder)), sorted(map(os.path.basename, (other, helper, notes))))
        for path in ("../../outside.gguf", "maker/../../../outside.gguf", "loose.gguf", "", "maker/gone/gone.gguf"):
            outside = gguf(os.path.join(w.home, "outside.gguf"))
            gguf(self.file(w, "loose.gguf"))
            w.models[-1].update(path=path)
            w.m.lms_json = lambda lms, *a: w.models if a[0] == "ls" else []
            self.assertIn("deleted nothing", w("delete", "tiny", answers=["delete"])[1])
            self.assertTrue(os.path.isfile(outside) and os.path.isfile(self.file(w, "loose.gguf")))

    @unittest.skipIf(os.name == "nt", "needs links")
    def test_the_original_download(self):
        for answer, kept in (("n", True), ("", True), ("y", False)):
            w = self.world()
            mine = os.path.join(w.home, "Downloads", "My Tiny.gguf")
            os.makedirs(os.path.dirname(mine))
            os.link(self.file(w, "maker/tiny-1b-GGUF/tiny-1b.gguf"), mine)
            gguf(os.path.join(w.home, "Downloads", "unrelated.gguf"), extra=b"x")
            self.assertEqual(w.m.space_freed([mine]), 0)
            self.assertGreater(w.m.space_freed([mine, self.file(w, "maker/tiny-1b-GGUF/tiny-1b.gguf")]), 1000)
            out, problem = w("delete", "tiny", answers=[answer, "delete"])
            self.assertIsNone(problem)
            self.assertIn("My Tiny.gguf", out)
            self.assertNotIn("unrelated", out)
            self.assertEqual(os.path.exists(mine), kept)
            self.assertTrue(os.path.exists(os.path.join(w.home, "Downloads", "unrelated.gguf")))

    def test_all_and_the_picture_maker(self):
        w = self.world(ollama={"qwen3:8b": 40960, "qwen3:8b-32k": 32768})
        gguf(w.m.part_path(w.m.DRAWER))
        gguf(os.path.join(w.m.IMAGE_DIR, "engine-x", "sd-cli"))
        reader = self.file(w, "maker/tiny-1b-GGUF/tiny-1b.gguf")
        w.m.change_state(reader=reader)
        self.assertIsNone(w("delete", "picture-maker", answers=["delete"])[1])
        self.assertFalse(os.path.exists(w.m.IMAGE_DIR))
        self.assertTrue(os.path.exists(reader))
        out, problem = w("delete", "qwen3:8b", answers=["delete"])
        self.assertIsNone(problem, out)
        self.assertEqual(w.ollama.ollama, {})
        out, problem = w("delete", "all", answers=["delete all"])
        self.assertIsNone(problem, out)
        self.assertEqual(w.m.files_in(w.models_dir), [])
        self.assertTrue(os.path.isdir(w.models_dir))
        self.assertEqual(w.m.read_state()["reader_was"], "tiny-1b.gguf")
        self.assertIn("no models to delete", w("delete", answers=["1"])[1])

    def test_locked_file_and_other_apps(self):
        w = self.world(other="other")
        self.assertIn("another app", w("delete", "devstral", answers=["delete"])[1])
        w.m.os = types.SimpleNamespace(**dict(vars(os)))

        def locked(path):
            raise PermissionError(13, "in use")
        w.m.os.remove = locked
        self.assertIn("in use", w("delete", "tiny", answers=["delete"])[1])


class Editors(unittest.TestCase):
    def world(self, *args, apps=("code", "cursor"), **more):
        w = World(self, *args, apps=apps, **more)
        w.m.shutil.which = lambda n: "/bin/" + n if n in apps else None
        return w

    def file(self, w):
        return w.m.read_text(w.m.editor_file())

    def test_choose_from_the_list(self):
        w = self.world()
        out, problem = w("ide", answers=["2", "tiny", "y"])
        self.assertIsNone(problem, out)
        self.assertEqual([c for c in w.commands if "extension" in c], ["/bin/cursor --install-extension Continue.continue"])
        self.assertEqual(w.running, ["tiny-1b"])
        text = self.file(w)
        self.assertLess(text.index('model: "tiny-1b"'), text.index('model: "gemma-4-e4b"'))      # the running one comes first
        self.assertNotIn("big-uncensored", text)
        self.assertIn('apiBase: "http://127.0.0.1:%d/v1"' % w.m.LMS_PORT, text)
        self.assertIn("contextLength: 32768", text)
        self.assertIn("connected", w("status")[0])
        w("start", "gemma")         # a later start changes the order
        text = self.file(w)
        self.assertLess(text.index('model: "gemma-4-e4b"'), text.index('model: "tiny-1b"'))

    def test_running_model_is_kept(self):
        w = self.world(loaded=["gemma-4-e4b"])
        out, problem = w("ide", "all", answers=["y"])
        self.assertIsNone(problem, out)
        self.assertEqual((w.loads, len(w.m.read_state()["editors"])), ([], 2))
        self.assertIn("tool_use, image_input", self.file(w))
        before = len(w.commands)
        self.assertIsNone(w("ide", "VS Code", answers=["y"])[1])        # a second time installs nothing
        self.assertFalse([c for c in w.commands[before:] if "extension" in c])

    def test_nothing_happens_without_a_yes(self):
        for answers in ([""], ["q"], ["1", "tiny", "n"], ["1", "q"]):
            w = self.world()
            self.assertIsNone(w("ide", answers=answers)[1])
            self.assertEqual((self.file(w), w.running, [c for c in w.commands if "extension" in c]), ("", [], []))

    def test_problems(self):
        self.assertIn("couldn't find a code editor", self.world(apps=())("ide", answers=[])[1])
        self.assertIn("no models", self.world(models=[])("ide", answers=[])[1])
        self.assertIn("which editor", self.world()("ide")[1])
        for wrong in ("7", "0", "emacs", "?"):
            self.assertIn("isn't one of", self.world()("ide", answers=[wrong])[1])
        self.assertIn("no code editor is connected", self.world()("ide", "remove", answers=[])[1])
        w = self.world(loaded=["tiny-1b"], fail=(".cursor",))       # one works, one doesn't
        out, problem = w("ide", "all", answers=["y"])
        self.assertIn("ENOTFOUND", problem)
        self.assertEqual(list(w.m.read_state()["editors"]), ["vscode"])
        self.assertIn("VS Code can now use", out)

    def test_by_hand(self):
        w = self.world(apps=("zed", "code"))
        self.assertIn("choose LM Studio", w("ide", answers=[""])[0])
        w = self.world(apps=("zed",))
        self.assertIn("couldn't find", w("ide", answers=[])[1])
        self.assertIn("choose LM Studio", w.tips)

    def test_remove(self):
        w = self.world(loaded=["tiny-1b"])
        w.add_ons(".vscode", [w.m.ADD_ON])      # the person already had it here
        own = os.path.join(w.m.CONTINUE_DIR, "config.yaml")
        w.m.write_file(own, "name: Mine\n")
        w("ide", "all", answers=["y"])
        self.assertIsNone(w("ide", "remove", "cursor", answers=["y"])[1])
        self.assertTrue(self.file(w))           # VS Code still needs it
        out, problem = w("ide", "remove", "1", answers=[])
        self.assertIsNone(problem)
        self.assertIn("still there", out)
        self.assertEqual([c for c in w.commands if "uninstall" in c], ["/bin/cursor --uninstall-extension Continue.continue"])
        self.assertEqual((self.file(w), w.m.read_text(own)), ("", "name: Mine\n"))
        w("start", "gemma")
        self.assertEqual(self.file(w), "")

    def test_places(self):
        for system, path in (("Darwin", ("Applications", "Cursor.app", "Contents", "Resources", "app", "bin", "cursor")),
                             ("Windows", ("AppData", "Programs", "cursor", "resources", "app", "bin", "cursor.cmd"))):
            w = self.world(system, apps=())
            w.m.write_file(os.path.join(w.home, *path), "")
            with unittest.mock.patch.dict(os.environ, LOCALAPPDATA=os.path.join(w.home, "AppData")):
                self.assertEqual([e["name"] for e in w.m.find_editors()], ["Cursor"], system)


class Checks(unittest.TestCase):
    def test_health(self):
        w = World(self)
        w("setup", "open-code")
        out, problem = w("health")
        self.assertIsNone(problem, out)
        self.assertIn("Everything looks good", out)
        for args in (["open-code", "status"], ["opencode", "status"], ["status"]):
            self.assertIsNone(w(*args)[1])

    def test_health_finds_trouble(self):
        out, problem = World(self, models=[TINY], loaded=["tiny-1b"], config={
            "providers": {"lmstudio": {"settings": {"baseURL": "https://example.com/v1"}, "models": {"tiny-1b": {}}}},
            "permissions": [{"action": "shell", "resource": "*", "effect": "allow"}]})("health")
        self.assertEqual(problem, "exit 1")
        for text in ("isn't on this computer", "without asking", "online model"):
            self.assertIn(text, out)

    def test_test(self):
        out, problem = World(self, loaded=["tiny-1b"])("test")
        self.assertIn("working", out)
        self.assertIn("no model is running", World(self)("test")[1])

    def test_help(self):
        w = World(self)
        for name in w.m.COMMANDS:
            self.assertIn("local-ai", w("help", name)[0])
        for args in (["guide"], ["--help"], ["help"], ["help", "open-code", "test"], ["--version"]):
            self.assertIsNone(w(*args)[1])
        for args in (["bogus"], ["enable"], ["--wat"], ["--port"], ["health", "x"], ["help", "bogus"]):
            self.assertIsNotNone(w(*args)[1], args)

    def test_real_answer_is_required(self):
        m = World(self).m
        self.assertEqual(m.opencode_answer('noise\n{"type":"step"}\n{"part":{"type":"text","text":"HI"}}'), "HI")
        self.assertEqual(m.opencode_answer('{"error":"x"}'), "")

    def test_big_graphics_card_gets_longer_chats(self):
        self.assertRegex(World(self, vram=24)("recommend", "code")[0], "65,536|131,072")


if __name__ == "__main__":
    unittest.main()
