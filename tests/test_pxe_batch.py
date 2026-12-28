"""Network boot for a whole batch: make-pxe.sh --batch builds one folder, pxe-server.sh serves it. No key pressed = one install, never a second one."""
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

import pytest

from test_provision import PUB, PXE, ROOT, _net_wait, _netboot_tree, files, run  # noqa: F401 (files is a fixture)

REPORT = ROOT / "provision" / "report-done.sh"
CODE = "0123456789abcdef0123456789abcdef"
GRUB, BIOS = "tftp/debian-installer/amd64/grub", "tftp/pxelinux.cfg"


def _batch(files, *extra):
    tar = files / "netboot.tar.gz"
    if not tar.exists():
        _netboot_tree(files)
    (files / "code").write_text(CODE + "\n")
    return run(PXE, "--batch", "--netboot", str(tar), "--out", "pxe", "--ssh-key", "op.pub", "--join", "join.example", "--join-code-file", "code",
               "--suffix", "-edge", *extra, cwd=files)


@pytest.fixture
def batch(files):
    r = _batch(files)
    assert r.returncode == 0, r.stderr
    return files / "pxe"


def _menus(folder):
    return (folder / GRUB / "grub.cfg").read_text(), (folder / BIOS / "default").read_text()


def test_the_batch_folder_holds_the_preseed_of_the_stick_plus_restart_and_report(batch, files):
    pre = batch / "preseed.cfg"
    assert batch.stat().st_mode & 0o777 == 0o700 and pre.stat().st_mode & 0o777 == 0o600, "the preseed holds the batch code"
    r = run(ROOT / "provision" / "make-installer.sh", "--generic", "--ssh-key", "op.pub", "--join", "join.example", "--join-code-file", "code",
            "--suffix", "-edge", "--reboot-when-done", "--preseed-only", "same.cfg", cwd=files)
    text, report = re.subn(r"(    touch /tmp/efdi-done); echo '[A-Za-z0-9+/=]+' \| base64 -d > /tmp/report-done.sh; sh /tmp/report-done.sh$", r"\1", pre.read_text(), flags=re.M)
    assert r.returncode == 0 and report == 1 and text == (files / "same.cfg").read_text(), "it restarts by itself, and the report is the last step"
    assert PUB in text and CODE in text and "efdi-hostname.sh -edge" in text
    for name in ("pxe-server.sh", "pxe-http.py"):
        assert os.access(batch / name, os.X_OK), "one folder to copy, the server is in it"


def _entries(grub):
    return re.findall(r'^menuentry "([^"]+)" \{\n(.*?)^\}', grub, flags=re.M | re.S)


def test_no_key_pressed_installs_after_ten_seconds_and_the_screen_says_so(batch):
    grub, bios = _menus(batch)
    (install, how), (disk, start) = _entries(grub)
    assert "set default=0" in grub and "set timeout=10" in grub
    assert "ERASES THE WHOLE DISK" in install and "To stop:" in install and len(install) < 76, "readable on a text screen"
    assert "BOOTIF=01-$net_default_mac " in how and "url=http://@SERVER@$again/preseed.cfg --- quiet" in how and "auto=true priority=critical" in how
    assert "nothing is erased" in disk and "linux" not in start and "chainloader" in start
    assert "BOOT/BOOTX64" not in start.upper(), "that path is also on our own installer stick, which erases without asking"
    assert re.search(r"^ontimeout install$", bios, flags=re.M) and re.search(r"^timeout 100$", bios, flags=re.M) and "prompt 1" in bios
    assert re.search(r"^default disk$", bios, flags=re.M), "Enter alone never erases"
    assert re.search(r"^say .*ERASES THE WHOLE DISK", bios, flags=re.M) and re.search(r"^say To stop: press Enter", bios, flags=re.M)
    assert re.search(r"^label disk\n +localboot ", bios, flags=re.M) and "ipappend 2" in bios
    assert "url=http://@SERVER@/preseed.cfg --- quiet" in bios and "auto=true priority=critical" in bios
    assert "menuentry 'Install'" not in grub, "Debian's own menu is gone"


