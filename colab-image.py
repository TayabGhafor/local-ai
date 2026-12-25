#!/usr/bin/env python3
"""colab image: make pictures with a graphics card in your own Google Colab account.

First time:   python3 colab-image.py      (installs the "colab" command)
After that:   colab image                 (choose everything on one screen)

It starts the card, gets the picture model ready, draws, and copies the pictures to this computer.
It uses the Google Colab part of local-ai (setup-local-ai.py), so keep both files together. Linux and macOS only.
"""
import contextlib
import importlib.util
import json
import os
import random
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

VERSION = "1.1.2"
HERE = os.path.dirname(os.path.realpath(__file__))
OWNER = "colab-image launcher"      # marks the file this script created


def load_local_ai():
    """The Colab connection, sign-in and picture code come from local-ai, so they only exist once."""
    for name in ("local-ai.py", "setup-local-ai.py"):
        path = os.path.join(HERE, name)
        if os.path.isfile(path):
            spec = importlib.util.spec_from_file_location("local_ai", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            if hasattr(module, "online_events"):
                return module
            sys.exit("Your local-ai is too old for this. Run: local-ai update")
    sys.exit("I couldn't find local-ai. Keep colab-image.py in the same folder as setup-local-ai.py, then run it again.")


ai = load_local_ai()
Problem, paint = ai.Problem, ai.paint

# ---------- what can be chosen ----------

# name -> (square, long side, short side, a short explanation)
QUALITY = {"Draft": (512, 640, 416, "fastest"), "Standard": (768, 960, 640, "good for most things"),
           "High": (1024, 1280, 832, "sharp detail"), "Ultra": (1536, 1920, 1280, "best detail, slow")}
STYLE = {
    "As described": "", "Real photo": "A realistic photograph of", "2D": "A flat 2D digital illustration of",
    "3D": "A polished 3D render of", "Animated": "A frame from a modern animated film, showing",
    "Anime": "An anime style drawing of", "Cartoon": "A colourful cartoon of", "Comic book": "A comic book panel with bold ink lines, showing",
    "Painting": "A detailed oil painting of", "Watercolour": "A soft watercolour painting of", "Pencil sketch": "A pencil sketch of",
    "Pixel art": "Retro pixel art of", "Logo": "A simple flat vector logo of"}
PERSON = {
    "As described": "", "Woman": "The main person is an adult woman", "Man": "The main person is an adult man",
    "Trans woman": "The main person is an adult transgender woman", "Trans man": "The main person is an adult transgender man",
    "Non-binary": "The main person is an adult non-binary person", "Woman and man": "The main people are an adult woman and an adult man",
    "No people": "There are no people in the picture"}
LIGHT = {"As described": "", "Soft daylight": "soft daylight", "Golden sunset": "warm golden sunset light", "Studio light": "even studio lighting",
         "Night with neon": "night, glowing neon lights", "Cinematic": "dramatic cinematic lighting"}
SHAPE = {"Square": "1:1", "Wide": "3:2", "Tall": "2:3"}
COUNT = {str(n): "" for n in range(1, 9)}
CARD = {"Automatic": "L4 if one is free, otherwise T4", "L4": "about 2.5 times faster, 2.7 units an hour, often busy",
        "T4": "slower, 1.3 units an hour, usually free"}
FIELDS = {"quality": ("Quality", QUALITY), "style": ("Style", STYLE), "person": ("Person", PERSON), "light": ("Light", LIGHT),
          "shape": ("Shape", SHAPE), "count": ("Pictures", COUNT), "card": ("Google card", CARD)}
START = {"quality": "High", "style": "Real photo", "person": "As described", "light": "As described", "shape": "Square", "count": "1", "card": "Automatic"}
# Seconds for one picture on Colab's T4 card (Ultra is an estimate). Your own times replace these.
SECONDS = {"Draft": 16, "Standard": 40, "High": 84, "Ultra": 260}
CARD_SECONDS, MODEL_SECONDS = 45, 125
CARDS = {"T4": (1, 1.3), "L4": (0.35, 2.7)}      # time compared with a T4, and units an hour
WORDS = {"card": ["Finding a graphics card", "Waking up a computer at Google", "Plugging things in"],
         "model": ["Unpacking the paints", "Fetching the picture model", "Stretching the canvas", "Sharpening pencils", "Warming up"],
         "connect": ["Connecting to the card", "Saying hello to Google"],
         "draw": ["Imagining", "Sketching", "Mixing colours", "Painting", "Shading", "Adding light", "Dreaming", "Composing", "Blending"],
         "finish": ["Polishing", "Varnishing", "Framing"], "copy": ["Copying to your computer"]}

# Never make sexual pictures of children. Teen and childlike words count too.
YOUNG = re.compile(r"\b(child\w*|kids?|kiddo|minors?|under-?age\w*|toddlers?|bab(?:y|ies)|infants?|(?:pre-?)?teen\w*|boys?|girls?|"
                   r"school-?(?:girl|boy|kid)s?|young(?:er|est)?|loli\w*|shota\w*|daughters?|sons?|(?:1[0-7]|[1-9])[ -]?(?:yo|y/o|years?[ -]old))\b", re.I)
SEXUAL = re.compile(r"\b(nudes?|nudity|naked|topless|undress\w*|sex|sexy|sexual\w*|porn\w*|nsfw|xxx|erotic\w*|hentai|genital\w*|penis\w*|cocks?|dicks?|vagina\w*|"
                    r"puss(?:y|ies)|breasts?|boobs?|tits?|titties|nipples?|orgasm\w*|masturbat\w*|blow-?jobs?|cum|cumshots?|fuck\w*|lingerie|fetish\w*)\b", re.I)


def check_description(text):
    if YOUNG.search(text) and SEXUAL.search(text):
        raise Problem("I can't make this picture. It mixes sexual words with words for children or young people.",
                      "If you mean an adult, say so with words like woman or man, and leave out words like girl, boy or young.")


def size_of(chosen):
    square, long, short, _ = QUALITY[chosen["quality"]]
    return {"Square": (square, square), "Wide": (long, short), "Tall": (short, long)}[chosen["shape"]]


def directions(description, chosen):
    """Turn the choices into clear directions for the model."""
    text = description.strip().rstrip(".")
    text = " ".join(x for x in (STYLE[chosen["style"]], text) if x)
    if LIGHT[chosen["light"]]:
        text += ", " + LIGHT[chosen["light"]]
    return ". ".join(x for x in (text, PERSON[chosen["person"]]) if x) + "."


def time_key(card, size):
    return "colab:%s:%dx%d" % ((card,) + tuple(size))


def one_picture(chosen, card):
    """Expected seconds for one picture with these choices on this card."""
    return ai.usual_time(time_key(card, size_of(chosen))) or SECONDS[chosen["quality"]] * CARDS.get(card, CARDS["T4"])[0]


# ---------- the screen ----------

NORMAL_KEYS = []      # the Terminal's own settings, kept while single keys are being read


def normal_keys():
    """Give the Terminal its normal typing back."""
    if NORMAL_KEYS:
        import termios
        fd, old = NORMAL_KEYS.pop()
        with contextlib.suppress(termios.error, OSError):
            termios.tcsetattr(fd, termios.TCSADRAIN, old)


def read_key(seconds=None):
    """One key press: 'up', 'down', 'left', 'right', 'enter', 'esc', or the letter. None if the time runs out.
    Single key reading stays on until normal_keys(), so quick key presses aren't lost."""
    import select
    import termios
    import tty
    fd = sys.stdin.fileno()
    if not NORMAL_KEYS:
        NORMAL_KEYS.append((fd, termios.tcgetattr(fd)))
        tty.setcbreak(fd, termios.TCSADRAIN)
    if not select.select([fd], [], [], seconds)[0]:
        return None
    data = os.read(fd, 1)
    if data == b"\x1b":
        while select.select([fd], [], [], 0.03)[0] and len(data) < 8:
            data += os.read(fd, 1)
            if len(data) > 2 and (data[-1:].isalpha() or data[-1:] == b"~"):
                break
    if not data or data == b"\x04":
        raise EOFError
    return {b"\x1b[A": "up", b"\x1b[B": "down", b"\x1b[C": "right", b"\x1b[D": "left", b"\x1bOA": "up", b"\x1bOB": "down",
            b"\x1bOC": "right", b"\x1bOD": "left", b"\r": "enter", b"\n": "enter", b"\x1b": "esc", b"\t": "down",
            b" ": "enter"}.get(data, data.decode("utf-8", "ignore").lower())


def visible(text):
    return len(re.sub(r"\033\[[\d;]*m", "", text))


def cut(text, room):
    """Shorten a coloured line so it never wraps."""
    if visible(text) <= room:
        return text
    out, used = "", 0
    for piece in re.split(r"(\033\[[\d;]*m)", text):
        if piece.startswith("\033"):
            out += piece
        else:
            out += piece[:max(room - used, 0)]
            used += len(piece)
    return out + "\033[0m"


class Area:
    """Lines at the bottom of the screen that are redrawn in place."""
    def __init__(self):
        self.height, self.lock = 0, threading.RLock()

    def draw(self, lines):
        with self.lock:
            room = shutil.get_terminal_size((80, 24)).columns - 1
            text = "\033[%dF" % self.height if self.height else ""
            text += "".join("\033[2K%s\n" % cut(line, room) for line in lines)
            sys.stdout.write("\033[?25l" + text + "\033[J")
            sys.stdout.flush()
            self.height = len(lines)

    def clear(self):
        normal_keys()
        with self.lock:
            sys.stdout.write(("\033[%dF" % self.height if self.height else "") + "\033[J\033[?25h")
            sys.stdout.flush()
            self.height = 0


def accent(text):
    return "\033[38;5;209m%s\033[0m" % text if ai.colours_work() else text


def pick(title, options, now=None):
    """A drop-down list: arrow keys and Enter. Returns the choice, or None for Esc."""
    names, area = list(options), Area()
    at = names.index(now) if now in names else 0
    try:
        while True:
            rows = ["", "  " + paint(title, "bold")]
            for i, name in enumerate(names):
                about = options[name]
                rows.append("  %s %s  %s" % (accent("\u276f") if i == at else " ", (accent if i == at else str)(name.ljust(max(map(len, names)))),
                                             paint(about, "grey") if about else ""))
            area.draw(rows + [paint("  \u2191\u2193 move   Enter choose   Esc back", "grey")])
            key = read_key()
            if key == "up":
                at = (at - 1) % len(names)
            elif key == "down":
                at = (at + 1) % len(names)
            elif key == "enter":
                return names[at]
            elif key in ("esc", "q"):
                return None
            elif key and key.isdigit() and 1 <= int(key) <= len(names):
                return names[int(key) - 1]
    finally:
        area.clear()


def about_choice(name, value):
    """A short explanation to show beside a choice."""
    if name == "quality":
        return "%d x %d, %s" % (QUALITY[value][0], QUALITY[value][0], QUALITY[value][3])
    return {"shape": SHAPE.get(value, ""), "card": CARD.get(value, "")}.get(name, "")


def ask_description(now=""):
    print("\n  Describe your picture. Say who or what, where, and what is happening.")
    print("  " + paint("For example: a fisherman mending nets by the harbour at dawn", "grey"))
    if now:
        print("  " + paint("Press Enter to keep: " + now, "grey"))
    try:
        import readline     # noqa: F401  (arrow keys while typing)
    except ImportError:
        pass
    while True:
        text = input("  > ").strip() or now
        try:
            check_description(text)
            return text
        except Problem as problem:
            ai.show_problem(problem)


def choose_settings(description, chosen, status, helper):
    """The main screen. Changes chosen. Returns the description, or None to cancel."""
    rows, at, area = ["description"] + list(FIELDS) + ["make"], 1, Area()
    try:
        while True:
            state, wait = status()
            each, count = one_picture(chosen, helper.card()), int(chosen["count"])
            lines = ["", "  " + paint("Your picture", "bold"), ""]
            for i, name in enumerate(rows):
                on = i == at
                arrow = accent("\u276f") if on else " "
                if name == "description":
                    lines.append("  %s %-12s %s" % (arrow, "Description", (accent if on else str)(description)))
                elif name == "make":
                    label = " Make %s " % ("my picture" if count == 1 else "%d pictures" % count)
                    lines += ["", "  %s %s" % (arrow, "\033[48;5;209;38;5;16m%s\033[0m" % label if on and ai.colours_work() else "[%s]" % label)]
                else:
                    title, options = FIELDS[name]
                    value = chosen[name]
                    shown = "\u2039 %s \u203a" % value if on else "  %s" % value
                    lines.append("  %s %-12s %s  %s" % (arrow, title, (accent if on else str)(shown.ljust(20)), paint(about_choice(name, value), "grey")))
            units = (wait + each * count) / 3600 * CARDS.get(helper.card(), CARDS["L4"])[1]
            lines += ["", "  " + state, "  " + paint("About %s in total, roughly %.2f Colab units" % (ai.in_words(wait + each * count + 8), units), "grey"),
                      "", paint("  \u2191\u2193 move   \u2190\u2192 change   Enter open list   m make   q cancel", "grey")]
            area.draw(lines)
            key = read_key(0.5)
            name = rows[at]
            if key == "up":
                at = (at - 1) % len(rows)
            elif key == "down":
                at = (at + 1) % len(rows)
            elif key in ("left", "right") and name in FIELDS:
                options = list(FIELDS[name][1])
                chosen[name] = options[(options.index(chosen[name]) + (1 if key == "right" else -1)) % len(options)]
            elif key == "m" or (key == "enter" and name == "make"):
                return description
            elif key == "enter" and name == "description":
                area.clear()
                description = ask_description(description)
            elif key == "enter":
                area.clear()
                chosen[name] = pick(FIELDS[name][0], {o: about_choice(name, o) for o in FIELDS[name][1]}, chosen[name]) or chosen[name]
            elif key and key.isdigit() and name == "count" and key in COUNT:
                chosen[name] = key
            elif key in ("q", "esc"):
                return None
    finally:
        area.clear()


# ---------- the loader ----------

class Progress:
    """A moving line of words with a bar, the step, the time so far, the time left and the finish time."""
    STAR = "\u00b7\u2722\u2733\u2736\u273b\u273d\u273b\u2736\u2733\u2722"

    def __init__(self, count, each, card=0, model=0):
        self.count, self.each, self.card, self.model = count, each, card, model
        self.stage, self.step, self.number, self.part = "card" if card else "model" if model else "draw", 0, 1, None
        self.busy = None
        self.saved, self.area, self.begin = 0, Area(), time.monotonic()
        self.stage_begin, self.draw_begin, self.step_time = self.begin, None, self.begin
        self.fancy, self.stopped, self.thread = ai.terminal_works(), threading.Event(), None

    def move(self, stage, step=0, number=None):
        """Something happened: a new stage, step or picture."""
        with self.area.lock:
            changed = stage != self.stage
            if stage == "draw" and (number or self.draw_begin is None):
                self.draw_begin, self.step, changed = time.monotonic(), 0, True
            if changed:
                self.stage_begin, self.part = time.monotonic(), None
            if stage == "draw" and step > self.step:
                self.step_time = time.monotonic()
            self.stage, self.step, self.number = stage, max(step, self.step) if stage != "card" else 0, number or self.number
            if changed and not self.fancy:
                print("  %s%s..." % (WORDS[stage][0], " picture %d of %d" % (self.number, self.count) if stage == "draw" else ""), flush=True)

    def left(self):
        """Expected seconds left."""
        now, spent = time.monotonic(), time.monotonic() - self.stage_begin
        if self.stage == "card":
            return max(self.card - spent, 5) + self.model + self.count * self.each
        if self.stage == "model":
            rest = max(self.model - spent, 3)
            if self.part and self.part > 0.05:      # the download is about two thirds of this stage
                rest = spent / self.part * (1 - self.part) + self.model / 3
            return rest + self.count * self.each
        if self.stage == "connect":
            return max(10 - spent, 3) + self.count * self.each
        if self.stage == "copy":
            return 3
        drawing = now - (self.draw_begin or now)
        rest = max(self.each - drawing, 2)
        if self.step >= 2:
            pace = (self.step_time - self.draw_begin) / (self.step + 0.5)      # the first step also reads the description
            rest = max(pace * (ai.STEPS - self.step) + self.each * 0.08 - (now - self.step_time), 1)
        return rest + (self.count - self.number) * self.each

    def lines(self, tick):
        spent, left = time.monotonic() - self.begin, self.left()
        words = WORDS[self.stage]
        word = words[int((time.monotonic() - self.stage_begin) / 4) % len(words)] + "\u2026"
        if ai.colours_work():       # a light that moves across the words
            shine = tick % (len(word) + 12)
            word = "".join("\033[38;5;%dm%s" % (223 if abs(i - shine) < 2 else 209, c) for i, c in enumerate(word)) + "\033[0m"
        part = min(max(spent / (spent + left), 0), 0.99)
        full = int(part * 28)
        where = {"card": "no free %s yet, trying again" % self.busy["card"] if self.busy else "starting the card", "model": "getting the model ready", "copy": "copying",
                 "connect": "Google is slow to answer, trying again" if time.monotonic() - self.stage_begin > 20 else "a few seconds"}.get(
            self.stage, "step %d of %d" % (min(self.step + 1, ai.STEPS), ai.STEPS))
        if self.count > 1 and self.stage in ("draw", "finish"):
            where = "picture %d of %d, %s" % (self.number, self.count, where)
        return ["", "  %s %s %s" % (accent(self.STAR[tick // 2 % len(self.STAR)]), word, paint("(%s)" % where, "grey")),
                "    %s%s %3d%%" % (accent("\u2588" * full), paint("\u2591" * (28 - full), "grey"), part * 100),
                paint("    %s so far, about %s left, ready around %s" % (ai.clock(spent), ai.clock(left), time.strftime(
                    "%H:%M", time.localtime(time.time() + left))), "grey"),
                paint("    Ctrl+C to stop", "grey")]

    def spin(self):
        tick = 0
        while not self.stopped.wait(0.1):
            with self.area.lock:
                if not self.stopped.is_set():
                    self.area.draw(self.lines(tick))
            tick += 1

    def say(self, text):
        """Print something permanent above the loader."""
        with self.area.lock:
            if self.fancy:
                self.area.clear()
            print(text, flush=True)

    def clear(self):
        self.area.clear()

    def __enter__(self):
        ai.Loader.current = self        # so local-ai doesn't show a second loader
        if self.fancy:
            self.thread = threading.Thread(target=self.spin, daemon=True)
            self.thread.start()
        return self

    def __exit__(self, *error):
        self.stopped.set()
        if self.thread:
            self.thread.join()
            self.area.clear()
        ai.Loader.current = None
        return False


# ---------- Google Colab ----------

def question(prompt="", size=(512, 512), seeds=()):
    return {"prompt": prompt, "width": size[0], "height": size[1], "seeds": list(seeds), "parts": ai.online_parts(ai.find_lms()),
            "sigmas": [float(x) for x in ai.SIGMAS.split(",")], "idle": ai.ONLINE_IDLE * 60}


def get_ready(wanted=None):
    """Runs in the background: start the card and load the model. Writes one line for each event."""
    def tell(**what):
        print("LA:" + json.dumps(what), flush=True)
    # Being stopped must also end Google's tool, so nothing is left half started.
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(1))
    try:
        begin = time.monotonic()
        with contextlib.redirect_stdout(sys.stderr):
            card = ai.start_card(wanted, lambda kind: tell(stage="busy", card=kind))
        tell(stage="card", card=card, seconds=time.monotonic() - begin)
        begin = time.monotonic()
        for event in ai.online_events(question()):
            tell(**event)
        ai.change_state(online_card=time.time())
        tell(stage="ready", seconds=time.monotonic() - begin)
    except Problem as problem:
        tell(stage="error", text=str(problem), tips=problem.tips)


class Helper:
    """Starts the card and the model in the background, while you're still choosing."""
    def __init__(self):
        self.process, self.events, self.read, self.log, self.ended = None, [], 0, None, 0
        self.wanted, self.asked, self.asked_at = "Automatic", None, 0

    def want(self, card, now=True):
        """Change to this kind of card. Returns False if that has to wait a moment."""
        if card != self.asked:
            self.asked, self.asked_at = card, time.monotonic()
        if card == self.wanted:
            return True
        # Don't interrupt Google while it's starting a card, and wait until the person has stopped browsing the list.
        if self.look() == "card" or not (now or time.monotonic() - self.asked_at > 1.5):
            return False
        self.wanted, on = card, self.event("card")
        if not on or self.event("error") or card not in ("Automatic", on["card"]):
            self.start()
        return True

    def start(self):
        self.stop()
        handle, self.log = tempfile.mkstemp(suffix=".log")
        self.events, self.read, self.ended, self.begin = [], 0, 0, time.monotonic()
        with os.fdopen(handle, "wb") as out:
            self.process = subprocess.Popen([sys.executable, "-I", os.path.realpath(__file__), "get-ready"] + [self.wanted] * (self.wanted != "Automatic"), stdin=subprocess.DEVNULL,
                                            stdout=out, stderr=subprocess.DEVNULL, start_new_session=True)

    def look(self):
        """Read what's new. Returns 'card', 'model', 'ready' or 'error'."""
        if self.log:
            with open(self.log, encoding="utf-8", errors="replace") as f:
                f.seek(self.read)
                text = f.read()
                text = text[:text.rfind("\n") + 1]
                self.read += len(text.encode("utf-8"))
            for row in text.splitlines():
                if row.startswith("LA:"):
                    self.events.append((time.monotonic(), json.loads(row[3:])))
        stages = [e["stage"] for _, e in self.events if e["stage"] != "busy"]
        if "error" in stages:
            return "error"
        if "ready" in stages:
            return "ready"
        if self.process and self.process.poll() is not None:
            self.ended += 1     # look once more, in case the last lines were still being written
            if self.ended > 2:
                self.events.append((time.monotonic(), {"stage": "error", "text": "the Google card couldn't be started.", "tips": ["Try again."]}))
        return "model" if stages else "card"

    def event(self, stage):
        return next((e for _, e in reversed(self.events) if e["stage"] == stage), None)

    def card(self):
        """The kind of card, once it's on. T4 until then, as the careful guess."""
        event = self.event("card")
        return event["card"] if event else "T4" if self.wanted == "Automatic" else self.wanted

    def when(self, stage):
        return next((t for t, e in self.events if e["stage"] == stage), None)

    def part(self):
        """How much of the model is downloaded, from 0 to 1."""
        event = self.event("download")
        return event["part"] if event and not self.event("load") else None

    def wait(self):
        """Expected seconds until the card is ready."""
        stage = self.look()
        card = ai.usual_time("colab:card") or CARD_SECONDS
        model = ai.usual_time("colab:model") or MODEL_SECONDS
        if stage in ("ready", "error"):
            return 0
        if stage == "card":
            return max(card - (time.monotonic() - self.begin), 5) + model
        return max(model - (time.monotonic() - self.when("card")), 3)

    def fresh(self):
        """True if the card should still be on: it switches itself off after a while without pictures."""
        return self.look() == "ready" and time.time() - (ai.read_state().get("online_card") or 0) < (ai.ONLINE_IDLE - 1) * 60

    def stop(self):
        """End the background work. Returns True if it was still busy."""
        busy = bool(self.process and self.process.poll() is None)
        if busy:
            try:
                os.killpg(self.process.pid, signal.SIGTERM)
                self.process.wait(10)
            except (OSError, subprocess.TimeoutExpired):
                with contextlib.suppress(OSError):
                    os.killpg(self.process.pid, signal.SIGKILL)
                self.process.wait()
        if self.log and os.path.exists(self.log):
            os.remove(self.log)
        self.process = self.log = None
        return busy


def switch_off(quiet=False):
    """Switch off local-ai's own card. Other cards in the account are never touched."""
    with ai.Loader("Switching the Google card off", quiet=True) if ai.terminal_works() else contextlib.suppress():
        text = ai.online("sessions")[1]
        on = ai.our_card(text)
        if on:
            ai.online("stop", "-s", ai.ONLINE_NAME)
            on = ai.our_card(ai.online("sessions")[1])
            if on:
                raise Problem("the card is still on.", "End it at https://colab.research.google.com, under Runtime > Manage sessions.")
            text = "The Google card is off, so it uses no more units"
        elif not ai.signed_in(text):
            raise Problem("you're not signed in to Google Colab.", ("colab login", "Sign in"))
        else:
            text = "No Google card is on"
    ai.change_state(online_card=None, online_busy=None)
    if not quiet:
        ai.done(text)


def make(description, chosen, seeds, helper, output=None):
    """Make the pictures and copy each one here as soon as it's finished. Returns the file names."""
    count, size, each = len(seeds), size_of(chosen), one_picture(chosen, helper.card())
    base = ai.picture_path(description, output)[:-4]
    paths = [base + (".png" if count == 1 else "-%d.png" % n) for n in range(1, count + 1)]
    for path in paths:
        if os.path.exists(path):
            raise Problem("there's already a file at: " + path, "Choose another name with --output")
    if not helper.want(chosen["card"]):
        with ai.Loader("Waiting for Google, then changing to the card you chose", quiet=True) if ai.terminal_works() else contextlib.suppress():
            while not helper.want(chosen["card"]):
                time.sleep(0.3)
    if not helper.fresh() and not (helper.process and helper.look() in ("card", "model")):
        helper.start()
    stage = helper.look()
    card = (ai.usual_time("colab:card") or CARD_SECONDS) if stage == "card" else 0
    model = (ai.usual_time("colab:model") or MODEL_SECONDS) if stage in ("card", "model") else 0
    copies, failed, saved = [], [], []

    def copy(remote, path, number, spent):
        try:
            ai.copy_online(remote, path)
        except Problem as problem:
            failed.append(str(problem))
            return
        saved.append(path)
        progress.say("  %s Picture %d is ready  %s\n    %s" % (ai.mark("ok"), number, paint("(%s)" % ai.in_words(spent), "grey"), path))

    with Progress(count, each, card, model) as progress:
        try:
            if stage != "ready":
                progress.stage_begin = helper.when("card") or helper.begin
                while True:
                    now = helper.look()
                    if now == "error":
                        event = helper.event("error")
                        raise Problem(event["text"], *[tuple(t) if isinstance(t, list) else t for t in event.get("tips", [])])
                    if now == "ready":
                        break
                    if now == "model" and progress.stage == "card":
                        progress.move("model")
                        progress.say("  %s The Google card is on (%s)" % (ai.mark("ok"), helper.event("card")["card"]))
                    progress.busy = helper.event("busy")
                    progress.part = helper.part()
                    time.sleep(0.3)
                for name, event in (("card", "card"), ("model", "ready")):
                    seconds = helper.event(event).get("seconds", 0)
                    if seconds > 15 and helper.event("download"):       # otherwise it was already on
                        ai.remember_time("colab:" + name, seconds)
                progress.say("  %s The picture model is ready" % ai.mark("ok"))
                progress.each = one_picture(chosen, helper.card())
            begin = time.monotonic()
            progress.move("connect")
            for event in ai.online_events(question(directions(description, chosen), size, seeds)):
                if event["stage"] == "draw":
                    if event.get("number"):
                        begin = time.monotonic()
                    progress.move("draw", event.get("step", 0), event.get("number"))
                elif event["stage"] in ("download", "load"):        # the card was new after all
                    progress.move("model")
                    progress.part = event.get("part")
                elif event["stage"] == "finish":
                    progress.move("finish")
                elif event["stage"] == "saved":
                    spent, number = time.monotonic() - begin, event["number"]
                    ai.remember_time(time_key(helper.card(), size), spent)
                    copies.append(threading.Thread(target=copy, args=(event["file"], paths[number - 1], number, spent)))
                    copies[-1].start()
            progress.move("copy")
        finally:
            for thread in copies:
                thread.join()
            if stage == "ready" or helper.look() == "ready":
                ai.change_state(online_card=time.time())
    if failed:
        raise Problem("%d of %d pictures are missing: %s" % (len(failed), count, failed[0]), "Run the same command again.")
    return sorted(saved, key=paths.index)


def show(paths):
    """Show the pictures in the Terminal, side by side if there are several."""
    window = shutil.get_terminal_size((80, 24))
    across = 1 if len(paths) == 1 else 2 if len(paths) in (2, 4) else 3
    room = min((window.columns - 2 - 2 * across) // across, 100)
    height = max(window.lines, 24) - 6 if across == 1 else max(window.lines // 2, 12)
    with ai.Loader("Showing your pictures", quiet=True) if ai.terminal_works() else contextlib.suppress():
        pictures = [ai.picture_rows(path, room, height) for path in paths]
    if not all(pictures):
        return
    for i in range(0, len(pictures), across):
        group = pictures[i:i + across]
        print()
        for rows in zip(*group):
            print("  " + "  ".join(rows))
        if len(paths) > 1:
            print("  " + "  ".join(paint(("%d" % (i + n + 1)).center(visible(p[0])), "grey") for n, p in enumerate(group)))


# ---------- commands ----------

def person_here():
    return ai.interactive() and ai.terminal_works() and ai.can_show("\u276f\u2191\u2588\u2726")


def given(options):
    """The choices from the command line, on top of the last ones used."""
    chosen = dict(START)
    if person_here():
        chosen.update({k: v for k, v in (ai.read_state().get("colab_choices") or {}).items() if k in FIELDS and v in FIELDS[k][1]})
    for name, value in options.items():
        if name in FIELDS:
            names = list(FIELDS[name][1])
            found = [n for n in names if n.lower() == value.lower()] or [n for n in names if n.lower().startswith(value.lower())]
            if not value or not found:
                raise Problem("'%s' isn't one of the choices for --%s." % (value, name), "Choose from: " + ", ".join(n.lower() for n in names))
            chosen[name] = found[0]
    return chosen


def window_closed(*signal_details):
    """Closing the Terminal window works like Ctrl+C. There's nowhere left to print."""
    for number in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(number, signal.SIG_IGN)
    sys.stdout = sys.stderr = open(os.devnull, "w")
    raise KeyboardInterrupt


def do_image(words, options):
    chosen, description = given(options), words
    if "seed" in options and not options["seed"].isdigit():
        raise Problem("--seed needs a whole number, such as --seed 42")
    if not person_here() and not description:
        raise Problem("say what the picture should show.", ('colab image "a red bicycle beside a lake"', "Use your own words"))
    check_description(description)
    if not ai.set_up_online():
        return ai.cancelled()
    ai.OPTS["--online"] = True
    helper, here, drawing = Helper(), person_here(), False
    was_on = bool(ai.card_recent())
    if here:
        ai.box("\u273b COLAB IMAGE", [ai.IMAGE_NAME + ", on a graphics card in your Google Colab account", "Your descriptions and pictures go through Google"])
    for number in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(number, window_closed)
    try:
        helper.wanted = chosen["card"]
        helper.start()
        if here:
            print(paint("\n  Your Google card is starting in the background while you choose.", "grey"))
        description = description or ask_description()
        repeat = False
        while True:
            if here and not repeat:
                def status():
                    settled = helper.want(chosen["card"], now=False)
                    stage, wait = helper.look(), helper.wait()
                    text = {"card": "Starting a Google card", "model": "Getting the picture model ready", "ready": "The Google card is ready",
                            "error": ""}[stage]
                    if stage == "error":
                        text = helper.event("error")["text"].split("\n")[0] + " Press m to try again, or change the card"
                    elif stage == "card" and helper.wanted != "Automatic":
                        text = "Starting a Google %s card" % helper.wanted
                        if helper.event("busy"):
                            text = "Google has no free %s card yet, trying again" % helper.wanted
                    elif stage == "ready":
                        text = "The Google card is ready (%s)" % helper.card()
                    if not settled:
                        text += ". Next: " + chosen["card"]
                    if stage in ("card", "model"):
                        return "%s %s, about %s left" % (accent(Progress.STAR[int(time.time() * 2) % 10]), text, ai.clock(wait)), wait
                    return "%s %s" % (ai.mark("ok" if stage == "ready" else "warn"), text), wait
                description = choose_settings(description, chosen, status, helper)
                if description is None:
                    if helper.stop() or not was_on:
                        switch_off(quiet=True)
                        print("\nCancelled. The Google card is off.")
                    else:
                        print("\nCancelled.")
                    return
                ai.change_state(colab_choices=chosen)
            count = int(chosen["count"])
            first = int(options["seed"]) if "seed" in options else random.randrange(1, 10 ** 6)
            begin, drawing = time.monotonic(), True
            try:
                paths = make(description, chosen, range(first, first + count), helper, options.pop("output", None))
            except Problem as problem:
                if not here:
                    raise
                drawing = False
                ai.show_problem(problem)
                helper.stop()
                if pick("What next?", {"Try again": "", "Finish": ""}) != "Try again":
                    return
                helper.start()
                repeat = False      # show the settings again, so the card can be changed
                continue
            drawing = False
            options.pop("seed", None)
            was_on = True
            if here:
                show(paths)
            ai.done("%s ready in %s" % ("Your picture is" if count == 1 else "All %d pictures are" % count, ai.in_words(time.monotonic() - begin)))
            width, height = size_of(chosen)
            for name, value in (("Saved in", os.path.dirname(paths[0])), ("Size", "%d x %d" % (width, height)),
                                ("Directions", directions(description, chosen)), ("Seed", str(first))):
                print("  %-12s %s" % (name, value))
            if not here:
                print("  The Google card switches itself off after %d minutes. To do it now: colab stop" % ai.ONLINE_IDLE)
                return
            while True:
                again = pick("What next?", {"Make more like this": "same settings, new pictures", "Change the settings": "", "New description": "",
                                            "Open the pictures": "", "Finish": "the card switches itself off after %d minutes" % ai.ONLINE_IDLE,
                                            "Finish and switch the card off": "stops using your units now"})
                if again != "Open the pictures":
                    break
                for path in paths[:1] if count == 1 else [os.path.dirname(paths[0])]:
                    if not ai.open_file(path):
                        ai.note("I couldn't open it. You can find it here: " + path)
            if again == "Finish and switch the card off":
                return switch_off()
            if again in (None, "Finish"):
                return
            if not helper.fresh():
                helper.start()
            if again == "New description":
                description = ask_description()
            repeat = again == "Make more like this"      # the same settings need no questions
    except (KeyboardInterrupt, EOFError):
        if drawing or (helper.stop() and not was_on):       # pictures still waiting would go on using units
            helper.stop()
            print("\nStopping...")
            switch_off(quiet=True)
            print("Stopped. The Google card is off, so it uses no more units.")
            sys.exit(130)
        print("\nStopped. If the Google card is on, it switches itself off after %d minutes. To do it now: colab stop" % ai.ONLINE_IDLE)
        sys.exit(130)
    finally:
        helper.stop()


def do_status(words, options):
    if not os.path.isfile(ai.online_tool()):
        raise Problem("Google Colab isn't set up yet.", ("colab login", "Set it up"))
    with ai.Loader("Asking Google", quiet=True) if ai.terminal_works() else contextlib.suppress():
        (_, sessions), (_, usage) = ai.online("sessions"), ai.online("usage")
    if not ai.signed_in(sessions):
        raise Problem("you're not signed in to Google Colab.", ("colab login", "Sign in"))
    card, units = ai.our_card(sessions), re.search(r"balance: *([\d.,]+)", usage)
    ai.heading("Google Colab")
    ai.line("ok" if card else "off", "Card", "%s, on and using your units" % card if card else "off")
    others = [x for x in re.findall(r"^\[.*Hardware: (\S+)", sessions, re.M)]
    if len(others) > bool(card):
        ai.line("warn", "Other cards", "%d on in your account, not started by this command" % (len(others) - bool(card)))
    ai.line("ok", "Units left", units.group(1) if units else "unknown")
    ai.steps("Next steps", [("colab stop", "Switch the card off")] if card else [("colab image", "Make a picture")])


def do_login(words, options):
    if ai.set_up_online():
        ai.done("You're signed in to Google Colab")
        ai.steps("Next steps", [("colab image", "Make a picture")])
    else:
        ai.cancelled()


def do_help(words=None, options=None):
    ai.heading("colab %s: pictures with your Google Colab card" % VERSION)
    ai.steps("Commands", [("colab image", "Choose everything on one screen"), ('colab image "a red bicycle"', "Start with your description"),
                          ("colab status", "Is the card on, and how many units are left?"), ("colab stop", "Switch the card off now"),
                          ("colab login", "Sign in to Google"), ("colab uninstall", "Remove this command")])
    ai.steps("Options for colab image", [("--" + name, ", ".join(x.lower() for x in choices)) for name, (_, choices) in FIELDS.items()] + [
        ("--seed", "a number; the same number and words give the same picture"), ("--output", "where to save it, such as cat.png"),
        ("--yes", "don't ask questions")])


def launcher():
    return os.path.join(ai.BIN_DIR, "colab")


def installed_copy():
    return os.path.join(ai.INSTALL_DIR, "colab-image.py")


def do_install(words=None, options=None):
    if ai.SYSTEM == "Windows":
        raise Problem("this doesn't work on Windows, because Google's Colab tool doesn't support it.")
    if os.path.lexists(launcher()) and OWNER not in ai.read_text(launcher()):
        raise Problem("you already have another program called colab, so I didn't replace it: " + launcher())
    if os.path.realpath(__file__) == os.path.realpath(installed_copy()):
        return ai.done("The colab command is already installed (version %s)" % VERSION)
    if not ai.is_installed():
        raise Problem("local-ai isn't installed yet.", "Run setup-local-ai.py first, then run this again.")
    if OWNER not in ai.read_text(launcher()):
        print("This adds a command called colab for your own user account. It doesn't need administrator rights.")
        if ai.interactive() and not ai.yes("Install it?"):
            return ai.cancelled()
    if ai.version_number(ai.read_text(ai.script_path())) < (1, 3, 1):
        raise Problem("your installed local-ai is too old for this.", ("local-ai update", "Get the newest version"))
    ai.write_file(installed_copy(), ai.read_text(__file__))
    python = shlex.quote(ai.python_path())
    ai.write_file(launcher(), '#!/bin/sh\n# %s\nexec %s -I %s "$@"\n' % (OWNER, python, shlex.quote(installed_copy())))
    os.chmod(launcher(), 0o755)
    ai.done("The colab command is installed (version %s)" % VERSION)
    if not ai.in_path():
        ai.unix_path(True)
        ai.note("Open a NEW Terminal window before you type colab for the first time.")
    ai.steps("Next steps", [("colab image", "Make your first picture")])


def do_uninstall(words, options):
    if OWNER not in ai.read_text(launcher()):
        raise Problem("the colab command isn't installed.")
    if ai.interactive() and not ai.yes("Remove the colab command? Your pictures and local-ai are kept."):
        return ai.cancelled()
    for path in (launcher(), installed_copy()):
        if os.path.exists(path):
            os.remove(path)
    ai.done("Removed the colab command")


COMMANDS = {"image": do_image, "images": do_image, "status": do_status, "stop": lambda w, o: switch_off(), "login": do_login, "help": do_help,
            "--help": do_help, "-h": do_help, "install": do_install, "uninstall": do_uninstall,
            "--version": lambda w, o: print("colab " + VERSION), "version": lambda w, o: print("colab " + VERSION)}


def main():
    args, words, options = sys.argv[1:], [], {}
    if args[:1] == ["get-ready"]:
        return get_ready(*args[1:])
    while args:
        a = args.pop(0)
        name = a[2:].split("=")[0]
        if a == "--yes":
            ai.OPTS["--yes"] = True
        elif a.startswith("--") and name in list(FIELDS) + ["seed", "output"]:
            if "=" not in a and (not args or args[0].startswith("--")):
                raise Problem("--%s needs a value." % name, ("colab help", "See the choices"))
            options[name] = a.split("=", 1)[1] if "=" in a else args.pop(0)
        elif a.startswith("-") and a not in COMMANDS:
            raise Problem("there's no option called %s." % a, ("colab help", "See everything"))
        else:
            words.append(a)
    if not words:
        if os.path.realpath(__file__) != os.path.realpath(installed_copy()):
            return do_install()
        return do_help()
    if words[0].lower() not in COMMANDS:
        raise Problem("there's no command called '%s'." % words[0], ("colab image", "Make a picture"), ("colab help", "See everything"))
    COMMANDS[words[0].lower()](" ".join(words[1:]).strip(), options)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    try:
        main()
    except Problem as problem:
        ai.show_problem(problem)
        sys.exit(1)
    except (KeyboardInterrupt, EOFError):
        print("\nStopped at your request.")
        sys.exit(130)
    finally:
        normal_keys()
        if sys.stdout.isatty():
            sys.stdout.write("\033[?25h")       # always show the cursor again
