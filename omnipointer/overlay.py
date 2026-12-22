"""Briefly shows a big label on this screen (used by "Identify" in the layout UI)."""
import subprocess
import sys


def show(label: str, seconds: float = 2.5) -> None:
    """Non-blocking: render the overlay in a child process (Tk must own its main thread)."""
    flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
    if getattr(sys, "frozen", False):  # PyInstaller build: the exe re-enters via --omp-overlay
        cmd = [sys.executable, "--omp-overlay", label, str(seconds)]
    else:
        cmd = [sys.executable, "-m", "omnipointer.overlay", label, str(seconds)]
    try:
        subprocess.Popen(cmd, creationflags=flags)
    except OSError:
        pass


def _main(label: str, seconds: float) -> None:
    import tkinter as tk

    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    try:
        root.attributes("-alpha", 0.9)
    except tk.TclError:
        pass
    frame = tk.Frame(root, bg="#1f6feb", padx=48, pady=32)
    frame.pack()
    tk.Label(frame, text=label, fg="white", bg="#1f6feb", font=("Segoe UI", 48, "bold")).pack()
    root.update_idletasks()
    w, h = root.winfo_reqwidth(), root.winfo_reqheight()
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    root.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
    root.after(int(seconds * 1000), root.destroy)
    root.mainloop()


if __name__ == "__main__":
    _main(sys.argv[1] if len(sys.argv) > 1 else "OmniPointer",
          float(sys.argv[2]) if len(sys.argv) > 2 else 2.5)