def test_a_finished_machine_gets_its_own_disk_as_the_default(batch):
    """The server copies these two files to the name with the MAC. GRUB cannot test for a file over TFTP, so it just reads the one it hopes for."""
    grub, _ = _menus(batch)
    assert re.search(r"^source \$prefix/finished/\$net_default_mac$", grub, flags=re.M) and "[ -f" not in grub
    assert grub.index("source $prefix") > grub.index("set default=0")
    assert (batch / GRUB / "finished.cfg").read_text() == "set default=1\nset again=/again\n"
    bios = (batch / BIOS / "finished").read_text()
    assert re.search(r"^default disk$", bios, flags=re.M) and "ontimeout" not in bios and "timeout 100" in bios
    assert re.search(r"^say .*install.*ERASES THE WHOLE DISK", bios, flags=re.M), "a person can still install it again"
    assert "url=http://@SERVER@/again/preseed.cfg --- quiet" in bios


def test_a_machine_with_our_mark_on_its_disk_gets_its_own_disk_too(batch):
    """A new batch folder knows nothing of the machines of the last one: on UEFI the disk says it itself."""
    grub, _ = _menus(batch)
    assert re.search(r"^if search --no-floppy --file --set=\w+ /EFI/debian/efdi-installed; then set default=1; fi$", grub, flags=re.M)
    assert "/target/boot/efi/EFI/debian/efdi-installed" in REPORT.read_text().replace("$target", "/target")


def test_every_bios_line_fits_the_screen(batch):
    for name in ("default", "finished"):
        assert all(len(l) - len("say ") < 80 for l in (batch / BIOS / name).read_text().splitlines() if l.startswith("say "))


def test_the_code_is_only_in_the_preseed(batch):
    assert not [p for p in batch.rglob("*") if p.is_file() and p.name != "preseed.cfg" and CODE in p.read_text(errors="replace")]


@pytest.mark.parametrize("extra,word", [
    (["--mac", "aa:bb:cc:dd:ee:ff"], "--batch"), (["--disk", "/dev/sda"], "--batch"), (["--hostname", "x-edge"], "--batch"),
    (["--server", "http://192.0.2.5"], "--batch"), (["--tftp-root", "."], "--batch"), (["--remove"], "--batch"), (["--ip", "192.0.2.9/24"], "DHCP")])
def test_the_batch_refuses_what_belongs_to_one_machine(files, extra, word):
    r = _batch(files, *extra)
    assert r.returncode == 2 and word in r.stderr and not (files / "pxe").exists()


def test_the_batch_never_writes_into_an_old_folder_and_leaves_no_half_one(files):
    assert _batch(files, "--timezone", "bad zone").returncode != 0 and not (files / "pxe").exists()
    assert _batch(files).returncode == 0
    r = run(PXE, "--batch", "--netboot", str(files / "netboot.tar.gz"), "--out", "pxe", "--ssh-key", "op.pub", cwd=files)
    assert r.returncode == 2 and "exists" in r.stderr


# --- pxe-server.sh, with stubbed system commands ---
RULES = """table inet efdi_fw {
  chain input {
    tcp dport 22 accept # handle 9
    iifname "enp1s0" udp dport { 67, 69, 4011 } accept comment "efdi-pxe" # handle 21
    iifname "enp1s0" tcp dport 8069 accept comment "efdi-pxe" # handle 22
  }
}"""


