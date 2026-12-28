"""The first boot of an installed machine: it joins through the join service (efdi-join.sh), and what the installer leaves for it."""
import re
import subprocess

import pytest

from test_provision import GENHOST, INST, ROOT, _fake_nics, files, run  # noqa: F401 (files is a fixture)

JOIN = ROOT / "provision" / "efdi-join.sh"
CODE = "0123456789abcdef0123456789abcdef"
SCRIPT = 'echo ran >> "$MARK"; echo READY'


def _rig(tmp_path, code=CODE, curl=None, netbird="exit 1", getent="exit 0"):
    """efdi-join.sh with stubbed commands. curl "downloads" a join script that leaves a mark."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (tmp_path / "served").write_text(SCRIPT + "\n")
    curl = curl or 'while [ $# -gt 1 ]; do [ "$1" = -o ] && out="$2"; shift; done; cat "%s" > "$out"' % (tmp_path / "served")
    for name, body in (("curl", 'echo "$@" >> "%s"\n%s' % (tmp_path / "curl.log", curl)), ("netbird", netbird), ("getent", getent), ("ip", "exit 0"),
                       ("agetty", "exit 0"), ("sleep", "exit 0"), ("systemctl", 'echo "$@" >> "%s"' % (tmp_path / "systemctl.log"))):
        stub = bin_dir / name
        stub.write_text("#!/bin/sh\n" + body + "\n")
        stub.chmod(0o755)
    (tmp_path / "join").write_text("NAME=0f12ab-edge\n" + ("CODE=%s\n" % code if code else ""))
    script = tmp_path / "efdi-join"
    script.write_text(JOIN.read_text().replace("@JOIN@", "join.example"))
    env = {"PATH": "%s:/usr/bin:/bin" % bin_dir, "EFDI_JOIN_FILE": str(tmp_path / "join"), "EFDI_ISSUE": str(tmp_path / "issue"),
           "EFDI_JOINED": str(tmp_path / "joined"), "EFDI_DEBCONF_LOGS": str(tmp_path / "cdebconf"), "MARK": str(tmp_path / "mark"),
           "EFDI_FALLBACK_RESOLVERS": str(tmp_path / "fallback"), "EFDI_RESOLV": str(tmp_path / "resolv.conf"),
           "EFDI_DHCPCD_CONF": str(tmp_path / "dhcpcd.conf"), "EFDI_DHCLIENT_CONF": str(tmp_path / "none")}
    return lambda *a: subprocess.run(["sh", str(script), *a], env=env, capture_output=True, text=True, timeout=30)


def test_join_downloads_then_runs_the_script_and_forgets_the_code(tmp_path):
    (tmp_path / "cdebconf").mkdir()
    (tmp_path / "cdebconf" / "questions.dat").write_text(CODE)
    r = _rig(tmp_path)()
    assert r.returncode == 0, r.stdout + r.stderr
    assert (tmp_path / "mark").read_text() == "ran\n"
    assert "-f" in (tmp_path / "curl.log").read_text() and "https://join.example/join/linux" in (tmp_path / "curl.log").read_text()
    assert (tmp_path / "join").read_text() == "NAME=0f12ab-edge\n"
    assert (tmp_path / "joined").exists() and not (tmp_path / "issue").exists()
    assert not (tmp_path / "cdebconf" / "questions.dat").exists(), "the installer's log holds the code too"


def test_a_failed_or_half_download_never_runs_and_is_tried_again(tmp_path):
    """404 (the join is not live yet) or a cut connection: nothing runs, the unit starts it again, the console says why."""
    go = _rig(tmp_path, curl='while [ $# -gt 1 ]; do [ "$1" = -o ] && echo "touch \\"$MARK\\"" > "$2"; shift; done; echo "curl: (22) 404" >&2; exit 22')
    r = go()
    assert r.returncode != 0
    assert not (tmp_path / "mark").exists() and not (tmp_path / "joined").exists()
    assert "CODE=" + CODE in (tmp_path / "join").read_text()
    banner = (tmp_path / "issue").read_text()
    assert "0f12ab-edge" in banner and "curl: (22) 404" in banner and CODE not in banner


def test_a_join_script_that_fails_is_tried_again(tmp_path):
    go = _rig(tmp_path)
    (tmp_path / "served").write_text("echo STOP: no key; exit 1\n")
    assert go().returncode != 0 and not (tmp_path / "joined").exists()
    assert "STOP: no key" in (tmp_path / "issue").read_text()


def test_without_a_code_the_console_shows_the_name_and_the_line_to_type(tmp_path):
    r = _rig(tmp_path, code="")()
    assert r.returncode == 0, "nothing to retry, the machine is complete"
    banner = (tmp_path / "issue").read_text()
    assert "0f12ab-edge" in banner and "sudo efdi-join" in banner and "\\4" in banner
    assert not (tmp_path / "curl.log").exists() and not (tmp_path / "joined").exists()


def test_the_typed_line_stores_the_code_and_starts_the_service(tmp_path):
    go = _rig(tmp_path, code="")
    r = go(CODE)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "join").read_text() == "NAME=0f12ab-edge\nCODE=%s\n" % CODE
    assert "restart --no-block efdi-join.service" in (tmp_path / "systemctl.log").read_text()
    assert go("x; reboot").returncode == 2 and "reboot" not in (tmp_path / "join").read_text()


def test_a_machine_that_is_in_netbird_already_downloads_nothing(tmp_path):
    r = _rig(tmp_path, netbird="echo 'Management: Connected'")()
    assert r.returncode == 0 and (tmp_path / "joined").exists() and not (tmp_path / "curl.log").exists()


@pytest.mark.parametrize("works", [True, False])
def test_join_tries_the_fallback_dns_when_the_dhcp_dns_does_not_resolve(tmp_path, works):
    """--offline has no install-time network check: the first boot tries --resolvers and keeps them only if the name then resolves."""
    getent = 'grep -q 192.0.2.19 "$EFDI_RESOLV"' if works else "exit 2"
    go = _rig(tmp_path, getent=getent)
    (tmp_path / "fallback").write_text("192.0.2.19 192.0.2.20\n")
    (tmp_path / "resolv.conf").write_text("nameserver 192.0.2.254\n")
    (tmp_path / "dhcpcd.conf").write_text("hostname\n")
    go()
    kept = "nameserver 192.0.2.19\nnameserver 192.0.2.20\n" if works else "nameserver 192.0.2.254\n"
    assert (tmp_path / "resolv.conf").read_text() == kept
    assert ("static domain_name_servers=192.0.2.19 192.0.2.20" in (tmp_path / "dhcpcd.conf").read_text()) is works


def test_the_join_unit_retries_for_ever_and_never_holds_up_the_start():
    unit = (ROOT / "provision" / "efdi-join.service").read_text()
    for line in ("Restart=on-failure", "StartLimitIntervalSec=0", "ConditionPathExists=!/etc/efdi/joined", "WantedBy=multi-user.target"):
        assert line in unit
    assert "Before=" not in unit and "Type=oneshot" not in unit and "network-online" not in unit
    text = JOIN.read_text()
    assert "poweroff" not in text and "reboot" not in text


def _preseed(files, *args):
    r = run(INST, "--generic", "--suffix", "-edge", "--ssh-key", "op.pub", *args, "--preseed-only", "p.cfg", cwd=files)
    assert r.returncode == 0, r.stderr
    return (files / "p.cfg").read_text()


def _join_file(files, cfg):
    """Run the late_command's line that writes /etc/efdi/join, against a stand-in /target."""
    line = next(l for l in cfg.splitlines() if "> /target/etc/efdi/join" in l).strip().removesuffix(" \\").removesuffix(";")
    target = files / "target"
    (target / "etc").mkdir(parents=True, exist_ok=True)
    (target / "etc" / "hostname").write_text("0f12ab-edge\n")
    subprocess.run(["sh", "-c", line.replace("/target", str(target))], check=True)
    out = target / "etc" / "efdi" / "join"
    assert out.stat().st_mode & 0o777 == 0o600
    return out.read_text()


