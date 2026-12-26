"""The desktop app: run this computer as the hub or join a hub, see the devices, arrange the screens, and add
phones and TVs. The sharing itself runs in the background (runtime.py); this is just the window."""
from __future__ import annotations

import logging
import os
import queue
import socket
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

from . import __version__, autostart, config
from . import android_setup as A
from .crypto import derive_master, generate_code, normalize_code
from .runtime import Runtime, StartError

log = logging.getLogger("omnipointer.gui")

CONTROL_PORT = 47813   # a second launch of the app asks the running one to show its window
MAC = sys.platform == "darwin"
WIN = sys.platform == "win32"
BRAND, GREEN, AMBER, RED, GREY = "#111111", "#1a7f37", "#9a6700", "#cf222e", "#6e7781"
GOLD, MUTED = "#dcb56c", "#a0a0a0"   # the header's lettering on black, as on the website's dark theme
ASSETS = Path(__file__).with_name("assets")
KINDS = {"windows": "Windows", "macos": "Mac", "linux": "Linux", "android": "Android", "firetv": "Fire TV"}
HOME_KEYS = "Control+Option+F1" if MAC else "Ctrl+Alt+F1"
SETTINGS = "app.json"


def _format_code(code: str) -> str:
    norm = normalize_code(code)
    return f"{norm[:5]}-{norm[5:]}" if len(norm) == 10 else norm


def _open_path(path) -> None:
    if WIN:
        os.startfile(path)   # noqa: S606 - a folder of ours
    else:
        subprocess.Popen(["open" if MAC else "xdg-open", str(path)])


# ------------------------------------------------------------------ one copy at a time
def ask_running_app(command: str) -> bool:
    """Whether OmniPointer is already running on this computer; if so it's asked to `command` ("show")."""
    try:
        with socket.create_connection(("127.0.0.1", CONTROL_PORT), timeout=1) as s:
            s.sendall(command.encode() + b"\n")
            s.settimeout(3)
            return s.recv(32).startswith(b"omnipointer")
    except OSError:
        return False


class Control:
    """Listens on this computer only, for a second launch of the app."""

    def __init__(self, on_command, port: int = CONTROL_PORT):
        self.sock = socket.socket()
        if WIN:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", port))
        self.sock.listen(4)
        threading.Thread(target=self._serve, args=(on_command,), name="omp-control", daemon=True).start()

    def _serve(self, on_command):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn:
                try:
                    conn.settimeout(2)
                    line = conn.recv(64).decode("utf-8", "replace").strip()
                    conn.sendall(b"omnipointer\n")
                except OSError:
                    continue
            on_command(line)

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


