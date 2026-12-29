"""Run "local-ai setup --yes" for real, as if on a small computer, so it downloads the smallest model (1.3 GB).

Set HOME (and LOCALAPPDATA on Windows) to an empty folder first, so nothing of yours is used or changed.
"""
import importlib.util
import os
import sys

script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "setup-local-ai.py")
spec = importlib.util.spec_from_file_location("local_ai", script)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
real = m.look_at_computer
m.look_at_computer = lambda quiet=False: dict(real(quiet), limit=3.1 * m.GB, card_limit=0)
for stream in (sys.stdout, sys.stderr):
    stream.reconfigure(errors="replace")
sys.argv = ["local-ai"] + (sys.argv[1:] or ["setup", "--yes"])
try:
    m.main()
except m.Problem as problem:
    m.show_problem(problem)
    sys.exit(1)