def test_the_installer_leaves_the_name_and_the_code_for_the_first_boot(files):
    (files / "code").write_text(CODE + "\n")
    cfg = _preseed(files, "--join", "join.example", "--join-code-file", "code")
    assert _join_file(files, cfg) == "NAME=0f12ab-edge\nCODE=%s\n" % CODE
    assert "in-target systemctl enable efdi-join.service" in cfg
    assert cfg.index("efdi-hostname.sh -edge;") < cfg.index("> /target/etc/efdi/join")
    assert "netbird-setup-key" not in cfg and "efdi-join-mesh" not in cfg, "no setup key in the image"
    assert not re.search(r"@[A-Z_]+@", cfg)


def test_the_code_is_optional(files):
    assert _join_file(files, _preseed(files, "--join", "join.example")) == "NAME=0f12ab-edge\n"


def test_without_a_join_name_there_is_no_join_step(files):
    assert "efdi-join" not in _preseed(files).split("preseed/late_command", 1)[1]


def test_the_motd_names_the_machine_not_the_placeholder(files):
    assert "generic provisioned" not in _preseed(files)


@pytest.mark.parametrize("args,word", [
    (["--netbird-key-file", "nb.key"], "unknown option"),
    (["--join", "https://join.example"], "--join"),
    (["--join", "a b"], "--join"),
    (["--join-code-file", "nb.key"], "--join"),
    (["--join", "join.example", "--join-code-file", "bad"], "--join-code-file"),
])
def test_the_installer_refuses_a_setup_key_and_a_bad_join(files, args, word):
    (files / "bad").write_text("x'; reboot\n")
    r = run(INST, "--generic", "--ssh-key", "op.pub", *args, "--preseed-only", "p.cfg", cwd=files)
    assert r.returncode != 0 and word in r.stderr