# ------------------------------------------------------------------ the main window
class App:
    def __init__(self, root, runtime: Runtime, background: bool = False):
        import tkinter as tk

        self.tk = tk
        self.root = root
        self.rt = runtime
        self._inbox = queue.SimpleQueue()
        self._closing = False
        self._starting = False
        self._view = None
        self._layout = None
        self._devices_shown = None
        self._told_still_running = False
        self.snap = {"mode": None}
        self.wizard = None
        self.settings = config.load(SETTINGS)
        if not self.settings and config.load("hub.json").get("code"):
            self.settings = {"mode": "host", "running": True}   # it was the hub before the app existed
        self._build()
        self._drain()
        self._refresh()
        if self.settings.get("running"):
            self.start()
        if background:
            self.hide()
        try:
            autostart.refresh()
        except OSError:
            log.exception("autostart")

    # ---- plumbing
    def post(self, fn):
        """Runs fn on the window's thread (callable from any thread)."""
        self._inbox.put(fn)

    def _drain(self):
        while True:
            try:
                fn = self._inbox.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:
                log.exception("window update")
        if not self._closing:
            self.root.after(50, self._drain)

    def _save(self):
        config.save(SETTINGS, self.settings)

    def px(self, n: float) -> int:
        """n pixels at 100% scale, at this screen's scale."""
        return int(n * self._scale)

    # ---- building
    def _build(self):
        tk = self.tk
        from tkinter import font as tkfont
        from tkinter import ttk

        r = self.root
        self.ttk = ttk
        r.title("OmniPointer")
        self._scale = max(1.0, float(r.tk.call("tk", "scaling")) / (96 / 72))
        r.geometry(f"{self.px(560)}x{self.px(600)}")
        r.minsize(self.px(480), self.px(460))
        style = ttk.Style(r)
        if WIN and "vista" in style.theme_names():
            style.theme_use("vista")
        elif not MAC and "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure("Treeview", rowheight=self.px(24))
        base = tkfont.nametofont("TkDefaultFont")

        def font(factor=1.0, weight="normal", family=None):
            f = base.copy()
            size = base.cget("size")
            f.configure(size=int(round(size * factor)) or size, weight=weight)
            if family:
                f.configure(family=family)
            return f
        self.f_title = font(1.7, "bold")
        self.f_head = font(1.2, "bold")
        self.f_code = font(1.6, "bold", "Consolas" if WIN else "Menlo" if MAC else "DejaVu Sans Mono")
        self.f_dot = font(1.5)
        self.wrap = self.px(470)

        self.icons = {}
        for size in (16, 32, 48, 64, 128):
            p = ASSETS / f"icon-{size}.png"
            if p.exists():
                try:
                    self.icons[size] = tk.PhotoImage(file=str(p))
                except tk.TclError:
                    pass
        if self.icons:
            r.iconphoto(True, *[self.icons[s] for s in sorted(self.icons, reverse=True) if s <= 64])

        head = tk.Frame(r, bg=BRAND, padx=self.px(16), pady=self.px(12))
        head.pack(fill="x", side="top")
        if self.icons:
            want = 48 * self._scale
            self.logo = self.icons[min(self.icons, key=lambda s: abs(s - want))]
            tk.Label(head, image=self.logo, bg=BRAND).pack(side="left")
        words = tk.Frame(head, bg=BRAND)
        words.pack(side="left", padx=self.px(12))
        tk.Label(words, text="OmniPointer", bg=BRAND, fg="white", font=self.f_title).pack(anchor="w")
        tk.Label(words, text="One mouse & keyboard for all your devices", bg=BRAND, fg=GOLD).pack(anchor="w")
        tk.Label(head, text=f"v{__version__}", bg=BRAND, fg=MUTED).pack(side="right", anchor="n")

        foot = ttk.Frame(r, padding=(self.px(16), 0, self.px(16), self.px(12)))
        foot.pack(fill="x", side="bottom")
        self.autostart_var = tk.BooleanVar(value=autostart.is_enabled())
        ttk.Checkbutton(foot, text="Start OmniPointer when I sign in", variable=self.autostart_var,
                        command=self._toggle_autostart).pack(side="left")
        ttk.Button(foot, text="Quit", command=self.quit).pack(side="right")
        ttk.Button(foot, text="Logs", command=lambda: _open_path(config.config_dir() / "logs")).pack(
            side="right", padx=self.px(6))

        self.body = ttk.Frame(r, padding=(self.px(16), self.px(14), self.px(16), self.px(8)))
        self.body.pack(fill="both", expand=True)
        self._build_setup()
        self._build_running()
        self._build_permissions()
        self._show_view("setup")

        r.protocol("WM_DELETE_WINDOW", self.close_window)
        r.protocol("WM_SAVE_YOURSELF", self.quit)   # Windows: signing out, or an installer closing the app
        if MAC:
            r.createcommand("tk::mac::ReopenApplication", self.show)
            r.createcommand("tk::mac::Quit", self.quit)
            r.createcommand("tkAboutDialog", self._about)

    def _muted(self, parent, text="", **kw):
        return self.ttk.Label(parent, text=text, foreground=GREY, wraplength=self.wrap, justify="left", **kw)

    def _build_setup(self):
        tk, ttk = self.tk, self.ttk
        f = self.setup = ttk.Frame(self.body)
        ttk.Label(f, text="How should this computer take part?", font=self.f_head).pack(anchor="w")
        self.mode_var = tk.StringVar(value=self.settings.get("mode") or "host")
        gap = self.px(10)
        ttk.Radiobutton(f, text="Host: this computer is the hub", variable=self.mode_var, value="host",
                        command=self._mode_changed).pack(anchor="w", pady=(gap, 0))
        self._muted(f, "Its mouse and keyboard move across to your other devices, and it shows the Group ID "
                       "that they join with. Pick one computer as the hub.").pack(anchor="w", padx=(self.px(22), 0))
        ttk.Radiobutton(f, text="Join: connect to a hub on another computer", variable=self.mode_var, value="join",
                        command=self._mode_changed).pack(anchor="w", pady=(gap, 0))
        box = self.join_box = ttk.Frame(f, padding=(self.px(22), self.px(6), 0, 0))
        box.pack(anchor="w", fill="x")
        saved = config.load("client.json")
        self.code_var = tk.StringVar(value=self.settings.get("code") or saved.get("code", ""))
        self.host_var = tk.StringVar(value=self.settings.get("host") or saved.get("host", ""))
        self.controller_var = tk.BooleanVar(value=bool(self.settings.get("controller")))
        ttk.Label(box, text="Group ID (shown by the hub)").grid(row=0, column=0, sticky="w")
        self.code_entry = ttk.Entry(box, textvariable=self.code_var, width=18, font=self.f_head)
        self.code_entry.grid(row=1, column=0, sticky="w", pady=(2, self.px(6)))
        ttk.Label(box, text="Hub's IP address (optional: it's found by itself on most networks)").grid(
            row=2, column=0, sticky="w")
        self.host_entry = ttk.Entry(box, textvariable=self.host_var, width=18)
        self.host_entry.grid(row=3, column=0, sticky="w", pady=(2, self.px(6)))
        self.controller_check = ttk.Checkbutton(
            box, text="Use this computer's mouse & keyboard for all devices", variable=self.controller_var)
        self.controller_check.grid(row=4, column=0, sticky="w")
        self.start_btn = ttk.Button(f, text="Start", command=self.start)
        self.start_btn.pack(anchor="w", pady=(self.px(14), 0), ipadx=self.px(12), ipady=self.px(2))
        self.setup_error = ttk.Label(f, foreground=RED, wraplength=self.wrap, justify="left")
        self.setup_error.pack(anchor="w", pady=(self.px(8), 0))
        self._mode_changed()

    def _build_running(self):
        tk, ttk = self.tk, self.ttk
        f = self.running = ttk.Frame(self.body)
        top = ttk.Frame(f)
        top.pack(fill="x")
        self.dot = ttk.Label(top, text="\u25cf", font=self.f_dot)
        self.dot.pack(side="left")
        self.status = ttk.Label(top, text="", font=self.f_head)
        self.status.pack(side="left", padx=(self.px(6), 0))
        code_row = ttk.Frame(f)
        code_row.pack(fill="x", pady=(self.px(10), 0))
        ttk.Label(code_row, text="Group ID").pack(side="left")
        self.code_label = ttk.Label(code_row, text="", font=self.f_code)
        self.code_label.pack(side="left", padx=self.px(10))
        ttk.Button(code_row, text="Copy", command=self._copy_code).pack(side="left")
        self.detail = self._muted(f)
        self.detail.pack(anchor="w", fill="x", pady=(self.px(6), 0))
        buttons = ttk.Frame(f)
        buttons.pack(fill="x", pady=(self.px(12), 0))
        self.arrange_btn = ttk.Button(buttons, text="Arrange screens...", command=self.arrange)
        self.add_btn = ttk.Button(buttons, text="Add a phone or TV...", command=self.add_device)
        self.pause_btn = ttk.Button(buttons, text="Disconnect", command=self.toggle_pause)
        self.stop_btn = ttk.Button(buttons, text="Stop", command=self.stop)
        for b in (self.arrange_btn, self.add_btn, self.pause_btn, self.stop_btn):
            b.pack(side="left", padx=(0, self.px(6)))
        self.devices_box = ttk.LabelFrame(f, text="Devices in this group", padding=self.px(8))
        self.tree = ttk.Treeview(self.devices_box, columns=("kind", "state"), show="tree headings",
                                 height=6, selectmode="none")
        self.tree.heading("#0", text="Device")
        self.tree.heading("kind", text="Type")
        self.tree.heading("state", text="Status")
        self.tree.column("#0", width=self.px(200))
        self.tree.column("kind", width=self.px(80))
        self.tree.column("state", width=self.px(150))
        for tag, color in (("off", GREY), ("here", GREEN)):
            self.tree.tag_configure(tag, foreground=color)
        self.tree.pack(fill="both", expand=True)
        self.devices_box.pack(fill="both", expand=True, pady=(self.px(14), 0))
        self.hint = self._muted(f, f"Bring the pointer back to this computer at any time: {HOME_KEYS}. "
                                   f"Jump to screen N: {HOME_KEYS[:-1]}2 ... 9 (numbers are in Arrange screens).")
        self.hint.pack(anchor="w", pady=(self.px(10), 0))
        self.run_error = ttk.Label(f, foreground=RED, wraplength=self.wrap, justify="left")
        self.run_error.pack(anchor="w")

    def _build_permissions(self):
        ttk = self.ttk
        f = self.perm = ttk.LabelFrame(self.body, text="macOS needs your OK", padding=self.px(10))
        self._muted(f, "In System Settings → Privacy & Security, turn on OmniPointer in each list marked \u2717, so "
                       "it can use this Mac's mouse and keyboard and reach your other devices. Then press Restart "
                       "sharing.").pack(anchor="w")
        self.perm_rows, self._perm_frames = {}, {}
        for name, pane, label in (("Accessibility", "Privacy_Accessibility",
                                   "Accessibility (on newer macOS: Device Control and Data Access)"),
                                  ("Input Monitoring", "Privacy_ListenEvent", "Input Monitoring"),
                                  ("Local Network", "Privacy_LocalNetwork", "Local Network")):
            row = ttk.Frame(f)
            row.pack(fill="x", pady=(self.px(4), 0))
            state = ttk.Label(row, text="", width=3)
            state.pack(side="left")
            ttk.Label(row, text=label).pack(side="left")
            ttk.Button(row, text="Open", command=lambda p=pane: subprocess.Popen(
                ["open", f"x-apple.systempreferences:com.apple.preference.security?{p}"])).pack(side="right")
            self.perm_rows[name] = state
            self._perm_frames[name] = row
        self.restart_btn = ttk.Button(f, text="Restart sharing", command=self.restart)
        self.restart_btn.pack(anchor="w", pady=(self.px(8), 0))
        self._perm_frames["Local Network"].pack_forget()   # shown only while macOS keeps the app off the network
        self._perm_missing = []
        self._perm_check_failed = False
        self._lan_blocked = False

    # ---- views
    def _show_view(self, view):
        if view == self._view:
            return
        for frame in (self.setup, self.running):
            frame.pack_forget()
        (self.setup if view == "setup" else self.running).pack(fill="both", expand=True)
        self._view = view

    def _mode_changed(self):
        state = ["!disabled"] if self.mode_var.get() == "join" else ["disabled"]
        for w in (self.code_entry, self.host_entry, self.controller_check):
            w.state(state)

    def show(self):
        self.root.deiconify()
        self.root.lift()
        try:
            self.root.focus_force()
        except self.tk.TclError:
            pass

    def hide(self):
        if MAC:
            self.root.withdraw()
        else:
            self.root.iconify()

    def close_window(self):
        """The window's close button: OmniPointer keeps sharing in the background."""
        self.hide()
        if not self._told_still_running and not MAC:   # on a Mac, apps keep running in the Dock anyway
            self._told_still_running = True
            from . import overlay
            overlay.notify("OmniPointer keeps running. Open it again from the Start menu, or choose Quit in its "
                           "window.")

    # ---- actions
    def start(self):
        if self._starting:
            return
        mode = self.mode_var.get()
        self.setup_error.configure(text="")
        if mode == "host":
            code = config.load("hub.json").get("code") or generate_code()
            job = self.rt.start_host(code)
        else:
            code = _format_code(self.code_var.get())
            try:
                derive_master(code)
            except ValueError:
                self.setup_error.configure(text="Enter the Group ID shown by the hub, like K7QX2-MZP9A.")
                return
            host = self.host_var.get().strip()
            saved = config.load("client.json")
            saved.update(code=code, host=host)
            config.save("client.json", saved)
            self.code_var.set(code)
            job = self.rt.start_join(code, host or None, self.controller_var.get())
        self._starting = True
        self.start_btn.state(["disabled"])
        fut = self.rt.submit(job)
        fut.add_done_callback(lambda f: self.post(lambda: self._started(f, mode)))
        if MAC:
            self._check_permissions(request=True)

    def _started(self, fut, mode):
        self._starting = False
        self.start_btn.state(["!disabled"])
        err = fut.exception()
        if err:
            if not isinstance(err, StartError):
                log.error("couldn't start", exc_info=err)
            self.settings["running"] = False
            self._save()
            self._show_view("setup")
            self.setup_error.configure(text=str(err) if isinstance(err, StartError) else f"Couldn't start: {err!r}")
            self.show()
            return
        self.settings.update(mode=mode, running=True, code=self.code_var.get(), host=self.host_var.get().strip(),
                             controller=bool(self.controller_var.get()))
        self._save()
        self._refresh(once=True)

    def stop(self):
        self.settings["running"] = False
        self._save()
        fut = self.rt.submit(self.rt.stop())
        fut.add_done_callback(lambda f: self.post(lambda: self._refresh(once=True)))

    def restart(self):
        self.start()

    def toggle_pause(self):
        self.rt.set_paused(not self.snap.get("paused"))

    def arrange(self):
        url = self.snap.get("ui_url")
        if url:
            webbrowser.open(url)

    def add_device(self):
        if self.wizard and self.wizard.alive():
            self.wizard.win.lift()
            return
        self.wizard = AddDevice(self)

    def _copy_code(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.snap.get("code", ""))

    def _toggle_autostart(self):
        try:
            autostart.set_enabled(self.autostart_var.get())
        except OSError as e:
            self.autostart_var.set(not self.autostart_var.get())
            from tkinter import messagebox
            messagebox.showerror("OmniPointer", f"Couldn't change the sign-in setting: {e}")

    def _about(self):
        from tkinter import messagebox
        messagebox.showinfo("OmniPointer", f"OmniPointer {__version__}\nOne mouse & keyboard for all your devices.")

    def quit(self):
        if self._closing:
            return
        self._closing = True
        log.info("quitting")
        if self.wizard and self.wizard.alive():
            self.wizard.win.destroy()
        try:
            self.root.withdraw()
            self.root.update_idletasks()
        except self.tk.TclError:
            pass
        self.rt.close()
        self.root.destroy()

    # ---- keeping the window up to date
    def _refresh(self, once=False):
        if self._closing:
            return
        fut = self.rt.submit(self.rt.snapshot())

        def done(f):
            snap = f.result() if not f.exception() else {"mode": None}
            self.post(lambda: self._render(snap))
        fut.add_done_callback(done)
        if not once:
            self.root.after(1000, self._refresh)

    def _render(self, snap):
        if self._closing:
            return
        self.snap = snap
        mode = snap.get("mode")
        if mode is None:
            if not self._starting:
                self._show_view("setup")
            return
        self._show_view("running")
        self.code_label.configure(text=snap.get("code", ""))
        if mode != self._layout:   # the buttons and lists that fit this mode
            self._layout = mode
            if mode == "host":
                self.arrange_btn.pack(side="left", padx=(0, self.px(6)), before=self.add_btn)
                self.pause_btn.pack_forget()
                self.devices_box.pack(fill="both", expand=True, pady=(self.px(14), 0), before=self.hint)
                self._devices_shown = None
            else:
                self.arrange_btn.pack_forget()
                self.pause_btn.pack(side="left", padx=(0, self.px(6)), before=self.stop_btn)
                self.devices_box.pack_forget()
        if mode == "host":
            self._set_status(GREEN, "Sharing: this computer is the hub")
            self.detail.configure(
                text=("macOS isn't letting OmniPointer on your local network, so your other devices can't find this "
                      "hub by themselves. Turn on OmniPointer in Local Network (below)." if snap.get("lan_blocked") else
                      "On your other computers, open OmniPointer, choose Join and enter this Group ID. For phones "
                      "and TVs, use Add a phone or TV."))
            self._render_devices(snap.get("devices", []))
        else:
            if snap.get("paused"):
                self._set_status(GREY, "Disconnected")
            elif snap.get("connected"):
                self._set_status(GREEN, f"Connected to {snap.get('hub_name') or 'the hub'}")
            else:
                self._set_status(AMBER, "Looking for the hub...")
            hub = snap.get("hub_name")
            if snap.get("lan_blocked") and not snap.get("connected"):
                detail = ("macOS isn't letting OmniPointer on your local network, so it can't find the hub. Choose "
                          "Allow when macOS asks to find devices on local networks, or turn on OmniPointer in "
                          "Local Network (below).")
            elif hub:
                detail = f"Arrange the screens on the hub computer ({hub}), in its OmniPointer window."
            else:
                detail = ("Make sure OmniPointer is running as the hub on another computer on this network, with "
                          "this Group ID. If it isn't found, enter the hub's IP address (Stop, then Start).")
            self.detail.configure(text=detail)
            self.pause_btn.configure(text="Connect" if snap.get("paused") else "Disconnect")
        if MAC:
            blocked = bool(snap.get("lan_blocked"))
            if blocked != self._lan_blocked or self._perm_missing:
                self._lan_blocked = blocked
                self._check_permissions(request=False)

    def _set_status(self, color, text):
        self.dot.configure(foreground=color)
        self.status.configure(text=text)

    def _render_devices(self, devices):
        rows = [(d["id"], d["name"] + (" (this computer)" if d["local"] else ""),
                 KINDS.get(d["platform"], d["platform"]),
                 "Pointer is here" if d["active"] else ("Online" if d["online"] and not d["status"] else
                                                       d["status"].capitalize() if d["online"] else "Offline"),
                 "here" if d["active"] else "on" if d["online"] else "off") for d in devices]
        if rows == self._devices_shown:
            return
        self._devices_shown = rows
        self.tree.delete(*self.tree.get_children())
        for dev_id, name, kind, state, tag in rows:
            self.tree.insert("", "end", iid=dev_id, text=name, values=(kind, state), tags=(tag,))

    def _check_permissions(self, request: bool):
        try:
            from .platforms.macos import missing_permissions
            missing = missing_permissions(request=request)
            self._perm_check_failed = False
        except Exception:
            if not self._perm_check_failed:
                log.exception("checking the macOS permissions")
            self._perm_check_failed = True
            missing = [m for m in self._perm_missing if m != "Local Network"]   # as last known
        if self._lan_blocked:
            missing.append("Local Network")
        self._perm_missing = missing
        for name, label in self.perm_rows.items():
            label.configure(text="\u2717" if name in missing else "\u2713", foreground=RED if name in missing else GREEN)
        if self._lan_blocked:
            self._perm_frames["Local Network"].pack(fill="x", pady=(self.px(4), 0), before=self.restart_btn)
        else:
            self._perm_frames["Local Network"].pack_forget()
        if missing:
            self.perm.pack(fill="x", side="bottom", pady=(self.px(8), 0))
        else:
            self.perm.pack_forget()


