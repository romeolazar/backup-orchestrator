"""The app's own SSH key (power-off commands and SFTP repositories)."""
import os
import subprocess

from .store import DATA


def paths():
    d = os.path.join(DATA, "ssh")
    return d, os.path.join(d, "id_ed25519")


def ensure():
    """Create the key pair on first use. Returns (private key path, public key text)."""
    d, key = paths()
    if not os.path.exists(key):
        os.makedirs(d, mode=0o700, exist_ok=True)
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "backup-orchestrator", "-f", key], check=True)
    with open(key + ".pub") as f:
        return key, f.read().strip()