def test_the_machine_is_named_after_a_wired_card_never_the_wifi(tmp_path):
    net = _fake_nics(tmp_path, {"ath0": "11:22:33:44:55:66", "enp3s0": "A4:BB:6D:0F:12:AB"})
    (net / "ath0" / "wireless").mkdir()
    (tmp_path / "t" / "etc").mkdir(parents=True)
    r = subprocess.run(["sh", str(GENHOST), "-edge", str(tmp_path / "t")], env={"PATH": "/usr/bin:/bin", "EFDI_SYSNET": str(net)}, capture_output=True, text=True)
    assert r.returncode == 0 and (tmp_path / "t" / "etc" / "hostname").read_text() == "0f12ab-edge\n"


def test_an_unchanged_banner_is_not_printed_on_the_console_again(tmp_path):
    """Seen in a VM: every retry (30 s) printed the banner again and scrolled the login screen, because it held the time of day."""
    go = _rig(tmp_path, curl='echo "curl: (22) 404" >&2; exit 22')
    (tmp_path / "bin" / "agetty").write_text('#!/bin/sh\necho reload >> "%s"\n' % (tmp_path / "agetty.log"))
    go(), go()
    assert (tmp_path / "agetty.log").read_text() == "reload\n"
    assert not re.search(r"clock: [0-9-]+ [0-9]{2}:", (tmp_path / "issue").read_text())


def test_a_join_script_that_deletes_the_join_file_still_counts_as_joined(tmp_path):
    """The join service's join.sh removes /etc/efdi/join after the join (it holds the code): that is a success, not an error for ever."""
    go = _rig(tmp_path)
    (tmp_path / "served").write_text('rm -f "%s"; echo READY\n' % (tmp_path / "join"))
    r = go()
    assert r.returncode == 0, r.stdout + r.stderr
    assert (tmp_path / "joined").exists() and not (tmp_path / "issue").exists()


def test_without_the_join_file_the_machine_still_says_its_name_and_takes_a_code(tmp_path):
    go = _rig(tmp_path, code="")
    (tmp_path / "join").unlink()
    (tmp_path / "bin" / "hostname").write_text("#!/bin/sh\necho 0f12ab-edge\n")
    (tmp_path / "bin" / "hostname").chmod(0o755)
    r = go()
    assert r.returncode == 0, r.stderr
    assert "This machine: 0f12ab-edge" in (tmp_path / "issue").read_text()
    r = go(CODE)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "join").read_text() == "NAME=0f12ab-edge\nCODE=%s\n" % CODE
    assert (tmp_path / "join").stat().st_mode & 0o777 == 0o600