# ------------------------------------------------------------------ "Add a phone or TV"
STEPS = {
    "network": [("connect", "Connect to the TV"), ("allow", "Allow on the TV"), ("install", "Install OmniPointer"),
                ("access", "Switch on the pointer and keyboard"), ("join", "Join your group")],
    "wireless": [("tools", "Get Android's adb tool"), ("connect", "Pair and connect"), ("allow", "Allow on the phone"),
                 ("install", "Install OmniPointer"), ("access", "Switch on the pointer and keyboard"),
                 ("join", "Join your group")],
    "usb": [("tools", "Get Android's adb tool"), ("connect", "Connect over USB"), ("allow", "Allow on the phone"),
            ("install", "Install OmniPointer"), ("access", "Switch on the pointer and keyboard"),
            ("join", "Join your group")],
}


class AddDevice:
    def __init__(self, app: App):
        self.app = app
        tk = app.tk
        self.win = tk.Toplevel(app.root)
        self.win.title("Add a phone or TV")
        self.win.transient(app.root)
        self.win.geometry(f"{app.px(560)}x{app.px(560)}")
        self.win.minsize(app.px(480), app.px(460))
        self.frame = None
        self.busy = False
        self.fut = None
        self.rows = {}
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.page_choose()

    def alive(self) -> bool:
        try:
            return bool(self.win.winfo_exists())
        except self.app.tk.TclError:
            return False

    def close(self):
        if self.busy and self.fut is not None:
            self.fut.cancel()   # stops the setup on the runtime's loop; the device connection is closed
        self.win.destroy()

    def _page(self, title):
        if self.frame is not None:
            self.frame.destroy()
        ttk = self.app.ttk
        self.frame = ttk.Frame(self.win, padding=self.app.px(18))
        self.frame.pack(fill="both", expand=True)
        ttk.Label(self.frame, text=title, font=self.app.f_head).pack(anchor="w", pady=(0, self.app.px(10)))
        return self.frame

    def _steps(self, parent, lines):
        ttk = self.app.ttk
        for i, line in enumerate(lines, 1):
            row = ttk.Frame(parent)
            row.pack(fill="x", pady=(0, self.app.px(6)))
            ttk.Label(row, text=f"{i}.", width=3).pack(side="left", anchor="n")
            ttk.Label(row, text=line, wraplength=self.app.px(470), justify="left").pack(side="left", fill="x")

    def _field(self, parent, label, width=22, value=""):
        ttk = self.app.ttk
        ttk.Label(parent, text=label).pack(anchor="w")
        var = self.app.tk.StringVar(value=value)
        ttk.Entry(parent, textvariable=var, width=width).pack(anchor="w", pady=(2, self.app.px(8)))
        return var

    def _buttons(self, parent, back, go, go_text="Set up"):
        ttk = self.app.ttk
        row = ttk.Frame(parent)
        row.pack(side="bottom", fill="x", pady=(self.app.px(10), 0))
        if go:
            ttk.Button(row, text=go_text, command=go).pack(side="right")
        if back:
            ttk.Button(row, text="Back", command=back).pack(side="right", padx=self.app.px(6))
        self.error = ttk.Label(parent, foreground=RED, wraplength=self.app.px(470), justify="left")
        self.error.pack(side="bottom", anchor="w")

    def page_choose(self):
        ttk = self.app.ttk
        f = self._page("What would you like to add?")
        self.app._muted(f, "OmniPointer installs its app on the device, switches it on and joins it to your group. "
                           "The device must be on the same Wi-Fi as this computer.").pack(anchor="w")
        for text, page in (("Fire TV or Android TV", self.page_tv), ("Android phone or tablet", self.page_phone)):
            ttk.Button(f, text=text, command=page).pack(fill="x", pady=(self.app.px(12), 0), ipady=self.app.px(10))
        self._buttons(f, None, None)

    def page_tv(self):
        f = self._page("Add a Fire TV or Android TV")
        self._steps(f, [
            "On the TV, open Settings → My Fire TV → Developer options and turn on ADB debugging. "
            "No Developer options? Go to Settings → My Fire TV → About and select the TV's name 7 times. "
            "(Android TV: Settings → System → About → select Build 7 times, then Developer options → USB debugging.)",
            "Find the TV's IP address: Settings → My Fire TV → About → Network "
            "(Android TV: Settings → Network & Internet → your Wi-Fi).",
            'Enter it below and choose Set up. When the TV asks "Allow USB debugging?", tick "Always allow from this '
            'computer" and choose OK.'])
        self.address = self._field(f, "TV's IP address, like 192.168.1.40")
        self.name = self._field(f, "Name in OmniPointer (optional)", value="")
        self._buttons(f, self.page_choose, lambda: self.run(A.Request("network", self.address.get(),
                                                                      name=self.name.get().strip())))

    def page_phone(self):
        tk, ttk = self.app.tk, self.app.ttk
        f = self._page("Add an Android phone or tablet")
        self.method = tk.StringVar(value="wireless")
        ttk.Radiobutton(f, text="Over Wi-Fi (Android 11 or newer)", variable=self.method, value="wireless",
                        command=self._phone_fields).pack(anchor="w")
        ttk.Radiobutton(f, text="With a USB cable", variable=self.method, value="usb",
                        command=self._phone_fields).pack(anchor="w")
        self.phone_box = ttk.Frame(f, padding=(0, self.app.px(10), 0, 0))
        self.phone_box.pack(fill="both", expand=True)
        self._buttons(f, self.page_choose, self._phone_go)
        self._phone_fields()

    def _phone_fields(self):
        for w in self.phone_box.winfo_children():
            w.destroy()
        f = self.phone_box
        dev = ("Turn on Developer options: Settings → About phone → Software information → tap Build number 7 times "
               "(Pixel: Settings → About phone → Build number).")
        if self.method.get() == "wireless":
            self._steps(f, [dev,
                            "Settings → Developer options → turn on Wireless debugging (same Wi-Fi as this computer).",
                            "Tap Wireless debugging → Pair device with pairing code, and enter what the phone shows:"])
            self.pair_address = self._field(f, "Pairing IP address & port, like 192.168.1.23:37099")
            self.pair_code = self._field(f, "Wi-Fi pairing code (6 digits)", width=10)
            self.address = self._field(f, "IP address & port at the top of the Wireless debugging screen")
        else:
            self._steps(f, [dev, "Settings → Developer options → turn on USB debugging.",
                            "Connect the phone to this computer with its USB cable. When it asks to allow USB "
                            "debugging, tick Always allow and tap Allow."])
        self.name = self._field(f, "Name in OmniPointer (optional)")

    def _phone_go(self):
        if self.method.get() == "wireless":
            req = A.Request("wireless", self.address.get(), self.pair_address.get(), self.pair_code.get(),
                            self.name.get().strip())
        else:
            req = A.Request("usb", name=self.name.get().strip())
        self.run(req)

    def run(self, req: A.Request):
        try:   # catch typos before anything starts
            if req.method == "network":
                A.parse_address(req.address)
            elif req.method == "wireless":
                A.parse_address(req.address, default_port=None)
                if req.pair_address:
                    A.parse_address(req.pair_address, default_port=None)
        except A.SetupError as e:
            self.error.configure(text=str(e))
            return
        self.req = req
        ttk = self.app.ttk
        f = self._page("Setting up...")
        self.rows = {}
        for step, text in STEPS[req.method]:
            row = ttk.Frame(f)
            row.pack(fill="x", pady=(0, self.app.px(4)))
            mark = ttk.Label(row, text="\u25cb", width=3, foreground=GREY)
            mark.pack(side="left")
            label = ttk.Label(row, text=text, foreground=GREY)
            label.pack(side="left")
            self.rows[step] = (mark, label, text)
        self.note = ttk.Label(f, text="", wraplength=self.app.px(470), justify="left", font=self.app.f_head)
        self.note.pack(anchor="w", pady=(self.app.px(12), 0))
        self.result = ttk.Label(f, text="", wraplength=self.app.px(470), justify="left")
        self.result.pack(anchor="w", pady=(self.app.px(6), 0))
        self.end_row = ttk.Frame(f)
        self.end_row.pack(side="bottom", fill="x")
        self.busy = True
        self.fut = self.app.rt.submit(self.app.rt.add_device(req, self.report))
        self.fut.add_done_callback(lambda f: self.app.post(lambda: self.finished(f)))

    def report(self, step, state, detail=""):
        """Progress from the setup (on the runtime's thread)."""
        self.app.post(lambda: self._show_step(step, state, detail))

    def _show_step(self, step, state, detail=""):
        if not self.alive() or step not in self.rows:
            return
        mark, label, text = self.rows[step]
        symbol, color = {"running": ("\u2026", ""), "done": ("\u2713", GREEN), "skipped": ("\u2713", GREY),
                         "failed": ("\u2717", RED)}.get(state, ("\u25cb", GREY))
        mark.configure(text=symbol, foreground=color)
        label.configure(foreground="" if state in ("running", "done") else color,
                        text=text + (" (already allowed)" if state == "skipped" and step == "allow" else ""))
        self.note.configure(text=detail if state == "running" else "")

    def finished(self, fut):
        self.busy = False
        if not self.alive() or fut.cancelled():
            return
        ttk = self.app.ttk
        err = fut.exception()
        for step, (mark, label, text) in self.rows.items():
            if mark.cget("text") == "\u2026":
                self._show_step(step, "failed" if err else "done")
        self.note.configure(text="")
        if err:
            if not isinstance(err, A.SetupError):
                log.error("setting up the device failed", exc_info=err)
            self.result.configure(text=str(err) if isinstance(err, A.SetupError) else f"Something went wrong: {err!r}",
                                  foreground=RED)
            ttk.Button(self.end_row, text="Close", command=self.close).pack(side="right")
            ttk.Button(self.end_row, text="Try again", command=lambda: self.run(self.req)).pack(
                side="right", padx=self.app.px(6))
        else:
            self.result.configure(text=fut.result(), foreground=GREEN)
            ttk.Button(self.end_row, text="Done", command=self.close).pack(side="right")
            if self.app.snap.get("ui_url"):
                ttk.Button(self.end_row, text="Arrange screens...", command=self.app.arrange).pack(
                    side="right", padx=self.app.px(6))


# ------------------------------------------------------------------ starting the app
def _windows_app_id():
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("OmniPointer.Desktop")
    except (AttributeError, OSError):
        pass


def main(background: bool = False, runtime_factory=Runtime) -> int:
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:   # a windowed app has no console to print to
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
    if ask_running_app("ping" if background else "show"):
        return 0
    if WIN:
        _windows_app_id()
        try:
            from .platforms import windows  # noqa: F401  (sharp text on high-DPI screens: before any window)
        except Exception:
            log.exception("windows backend")
    import tkinter as tk

    root = tk.Tk(className="OmniPointer")
    app = App(root, runtime_factory(), background=background)
    commands = {"show": app.show, "quit": app.quit}   # from a second launch; "quit" from the updater
    try:
        control = Control(lambda cmd: app.post(commands[cmd]) if cmd in commands else None)
    except OSError:
        log.warning("another program uses port %d: a second launch can't bring this window up", CONTROL_PORT)
        control = None
    try:
        root.mainloop()
    finally:
        if control:
            control.close()
        if not app._closing:
            app._closing = True
            app.rt.close()
    log.info("window closed")
    return 0
