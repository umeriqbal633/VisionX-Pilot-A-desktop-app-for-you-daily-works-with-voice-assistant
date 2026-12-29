"""Double-click to start VisionX."""
import subprocess
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
own = here / ".venv" / "Scripts" / "pythonw.exe"
if own.exists() and Path(sys.prefix).resolve() != (here / ".venv").resolve():
    subprocess.Popen([str(own), str(Path(__file__).resolve()), *sys.argv[1:]], cwd=here)   # its own Python has the packages
else:
    sys.path.insert(0, str(here))
    from assistant.main import main
    sys.exit(main(sys.argv[1:]))
