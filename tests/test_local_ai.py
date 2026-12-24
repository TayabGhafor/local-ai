"""Simulated tests: pretend to be Linux, macOS and Windows with fake model apps.

Run with:  python3 tests/test_local_ai.py
"""
import contextlib
import http.server
import importlib.util
import io
import json
import os
import platform
import shutil
import socket
import struct
import sys
import tempfile
import threading
import types
import unittest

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
        if "/api/ps" in self.path:
            return self.send({"models": [{"name": n, "context_length": s.ollama[n]} for n in s.on]})
        if "/api/tags" in self.path:
            return self.send({"models": [{"name": n, "size": int(5.2 * GB)} for n in s.ollama] + [
                {"name": "nomic-embed:latest", "size": 3e8}, {"name": "big:cloud", "size": 300, "remote_host": "x"}]})
        self.send({"data": []})

    def do_POST(self):
        s, q = self.server, json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        name = q["model"]
        if "generate" in self.path:
            (s.on.discard if q.get("keep_alive") == 0 else s.on.add)(name)
            return self.send({"done": True})
        if "create" in self.path:
            s.ollama[name + ":latest" if ":" not in name else name] = q["parameters"]["num_ctx"]
            return self.send({"status": "success"})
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
        self.assertIn("Model apps", w(answers=["9"])[0])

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
        self.assertIn("only answer in text", w("llm-setup", gguf(os.path.join(w.home, "Qwen-Image-x.gguf"), "qwen3vl"))[0])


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