def _server(tmp_path, batch, uid=0, wifi=False, route="enp1s0", fail="", firewall=True):
    bin_, log, net = tmp_path / "sbin", tmp_path / "calls", tmp_path / "sysnet"
    bin_.mkdir()
    (net / "enp1s0" / "device").mkdir(parents=True)
    if wifi:
        (net / "enp1s0" / "wireless").mkdir()
    (tmp_path / "rules").write_text(RULES)
    stubs = {
        "id": "echo %d" % uid,
        "ip": 'case "$*" in *route*) echo "default via 192.0.2.1 dev %s proto dhcp";; *addr*) echo "2: enp1s0    inet 192.0.2.77/24 brd 192.0.2.255 scope global dynamic enp1s0";; esac' % route,
        "nft": 'if [ "$1" = -a ]; then cat "%s"; fi' % (tmp_path / "rules") if firewall else "exit 1",
        "systemd-run": 'case "$*" in *"%s"*) exit 1;; esac' % (fail or "never"),
        "systemctl": "exit 0", "curl": 'case "$*" in *"%s"*) exit 7;; esac' % (fail or "never"), "dnsmasq": "exit 0", "journalctl": "exit 0"}
    for name, body in stubs.items():
        (bin_ / name).write_text('#!/bin/sh\necho "%s $*" >> "%s"\n%s\n' % (name, log, body))
        (bin_ / name).chmod(0o755)
    env = {"PATH": "%s:/usr/bin:/bin" % bin_, "EFDI_PXE_RUN": str(tmp_path / "run"), "EFDI_SYSNET": str(net)}

    def go(*args):
        log.write_text("")
        r = subprocess.run(["bash", str(batch / "pxe-server.sh"), *args], env=env, capture_output=True, text=True, timeout=30)
        return r, log.read_text()
    return go, tmp_path / "run"


def test_start_serves_the_folder_on_the_wired_card_only(tmp_path, batch):
    go, live = _server(tmp_path, batch)
    r, calls = go("start")
    assert r.returncode == 0, r.stderr
    grub, bios = _menus(live)
    assert "url=http://192.0.2.77:8069$again/preseed.cfg" in grub and "url=http://192.0.2.77:8069/preseed.cfg" in bios
    assert "url=http://192.0.2.77:8069/again/preseed.cfg" in (live / BIOS / "finished").read_text()
    http, dhcp, end = [l for l in calls.splitlines() if l.startswith("systemd-run")]
    assert calls.index(http) < calls.index("curl ") < calls.index(dhcp), "no menu before the memory of the finished machines is loaded"
    assert re.findall(r"--dhcp-range=(\S+)", dhcp) == ["192.0.2.77,proxy"], "proxy only: the network's own DHCP server gives out the addresses"
    for word in ("--port=0", "--conf-file=/dev/null", "--interface=enp1s0", "--bind-interfaces", "--pxe-service=x86PC,", "--pxe-service=x86-64_EFI,", "--pxe-service=BC_EFI,"):
        assert word in dhcp
    for unit in (dhcp, http):
        assert "RestrictNetworkInterfaces=lo enp1s0" in unit
    assert "LoadCredential=preseed.cfg:%s" % (batch / "preseed.cfg") in http and "DynamicUser=yes" in http
    assert "BindPaths=%s:" % (batch / "machines") in http, "the memory is in the folder, not in /run"
    assert "--on-active=12h" in end and end.endswith("%s stop" % (live / "pxe-server.sh")) and (live / "pxe-server.sh").exists(), "it ends by itself"
    assert "systemctl enable" not in calls, "never started at boot"
    amd = live / "tftp" / "debian-installer" / "amd64"
    assert (amd / "linux").stat().st_mode & 0o004 and amd.stat().st_mode & 0o005 == 0o005, "the TFTP server runs as another user"
    assert (live / "pxe-http.py").stat().st_mode & 0o004, "the web server runs as another user too"
    assert not list(live.rglob("preseed.cfg")), "the code stays in the private folder"


def test_start_says_plainly_that_a_network_boot_erases(tmp_path, batch):
    r, _ = _server(tmp_path, batch)[0]("start")
    for word in ("WARNING", "enp1s0", "192.0.2.77", "ERASED", "without a question", "12 hours", "anybody on this network"):
        assert word in r.stdout, word


@pytest.mark.parametrize("name", ["AA-BB-CC-DD-EE-FF.finished", "aa:bb:cc:dd:ee:ff.finished", "aa-bb-cc-dd-ee-ff", "aa-bb-cc-dd-ee.finished"])
def test_a_protection_written_wrong_stops_the_start(tmp_path, batch, name):
    """It would protect nothing: that machine would be erased."""
    (batch / "machines" / "aa-bb-cc-dd-ee-00.finished").touch()
    go, live = _server(tmp_path, batch)
    assert go("start")[0].returncode == 0
    (batch / "machines" / name).touch()
    r, calls = go("start")
    assert r.returncode == 2 and name in r.stderr and "aa-bb-cc-dd-ee-ff.finished" in r.stderr and "systemd-run" not in calls


