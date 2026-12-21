"""Reachability checks, Wake-on-LAN and remote power-off."""
import os
import socket
import subprocess
import time

PORTS = {"smb": [445], "nfs": [2049]}


def magic_packet(mac):
    raw = bytes.fromhex(mac.replace(":", "").replace("-", ""))
    if len(raw) != 6:
        raise ValueError("bad MAC")
    return b"\xff" * 6 + raw * 16


def send_wol(mac, broadcast="255.255.255.255", port=9):
    pkt = magic_packet(mac)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.sendto(pkt, (broadcast, port))
        s.sendto(pkt, (broadcast, 7))


def tcp_open(host, port, timeout=2.0):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def reachable(src, timeout=2.0):
    """True if the NAS answers on its file-sharing port (or SSH)."""
    if src["type"] == "local":
        return True
    first = [int(src.get("port") or 22)] if src["type"] == "sftp" else PORTS.get(src["type"], [])
    ports = first + [22]
    return any(tcp_open(src["host"], p, timeout) for p in ports)


def wait_for(src, timeout, stop=lambda: False, up=True, interval=3.0):
    """Wait until the host is reachable (up=True) or gone (up=False)."""
    end = time.time() + timeout
    while time.time() < end:
        if stop():
            return False
        if reachable(src, 1.5) == up:
            return True
        time.sleep(interval)
    return False


def run_poweroff(src, timeout=90, password=""):
    """Run the shutdown command. A saved password is passed as $SSHPASS, for `sshpass -e ssh ...`."""
    env = dict(os.environ)
    if password:
        env["SSHPASS"] = password
    r = subprocess.run(src["poweroff"]["command"], shell=True, capture_output=True, text=True, timeout=timeout, env=env)
    return r.returncode, (r.stdout + r.stderr).strip()
