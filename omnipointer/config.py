import json
import os
import socket
import uuid
from pathlib import Path


def config_dir() -> Path:
    d = Path(os.environ.get("OMNIPOINTER_HOME", Path.home() / ".omnipointer"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def load(name: str) -> dict:
    p = config_dir() / name
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def save(name: str, data: dict) -> None:
    p = config_dir() / name
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def device_identity() -> tuple[str, str]:
    """Stable per-machine (id, default name)."""
    data = load("device.json")
    if "id" not in data:
        data["id"] = uuid.uuid4().hex[:12]
        data["name"] = socket.gethostname()
        save("device.json", data)
    return data["id"], data.get("name") or socket.gethostname()