def test_a_folder_copied_with_scp_has_one_bios_menu(tmp_path, files):
    """scp -r copies what a link points to. In Debian's archive the BIOS menu folder is a link, so it was there twice."""
    _netboot_tree(files)
    r = subprocess.run("mkdir t && tar -xzf netboot.tar.gz -C t && mkdir t/debian-installer/amd64/pxelinux.cfg && ln -s debian-installer/amd64/pxelinux.cfg t/pxelinux.cfg"
                       " && tar -czf netboot.tar.gz -C t .", shell=True, cwd=files, capture_output=True, text=True)
    assert r.returncode == 0 and _batch(files).returncode == 0, r.stderr
    shutil.copytree(files / "pxe", tmp_path / "copied")
    go, live = _server(tmp_path, tmp_path / "copied")
    assert go("start")[0].returncode == 0
    assert [str(p.relative_to(live)) for p in live.rglob("pxelinux.cfg")] == [BIOS]
    assert not [p for p in live.rglob("*") if p.is_file() and p.name != "pxe-server.sh" and "@SERVER@" in p.read_text(errors="replace")]


def test_the_edge_firewall_opens_on_that_card_and_closes_again(tmp_path, batch):
    """EFDI-Edge drops everything that comes in but SSH and its own ports (scripts/firewall.py, table inet efdi_fw)."""
    go, live = _server(tmp_path, batch)
    _, calls = go("start")
    assert "nft add rule inet efdi_fw input iifname enp1s0 udp dport { 67, 69, 4011 } accept comment \"efdi-pxe\"" in calls
    assert "nft add rule inet efdi_fw input iifname enp1s0 tcp dport 8069 accept comment \"efdi-pxe\"" in calls
    r, calls = go("stop")
    assert r.returncode == 0 and not live.exists()
    assert re.findall(r"nft delete rule inet efdi_fw input handle (\d+)", calls) == ["21", "22"]
    assert "systemctl stop efdi-pxe-dhcp.service efdi-pxe-http.service efdi-pxe-end.timer" in calls, "an old timer would end the next run"


def test_a_machine_without_that_firewall_gets_no_rules(tmp_path, batch):
    r, calls = _server(tmp_path, batch, firewall=False)[0]("start")
    assert r.returncode == 0 and "nft add" not in calls


@pytest.mark.parametrize("how,word", [({"uid": 1000}, "sudo"), ({"wifi": True}, "wired"), ({"route": "wt0"}, "wired")])
def test_start_refuses_the_wrong_user_or_card(tmp_path, batch, how, word):
    go, live = _server(tmp_path, batch, **how)
    r, calls = go("start")
    assert r.returncode == 2 and word in r.stderr and "systemd-run" not in calls and not live.exists()


@pytest.mark.parametrize("dead", ["efdi-pxe-dhcp", "efdi-pxe-http", ""])
def test_status_is_on_only_when_both_servers_run(tmp_path, batch, dead):
    """`systemctl is-active a b` is already content with one of them."""
    go, _ = _server(tmp_path, batch)
    (tmp_path / "sbin" / "systemctl").write_text('#!/bin/sh\nr=1; for u; do case "$u" in *.service) case "$u" in %s.service) ;; *) r=0;; esac;; esac; done; exit $r\n' % (dead or "none"))
    r, _ = go("status")
    assert (r.returncode, "is ON" in r.stdout) == ((1, False) if dead else (0, True))


@pytest.mark.parametrize("unit", ["efdi-pxe-dhcp", "efdi-pxe-http", "efdi-pxe-end"])
def test_a_start_that_fails_leaves_nothing_running(tmp_path, batch, unit):
    go, live = _server(tmp_path, batch, fail="--unit=" + unit)
    r, calls = go("start")
    assert r.returncode != 0 and not live.exists()
    assert calls.rindex("systemctl stop") > calls.rindex("systemd-run")


