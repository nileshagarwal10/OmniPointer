import sys


def get_backend(name: str | None = None):
    name = name or {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
    if name == "windows":
        from .windows import WindowsBackend
        return WindowsBackend()
    if name == "macos":
        from .macos import MacBackend
        return MacBackend()
    if name == "fake":
        from .fake import FakeBackend
        return FakeBackend()
    from .linux import LinuxBackend
    return LinuxBackend()
