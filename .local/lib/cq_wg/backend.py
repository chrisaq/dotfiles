"""Command and status interface for the installed WireGuard controller."""

import json
import os
from pathlib import Path
import subprocess

CONTROLLER = Path("/usr/local/libexec/cq-wg")
PORTAL = Path(__file__).resolve().parents[1] / "cq-wg" / "portal"
INSTALL = "sudo ~/.local/lib/cq-wg/install"


class ControllerError(Exception):
    pass


def command(action, *args):
    if not CONTROLLER.is_file():
        raise ControllerError(f"WireGuard controller missing. Install it with {INSTALL}")
    if action == "portal":
        return [str(PORTAL), *args]
    privilege = ["sudo"] if action not in ("status", "config") and os.geteuid() != 0 else []
    return [*privilege, str(CONTROLLER), action, *args]


def status():
    result = subprocess.run(command("status", "--json"), capture_output=True, text=True, timeout=3)
    if result.returncode:
        raise ControllerError(f"Structured status is unavailable. Update the controller with {INSTALL}")
    try:
        state = json.loads(result.stdout)
        if not isinstance(state, dict) or not isinstance(state["profiles"], dict) or "fresh" not in state:
            raise ValueError("incomplete status")
    except (KeyError, ValueError) as error:
        raise ControllerError(f"Invalid controller status. Update it with {INSTALL}") from error
    return state