def test_status_shows_name_started_and_finished(tmp_path, batch):
    go, _ = _server(tmp_path, batch)
    m = batch / "machines"
    for name, when in (("52-54-00-aa-01-01.started", "2026-12-28 10:00"), ("52-54-00-aa-01-01.finished", "2026-12-28 10:09"), ("52-54-00-aa-01-02.started", "2026-12-28 10:01"),
                       ("52-54-00-aa-01-03.finished", "2026-12-27 09:00"), ("52-54-00-aa-01-04.finished", "2026-12-28 08:00"), ("52-54-00-aa-01-04.started", "2026-12-28 11:00")):
        subprocess.run(["touch", "-d", when, str(m / name)], check=True)
    lines = [l.split() for l in go("status")[0].stdout.splitlines()]
    assert ["aa0101-edge", "2026-12-28", "10:00", "2026-12-28", "10:09"] in lines
    assert ["aa0102-edge", "2026-12-28", "10:01", "no"] in lines
    assert ["aa0103-edge", "-", "2026-12-27", "09:00"] in lines, "a machine that was marked by hand"
    assert ["aa0104-edge", "2026-12-28", "11:00", "no"] in lines, "installed again by hand, and that install is not finished"


# --- pxe-http.py: the answers of the installer and the memory of the machines ---
ME, OTHER = "52-54-00-aa-01-01", "52-54-00-aa-01-02"


class Http:
    def __init__(self, tmp_path, batch, mac=ME.replace("-", ":")):
        self.tftp, self.machines, self.arp = tmp_path / "tftp", batch / "machines", tmp_path / "arp"
        self.args = [sys.executable, str(batch / "pxe-http.py"), "127.0.0.1", "0", str(batch / "preseed.cfg"), str(self.machines), str(self.tftp), str(self.arp)]
        self.source, self.proc = batch / "tftp", None
        self.i_am(mac)

    def i_am(self, mac):
        self.arp.write_text("IP address       HW type     Flags       HW address            Mask     Device\n127.0.0.1        0x1         0x2         %s     *        enp1s0\n" % mac)

    def start(self):
        """As pxe-server.sh start: the menus are a fresh copy, the memory stays."""
        shutil.rmtree(self.tftp, ignore_errors=True)
        shutil.copytree(self.source, self.tftp)
        self.proc = subprocess.Popen(self.args, stdout=subprocess.PIPE, text=True)
        self.url = "http://127.0.0.1:%s" % self.proc.stdout.readline().split()[-1]
        return self

    def stop(self):
        self.proc.kill()
        self.proc.wait()

    def get(self, path, method="GET"):
        try:
            with urllib.request.urlopen(urllib.request.Request(self.url + path, method=method), timeout=5) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, ""

    def menus(self):
        return sorted(p.name for d in ("debian-installer/amd64/grub/finished", "pxelinux.cfg") for p in (self.tftp / d).iterdir() if p.name not in ("default", "finished"))


@pytest.fixture
def http(tmp_path, batch):
    h = Http(tmp_path, batch).start()
    yield h
    h.stop()


def test_a_machine_gets_the_answers_and_is_noted_as_started(http, batch):
    assert http.get("/preseed.cfg") == (200, (batch / "preseed.cfg").read_text())
    assert [p.name for p in http.machines.iterdir()] == [ME + ".started"] and http.menus() == []


def test_the_probe_of_the_start_is_not_a_machine(http):
    assert http.get("/preseed.cfg", "HEAD")[0] == 200 and not list(http.machines.iterdir())


def test_an_install_that_failed_is_offered_again(http):
    assert http.get("/preseed.cfg")[0] == 200 and http.menus() == []
    assert http.get("/preseed.cfg")[0] == 200


def test_a_finished_machine_starts_its_own_disk_also_after_a_new_start_of_the_server(http):
    http.get("/preseed.cfg")
    assert http.get("/finished/" + ME)[0] == 200
    for _ in range(2):
        assert http.menus() == ["01-" + ME, ME.replace("-", ":")]
        assert "ontimeout" not in (http.tftp / "pxelinux.cfg" / ("01-" + ME)).read_text()
        assert "set default=1" in (http.tftp / "debian-installer/amd64/grub/finished" / ME.replace("-", ":")).read_text()
        assert (http.tftp / "pxelinux.cfg" / ("01-" + ME)).stat().st_mode & 0o004, "the TFTP server runs as another user"
        http.stop()
        http.start()


