"""Briefly shows a big label on this screen ("Identify" in the layout UI), or a small notice in the corner."""
import subprocess
import sys


def show(label: str, seconds: float = 2.5, small: bool = False) -> None:
    """Non-blocking: render the overlay in a child process (Tk must own its main thread)."""
    flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
    style = ["small"] if small else []
    if getattr(sys, "frozen", False):  # PyInstaller build: the exe re-enters via --omp-overlay
        cmd = [sys.executable, "--omp-overlay", label, str(seconds), *style]
    else:
        cmd = [sys.executable, "-m", "omnipointer.overlay", label, str(seconds), *style]
    try:
        subprocess.Popen(cmd, creationflags=flags)
    except OSError:
        pass


def notify(text: str, seconds: float = 5) -> None:
    """A small notice in the bottom-right corner, e.g. "Received 3 files"."""
    show(text, seconds, small=True)


def _main(label: str, seconds: float, small: bool = False) -> None:
    import tkinter as tk

    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    try:
        root.attributes("-alpha", 0.9)
    except tk.TclError:
        pass
    pad = (20, 14) if small else (48, 32)
    frame = tk.Frame(root, bg="#1f6feb", padx=pad[0], pady=pad[1])
    frame.pack()
    font = ("Segoe UI", 13) if small else ("Segoe UI", 48, "bold")
    tk.Label(frame, text=label, fg="white", bg="#1f6feb", font=font, justify="left",
             wraplength=520 if small else 0).pack()
    root.update_idletasks()
    w, h = root.winfo_reqwidth(), root.winfo_reqheight()
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    x, y = ((sw - w - 24, sh - h - 72) if small else ((sw - w) // 2, (sh - h) // 2))
    root.geometry(f"{w}x{h}+{x}+{y}")
    root.after(int(seconds * 1000), root.destroy)
    root.mainloop()


if __name__ == "__main__":
    _main(sys.argv[1] if len(sys.argv) > 1 else "OmniPointer",
          float(sys.argv[2]) if len(sys.argv) > 2 else 2.5, sys.argv[3:4] == ["small"])
