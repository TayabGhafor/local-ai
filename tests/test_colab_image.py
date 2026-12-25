"""Checks colab-image.py without going online. Run:  python3 tests/test_colab_image.py"""
import contextlib
import importlib.util
import io
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load():
    spec = importlib.util.spec_from_file_location("colab_image", os.path.join(ROOT, "colab-image.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@unittest.skipIf(os.name == "nt", "not for Windows")
class ColabImage(unittest.TestCase):
    def setUp(self):
        self.m, self.ai = load(), None
        self.ai = self.m.ai
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = folder.name
        self.ai.HOME, self.ai.DATA_DIR = self.home, os.path.join(self.home, "data")
        self.ai.INSTALL_DIR, self.ai.BIN_DIR = os.path.join(self.home, "share"), os.path.join(self.home, "bin")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.home)

    def keys(self, *keys):
        """Pretend these keys are pressed."""
        waiting = list(keys)
        self.m.read_key = lambda seconds=None: waiting.pop(0)

    def run_main(self, *args):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["colab"] + list(args)), contextlib.redirect_stdout(out):
            self.m.main()
        return out.getvalue()

    def helper(self, stage="ready"):
        return mock.Mock(card=lambda: "T4", look=lambda: stage, fresh=lambda: True, process=None, want=lambda card, now=True: True)

    def test_directions(self):
        chosen = dict(self.m.START, style="Anime", person="Woman", light="Golden sunset")
        self.assertEqual(self.m.directions("reading in a cafe.", chosen),
                         "An anime style drawing of reading in a cafe, warm golden sunset light. The main person is an adult woman.")
        for value, words in self.m.PERSON.items():      # everyone chosen from the list is an adult
            self.assertTrue(value in ("As described", "No people") or "adult" in words)
        for quality in self.m.QUALITY:
            for shape in self.m.SHAPE:
                self.assertTrue(all(x % 32 == 0 for x in self.m.size_of({"quality": quality, "shape": shape})))

    def test_safety(self):
        for text in ("a naked schoolgirl", "nude teen", "sexy 16 year old", "topless girl"):
            with self.assertRaises(self.ai.Problem):
                self.m.check_description(text)
        for text in ("a girl flying a kite", "a boy under cumulus clouds", "kids nudge a ball", "an old sextant and a baby"):
            self.m.check_description(text)
        with self.assertRaises(self.ai.Problem):        # and it's checked before anything goes online
            self.run_main("image", "a", "nude", "child", "--yes")

    def test_screen(self):
        chosen = dict(self.m.START)
        self.keys("right", "down", "enter", "down", "enter", "down", "right", "up", None, "down", "down", "down", "down", "4", "down", "down", "enter")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            answer = self.m.choose_settings("a fox", chosen, lambda: ("ready", 0), self.helper())
        self.assertEqual(answer, "a fox")
        self.assertEqual(chosen, dict(self.m.START, quality="Ultra", style="2D", person="Woman", count="4"))
        self.assertIn("Make 4 pictures", out.getvalue())
        self.keys("q")
        with contextlib.redirect_stdout(out):
            self.assertIsNone(self.m.choose_settings("a fox", chosen, lambda: ("ready", 0), self.helper()))

    def test_real_keys(self):
        import pty
        ours, theirs = pty.openpty()
        with os.fdopen(theirs, "r") as terminal, mock.patch.object(sys, "stdin", terminal):
            for sent, key in ((b"\x1b[A", "up"), (b"\x1b[C", "right"), (b"\r", "enter"), (b"\x1b", "esc"), (b"M", "m"), (b"3", "3")):
                os.write(ours, sent)
                self.assertEqual(self.m.read_key(1), key)
            self.assertIsNone(self.m.read_key(0.05))
            os.write(ours, b"\x1b[B\x1b[Bm")       # pressed quickly, one after the other
            self.assertEqual([self.m.read_key(1) for _ in range(3)], ["down", "down", "m"])
            self.m.normal_keys()
        os.close(ours)

    def test_makes_several_pictures(self):
        asked = []

        def events(question):
            asked.append(question)
            for n in range(1, len(question["seeds"]) + 1):
                yield {"stage": "draw", "step": 0, "number": n}
                yield {"stage": "draw", "step": 5}
                yield {"stage": "finish"}
                yield {"stage": "saved", "number": n, "file": "/out-%d.png" % n}
            yield {"stage": "done"}

        def copy(remote, path):
            if "2" in remote and broken:
                raise self.ai.Problem("no")
            open(path, "w").close()
        self.ai.online_events, self.ai.copy_online, broken = events, copy, False
        self.ai.online_parts = lambda lms: []
        with contextlib.redirect_stdout(io.StringIO()):
            paths = self.m.make("a fox", dict(self.m.START, shape="Wide"), [5, 6, 7], self.helper(), "fox.png")
            self.assertEqual([os.path.basename(p) for p in paths], ["fox-1.png", "fox-2.png", "fox-3.png"])
            self.assertEqual((asked[0]["seeds"], asked[0]["width"], asked[0]["height"]), ([5, 6, 7], 1280, 832))
            with self.assertRaises(self.ai.Problem):    # never replaces a picture
                self.m.make("a fox", dict(self.m.START), [5, 6, 7], self.helper(), "fox.png")
            broken = True
            with self.assertRaisesRegex(self.ai.Problem, "1 of 2 pictures"):
                self.m.make("a cat", dict(self.m.START), [1, 2], self.helper(), "cat.png")

    def test_card_choice(self):
        h, started = self.m.Helper(), []
        h.start = lambda: started.append(h.wanted)
        h.look = lambda: stage
        stage = "card"
        self.assertFalse(h.want("L4"))                  # Google is still starting the first card
        stage, h.events = "ready", [(0, {"stage": "card", "card": "T4"})]
        self.assertFalse(h.want("L4", now=False))       # still browsing the list
        self.assertTrue(h.want("L4"))
        self.assertTrue(h.want("L4"))
        self.assertEqual(started, ["L4"])
        h.events = [(0, {"stage": "card", "card": "L4"})]
        self.assertTrue(h.want("Automatic"))            # the card that's on is fine
        self.assertEqual(started, ["L4"])
        self.assertTrue(h.want("T4"))
        self.assertEqual(started, ["L4", "T4"])
        self.assertEqual(self.m.given({"card": "l4"})["card"], "L4")

    def test_ctrl_c(self):
        """Stopping while pictures are being drawn also switches the card off."""
        calls = []

        def stopped(*args):
            raise KeyboardInterrupt
        self.ai.set_up_online, self.m.make, self.m.Helper = lambda: True, stopped, lambda: self.helper()
        self.m.switch_off = lambda quiet=False: calls.append("off")
        with self.assertRaises(SystemExit):
            self.run_main("image", "a", "fox", "--yes")
        self.assertEqual(calls, ["off"])

    def test_loader(self):
        p = self.m.Progress(3, 60, card=40, model=100)
        self.assertAlmostEqual(p.left(), 40 + 100 + 180, delta=2)
        p.fancy = True
        p.move("model")
        self.assertAlmostEqual(p.left(), 280, delta=2)
        p.move("connect")
        self.assertAlmostEqual(p.left(), 190, delta=2)
        p.move("draw", 0, 2)
        self.assertAlmostEqual(p.left(), 120, delta=2)
        p.draw_begin -= 30
        p.move("draw", 4)
        before = p.left()
        self.assertLess(before, 95)
        p.draw_begin, p.step_time = p.draw_begin - 10, p.step_time - 10     # ten seconds later, without news
        self.assertAlmostEqual(p.left(), before - 10, delta=1)
        for line in p.lines(3):
            self.assertLess(self.m.visible(line), 80)
        self.assertIn("picture 2 of 3, step 5 of 8", "".join(p.lines(0)))
        self.assertEqual(self.m.visible(self.m.cut("\033[31m" + "x" * 99 + "\033[0m", 20)), 20)

    def test_options(self):
        self.assertEqual(self.m.given({"quality": "ULTRA", "style": "3d", "count": "6"})["count"], "6")
        for options in ({"quality": "x"}, {"count": "9"}, {"style": ""}):
            with self.assertRaises(self.ai.Problem):
                self.m.given(options)
        for args in (["image", "--quality"], ["nope"], ["image", "--what"], ["image"]):
            with self.assertRaises(self.ai.Problem):
                self.run_main(*args)
        self.assertIn("--person", self.run_main("help"))

    def test_install(self):
        self.ai.is_installed, self.ai.in_path = lambda: True, lambda: True
        os.makedirs(self.ai.INSTALL_DIR)
        with open(self.ai.script_path(), "w") as f:
            f.write('VERSION = "1.3.1"\n')
        self.run_main("install", "--yes")
        command = os.path.join(self.ai.BIN_DIR, "colab")
        self.assertTrue(os.access(command, os.X_OK) and os.path.isfile(self.m.installed_copy()))
        self.run_main("uninstall", "--yes")
        self.assertFalse(os.path.exists(command) or os.path.exists(self.m.installed_copy()))
        with open(command, "w") as f:
            f.write("someone else's program")
        with self.assertRaisesRegex(self.ai.Problem, "another program called colab"):
            self.run_main("install", "--yes")

    def test_connection_drops(self):
        """The drawing goes on by itself, and following again carries on from the last report."""
        folder = os.path.join(self.home, "vm")
        code = self.ai.ONLINE_FOLLOW.replace("/content/local-ai", folder)
        worker = "import time\nfor i in range(8):\n    print('LA:{\"stage\": \"draw\", \"step\": %d}' % i, flush=True)\n    time.sleep(0.4)\n"

        def follow(seen):
            return subprocess.Popen([sys.executable, "-c", code + "\nlocal_ai_follow(%r, 'x', %d)" % (worker, seen)],
                                    stdout=subprocess.PIPE, encoding="utf-8")
        first = follow(0)
        time.sleep(1.2)
        first.kill()
        rows = [x for x in first.communicate()[0].splitlines() if "draw" in x]
        self.assertTrue(0 < len(rows) < 8, rows)
        again = [x for x in follow(len(rows)).communicate(timeout=20)[0].splitlines() if "draw" in x]
        steps = [int(re.search(r'"step": (\d+)', x).group(1)) for x in rows + again]
        self.assertEqual(steps, list(range(8)))         # nothing missing, nothing twice


if __name__ == "__main__":
    unittest.main()