def test_a_lost_menu_file_does_not_install_a_finished_machine_again(http):
    """TFTP can lose the file with the MAC: the machine then gets the INSTALL menu, and this server is the last guard."""
    http.get("/preseed.cfg")
    http.get("/finished/" + ME)
    assert http.get("/preseed.cfg")[0] == 403
    assert http.get("/again/preseed.cfg")[0] == 200, "chosen by hand in its own menu"
    assert http.menus() == ["01-" + ME, ME.replace("-", ":")], "and it stays on its own disk by default"


def test_both_addresses_of_a_machine_are_finished(http):
    """The firmware can use another MAC address than Debian on the same card (a dock that takes over the address of the laptop)."""
    http.get("/preseed.cfg")
    assert http.get("/finished/" + OTHER)[0] == 200
    assert http.get("/preseed.cfg")[0] == 403 and "01-" + OTHER in http.menus() and "01-" + ME in http.menus()


@pytest.mark.parametrize("path", ["/", "/machines/", "/finished", "/finished/", "/finished/52-54-00-aa-01", "/finished/52-54-00-AA-01-01", "/finished/52:54:00:aa:01:01", "/finished/%s%%0a" % ME,
                                  "/finished/../%s" % ME, "/finished/%s/x" % ME, "/finished/%s?x=1" % ME, "/again/finished/%s" % ME, "/../preseed.cfg", "/started/%s" % ME, "/pxe-http.py"])
def test_nothing_else_is_accepted(http, path):
    assert http.get(path)[0] == 404 and not list(http.machines.iterdir())


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
def test_no_other_method_is_accepted(http, method):
    assert http.get("/finished/" + ME, method)[0] == 501 and not list(http.machines.iterdir())


def test_a_machine_that_cannot_be_remembered_is_not_installed(http):
    http.i_am("00:00:00:00:00:00")
    assert http.get("/preseed.cfg")[0] == 503, "no address in the kernel's table yet"
    http.i_am(ME.replace("-", ":"))
    (http.machines / ".new").mkdir()     # stops the write also when the tests run as root
    assert http.get("/preseed.cfg")[0] == 503, "the disk is full or read-only"


def test_the_memory_has_a_limit_and_a_known_machine_can_still_report(http):
    for i in range(199):
        (http.machines / ("02-00-00-00-00-%02x.started" % i)).touch()
    assert http.get("/preseed.cfg")[0] == 200
    http.i_am(OTHER.replace("-", ":"))
    assert http.get("/preseed.cfg")[0] == 503 and http.get("/finished/" + OTHER)[0] == 503
    http.i_am(ME.replace("-", ":"))
    assert http.get("/finished/" + ME)[0] == 200


def test_a_strange_file_name_in_the_memory_is_not_a_menu(http):
    http.stop()
    (http.machines / "default.finished").touch()
    (http.machines / (ME + "\n.finished")).touch()
    http.start()
    assert http.menus() == []


