#!/usr/bin/env python3
"""The web server of a network boot batch (pxe-server.sh starts it): it gives out the installer's answers and remembers which machines are finished.

    pxe-http.py ADDRESS PORT PRESEED MACHINES TFTP [ARP]

It answers only these, everything else is refused:
    GET /preseed.cfg         the answers, for a machine that is not finished
    GET /again/preseed.cfg   the answers for a finished machine, when a person chose INSTALL in its menu
    GET /finished/MAC        the report of the installer (report-done.sh). It only makes a machine safer: from then on its menu starts its own disk
The memory is two empty files per machine in MACHINES, MAC.started and MAC.finished; their time is the time shown by "pxe-server.sh status".
A machine that asks for the answers is known by the MAC address in the kernel's table, not by what it says.
"""
import http.server
import os
import pathlib
import re
import sys
import threading

address, port, preseed = sys.argv[1], int(sys.argv[2]), pathlib.Path(sys.argv[3]).read_bytes()
machines, tftp = pathlib.Path(sys.argv[4]), pathlib.Path(sys.argv[5])
arp = pathlib.Path(sys.argv[6] if len(sys.argv) > 6 else "/proc/net/arp")
MAC = re.compile(r"(?!00-00-00-00-00-00)([0-9a-f]{2}-){5}[0-9a-f]{2}")
LIMIT = 200     # machines in the memory: a stranger on this network cannot fill the disk
lock = threading.Lock()


def remembered(state=None):
    return {p.stem for p in machines.iterdir() if MAC.fullmatch(p.stem) and p.suffix in ((".started", ".finished") if state is None else (state,))}


def replace(path, data=b""):
    """Whole or not at all, also after a power cut. A new file, so it does not matter who owns the old one."""
    new = path.with_name(".new")
    with open(new, "wb") as f:
        f.write(data)
        os.fsync(f.fileno())
    os.replace(new, path)
    folder = os.open(path.parent, os.O_RDONLY)
    os.fsync(folder)
    os.close(folder)


def remember(mac, state):
    known = remembered()
    if mac not in known and len(known) >= LIMIT:
        raise OSError("the memory is full")
    replace(machines / (mac + state))


def own_disk_menu(mac):
    """GRUB and pxelinux both read a file with the MAC address in its name."""
    grub, bios = tftp / "debian-installer/amd64/grub", tftp / "pxelinux.cfg"
    replace(grub / "finished" / mac.replace("-", ":"), (grub / "finished.cfg").read_bytes())
    replace(bios / ("01-" + mac), (bios / "finished").read_bytes())


class Handler(http.server.BaseHTTPRequestHandler):
    timeout = 20

    def answer(self, code, body=b""):
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def client_mac(self):
        for line in arp.read_text().splitlines()[1:]:
            fields = line.split()
            if fields[0] == self.client_address[0] and MAC.fullmatch(fields[3].replace(":", "-")):
                return fields[3].replace(":", "-")
        raise OSError("no MAC address for " + self.client_address[0])

    def do_HEAD(self):      # pxe-server.sh start asks this way whether the server is up
        self.answer(200 if self.path == "/preseed.cfg" else 404)

    def do_GET(self):
        report = re.fullmatch("/finished/(%s)" % MAC.pattern, self.path)
        if not report and self.path not in ("/preseed.cfg", "/again/preseed.cfg"):
            return self.answer(404)
        try:
            with lock:
                mac = self.client_mac()
                if report:      # both: the firmware can use another address on the same card than Debian (a dock)
                    for m in {mac, report[1]}:
                        remember(m, ".finished")
                        own_disk_menu(m)
                elif self.path == "/preseed.cfg" and mac in remembered(".finished"):
                    return self.answer(403)     # its menu did not reach it, so it got the INSTALL menu
                else:
                    remember(mac, ".started")
        except OSError as e:    # not remembered = not installed: it would be installed again and again
            self.log_message("refused: %s", e)
            return self.answer(503)
        self.answer(200, b"" if report else preseed)


os.umask(0o022)     # the TFTP server runs as another user
for mac in remembered(".finished"):
    own_disk_menu(mac)
server = http.server.ThreadingHTTPServer((address, port), Handler)
print("listening on", address, server.server_port, flush=True)
server.serve_forever()
