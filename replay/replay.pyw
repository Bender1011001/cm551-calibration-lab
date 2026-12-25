"""Windows file-drop entry point. Supply the ROM first and an optional NV file second."""
from pathlib import Path
import sys

from desktop import launch


if __name__ == "__main__":
    # Windowed builds have no stdout. This path uses the same controller as the viewer.
    if sys.argv[1:2] == ["--report"] and len(sys.argv) in (4, 5):
        from desktop import save_new
        from firmware import execute
        from rom_profile import NV_SIZE, ROM_SIZE, read_local
        try:
            rom = read_local(Path(sys.argv[3]), ROM_SIZE, "ROM")
            nv = read_local(Path(sys.argv[4]), NV_SIZE, "configuration") if len(sys.argv) == 5 else None
            save_new(Path(sys.argv[2]), execute(rom, nv))
        except (ValueError, RuntimeError, OSError):
            raise SystemExit(2)
        raise SystemExit(0)
    if len(sys.argv) > 3:
        from tkinter import messagebox
        messagebox.showerror("CM551", "Select one ROM and optionally its configuration.")
        raise SystemExit(2)
    raise SystemExit(launch(*(Path(s) for s in sys.argv[1:])))