def test_a_disk_refusal_is_shown_in_an_installer_dialog_and_then_powers_off(files, tmp_path):
    """Seen in a VM: a message to /dev/console stays hidden behind the installer's window; the user only saw the machine switch off."""
    import base64
    refusal = _preseed(files).split("pick-disk.sh || {", 1)[1].split("\n", 1)[0]
    script = base64.b64decode(re.search(r"echo '([A-Za-z0-9+/=]+)' \| base64 -d > /tmp/disk-refused.sh", refusal).group(1)).decode()
    assert "sh /tmp/disk-refused.sh" in refusal
    log = tmp_path / "calls"
    (tmp_path / "confmodule").write_text("".join('%s() { echo "%s $*" >> "%s"; }\n' % (f, f, log) for f in ("db_subst", "db_input", "db_go")))
    for name in ("debconf-loadtemplate", "poweroff", "sleep"):
        (tmp_path / name).write_text('#!/bin/sh\necho "%s $*" >> "%s"\n' % (name, log))
        (tmp_path / name).chmod(0o755)
    (tmp_path / "pick-disk.sh").write_text("echo 'File descriptor 3 leaked on pvs invocation.' >&2; echo 'generic install: 2 internal disks among: /dev/sda /dev/sdb.' >&2; exit 1\n")
    (tmp_path / "s.sh").write_text(script.replace("/tmp/", str(tmp_path) + "/").replace("/usr/share/debconf/confmodule", str(tmp_path / "confmodule")))
    r = subprocess.run(["sh", str(tmp_path / "s.sh")], env={"PATH": "%s:/usr/bin:/bin" % tmp_path}, capture_output=True, text=True, timeout=10)
    assert r.returncode == 0, r.stderr
    calls = log.read_text()
    assert "2 internal disks among: /dev/sda /dev/sdb" in calls and "Nothing was erased" in (tmp_path / "refused.templates").read_text()
    assert calls.index("db_input critical") < calls.index("db_go") and "poweroff -f" in calls
    assert "leaked" not in calls, "only what pick-disk.sh says"


def test_a_refused_join_waits_five_minutes_a_failed_download_does_not(tmp_path):
    """The join server counts wrong codes per address: a mistyped code sent every 30 s would hold up every machine behind the same address."""
    go = _rig(tmp_path)
    (tmp_path / "bin" / "sleep").write_text('#!/bin/sh\necho "$1" >> "%s"\n' % (tmp_path / "slept"))
    (tmp_path / "bin" / "sleep").chmod(0o755)
    (tmp_path / "served").write_text("echo STOP: The batch code is wrong; exit 1\n")
    assert go().returncode != 0
    assert (tmp_path / "slept").read_text() == "300\n" and "every 5 minutes" in (tmp_path / "issue").read_text()


def test_the_code_can_be_typed_without_showing_it(tmp_path):
    """`sudo efdi-join CODE` puts the code into the sudo log, the shell history and the process list: without a word the machine asks for it."""
    import os
    import pty
    go = _rig(tmp_path, code="")
    go()
    assert "sudo efdi-join\n" in (tmp_path / "issue").read_text() and "efdi-join CODE" not in (tmp_path / "issue").read_text()
    controller, terminal = pty.openpty()
    env = {"PATH": "%s:/usr/bin:/bin" % (tmp_path / "bin"), "EFDI_JOIN_FILE": str(tmp_path / "join")}
    proc = subprocess.Popen(["sh", str(tmp_path / "efdi-join")], env=env, stdin=terminal, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    os.write(controller, (CODE + "\n").encode())
    out, err = proc.communicate(timeout=20)
    assert proc.returncode == 0 and "Batch code" in err and CODE not in out + err
    assert (tmp_path / "join").read_text() == "NAME=0f12ab-edge\nCODE=%s\n" % CODE