# --- report-done.sh: the last step of the installer ---
def _report(tmp_path, answers, cmdline="auto=true url=http://192.0.2.77:8069/preseed.cfg --- quiet BOOTIF=01-52-54-00-AA-01-01", efi=True):
    bin_, target = tmp_path / "rbin", tmp_path / "target"
    bin_.mkdir()
    if efi:
        (target / "boot/efi/EFI/debian").mkdir(parents=True)
    (tmp_path / "cmdline").write_text(cmdline + "\n")
    for name, body in {"wget": "exit 0" if answers else "exit 1", "sleep": "exit 0", "sync": "exit 0", "debconf-set": "exit 0"}.items():
        (bin_ / name).write_text('#!/bin/sh\necho "%s $*" >> "%s"\n%s\n' % (name, tmp_path / "calls", body))
        (bin_ / name).chmod(0o755)
    r = subprocess.run(["sh", str(REPORT)], env={"PATH": "%s:/usr/bin:/bin" % bin_, "EFDI_CMDLINE": str(tmp_path / "cmdline"), "EFDI_TARGET": str(target)}, capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stderr
    return (tmp_path / "calls").read_text().splitlines(), target / "boot/efi/EFI/debian/efdi-installed"


@pytest.mark.parametrize("cmdline", ["auto=true url=http://192.0.2.77:8069/preseed.cfg --- quiet BOOTIF=01-52-54-00-aa-01-01",
                                     "BOOT_IMAGE=/linux BOOTIF=01-52:54:00:AA:01:01 url=http://192.0.2.77:8069/again/preseed.cfg --- quiet"])
def test_the_installer_reports_the_card_it_booted_from(tmp_path, cmdline):
    calls, mark = _report(tmp_path, True, cmdline)
    wget = [c for c in calls if c.startswith("wget")]
    assert len(wget) == 1 and wget[0].endswith(" http://192.0.2.77:8069/finished/" + ME)
    assert calls.index("sync ") < calls.index(wget[0]), "finished means: it is on the disk"
    assert mark.exists() and not [c for c in calls if c.startswith("debconf-set")]


def test_a_machine_that_cannot_report_powers_off(tmp_path):
    """A restart would bring it back to the INSTALL menu when the network is first in its boot order."""
    calls, _ = _report(tmp_path, False)
    assert 5 <= len([c for c in calls if c.startswith("wget")]) <= 20
    assert all(" -t 1 -T 10 " in c for c in calls if c.startswith("wget")), "the installer's GNU wget tries 20 times and waits minutes when a firewall drops the packets"
    assert calls[-1] == "debconf-set debian-installer/exit/poweroff true"


def test_a_bios_machine_has_no_efi_partition(tmp_path):
    calls, mark = _report(tmp_path, True, efi=False)
    assert not mark.exists() and any(c.startswith("wget") for c in calls)


# --- net-wait.sh over the network ---
def test_net_wait_keeps_the_address_of_a_network_boot(tmp_path):
    """Over PXE the card has its address before the preseed is read. Taking it away again left the installer without a network."""
    stub = 'echo "$@" >> "%s"; case "$*" in *"addr show"*) echo "    inet 192.0.2.60/24 scope global enp3s0";; esac' % (tmp_path / "ip.log")
    r, out, wget, ip = _net_wait(tmp_path, dhcp_fails=999, ip_stub=stub)
    assert r.returncode == 0 and out.startswith("network ready on enp3s0") and wget
    assert "flush" not in ip and not (tmp_path / "n").exists(), "no new lease, nothing taken away"


HAS_ADDRESS = 'case "$*" in *"addr show"*) echo "    inet 192.0.2.60/24 scope global enp3s0";; esac'


def test_net_wait_goes_back_to_the_dhcp_dns_of_a_network_boot(tmp_path):
    """No new lease writes resolv.conf again here: a fallback that did not help must not stay in place of a DHCP DNS that was only slow."""
    slow = 'echo x >> "$0.n"; [ "$(grep -c x "$0.n")" -gt 2 ] && grep -q "^nameserver 1.1.1.1$" "$EFDI_RESOLV"'
    r, out, _, _ = _net_wait(tmp_path, dhcp_fails=0, wget=slow, resolvers="192.0.2.19", ip_stub=HAS_ADDRESS)
    assert r.returncode == 0 and out.startswith("network ready on enp3s0") and "fallback" not in out
    assert (tmp_path / "resolv.conf").read_text() == "nameserver 1.1.1.1\n" and not (tmp_path / "fallback").exists()


def test_net_wait_leaves_the_dhcp_dns_when_no_dns_helps_after_a_network_boot(tmp_path):
    r, out, _, _ = _net_wait(tmp_path, dhcp_fails=0, wget="exit 4", resolvers="192.0.2.19", ip_stub=HAS_ADDRESS)
    assert r.returncode == 0 and "DHCP DNS: 1.1.1.1; fallback DNS 192.0.2.19 did not help either" in out
    assert (tmp_path / "resolv.conf").read_text() == "nameserver 1.1.1.1\n"
