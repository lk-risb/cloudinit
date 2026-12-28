"""Who may sign the NetBird package, what a built machine ends up with, and the inputs the builders accept."""
import base64
import hashlib
import os
import re
import shutil
import subprocess
import tempfile

import pytest

from test_provision import INST, PUB, PXE, ROOT, SEED, _netboot_tree, needs_iso_tools, read_iso_file, run

FETCH = ROOT / "provision" / "fetch-netbird-deb.sh"
UUID = "0E1F0E1F-1234-4ABC-8DEF-0123456789AB"
needs_gpg = pytest.mark.skipif(not (shutil.which("gpg") and shutil.which("gpgv")), reason="gpg is not installed")


@pytest.fixture
def work(tmp_path):
    (tmp_path / "op.pub").write_text(PUB + "\n")
    (tmp_path / "nb.key").write_text(UUID + "\n")
    return tmp_path


@pytest.fixture(scope="module")
def keys():
    """Two throwaway signing keys in their own short GNUPGHOME: (gpg command, pinned fingerprint, other fingerprint)."""
    home = tempfile.mkdtemp(prefix="gk")
    gpg = ["gpg", "--homedir", home, "--batch", "--pinentry-mode", "loopback", "--passphrase", ""]
    fprs = []
    for who in ("pinned@test", "other@test"):
        subprocess.run([*gpg, "--quick-generate-key", who, "ed25519", "sign", "never"], check=True, capture_output=True)
        out = subprocess.run([*gpg, "--with-colons", "--list-keys", who], check=True, capture_output=True, text=True).stdout
        fprs.append(next(l.split(":")[9] for l in out.splitlines() if l.startswith("fpr:")))
    yield gpg, fprs[0], fprs[1]
    subprocess.run(["gpgconf", "--homedir", home, "--kill", "all"], capture_output=True)
    shutil.rmtree(home, ignore_errors=True)


def _repo(tmp_path, gpg, signer, published):
    """A file:// NetBird repository: public.key holds `published`, InRelease is signed by `signer`."""
    repo = tmp_path / "repo"
    (repo / "dists/stable/main/binary-amd64").mkdir(parents=True)
    (repo / "pool").mkdir()
    (repo / "pool/netbird_9.9.9.deb").write_bytes(b"deb")
    packages = "Package: netbird\nVersion: 9.9.9\nFilename: pool/netbird_9.9.9.deb\nSHA256: %s\n" % hashlib.sha256(b"deb").hexdigest()
    (repo / "dists/stable/main/binary-amd64/Packages").write_text(packages)
    release = "Origin: test\nSHA256:\n %s %d main/binary-amd64/Packages\n" % (hashlib.sha256(packages.encode()).hexdigest(), len(packages))
    signed = subprocess.run([*gpg, "--local-user", signer, "--clearsign"], input=release.encode(), check=True, capture_output=True).stdout
    (repo / "dists/stable/InRelease").write_bytes(signed)
    (repo / "public.key").write_bytes(subprocess.run([*gpg, "--armor", "--export", *published], check=True, capture_output=True).stdout)
    return repo


def _fetch(tmp_path, repo, fpr):
    return subprocess.run([str(FETCH), str(tmp_path / "out")], capture_output=True, text=True,
                          env={**os.environ, "EFDI_NETBIRD_REPO": "file://%s" % repo, "EFDI_NETBIRD_KEY_FPR": fpr})


@needs_gpg
def test_a_second_key_beside_the_pinned_one_cannot_sign_the_release(tmp_path, keys):
    gpg, pinned, other = keys
    r = _fetch(tmp_path, _repo(tmp_path, gpg, signer=other, published=[pinned, other]), pinned)
    assert r.returncode == 1 and "bad signature" in r.stderr, r.stdout + r.stderr
    assert not (tmp_path / "out" / "netbird.deb").exists()


@needs_gpg
def test_only_the_pinned_key_goes_to_the_installed_machine(tmp_path, keys):
    """The keyring file is what apt on the installed machine trusts from then on."""
    gpg, pinned, other = keys
    r = _fetch(tmp_path, _repo(tmp_path, gpg, signer=pinned, published=[pinned, other]), pinned)
    assert r.returncode == 0, r.stderr
    shown = subprocess.run(["gpg", "--homedir", str(tmp_path), "--with-colons", "--show-keys", str(tmp_path / "out" / "netbird-archive-keyring.asc")],
                           capture_output=True, text=True, check=True).stdout
    assert [l.split(":")[9] for l in shown.splitlines() if l.startswith("fpr:")] == [pinned]


@needs_gpg
def test_a_repository_without_the_pinned_key_is_refused(tmp_path, keys):
    gpg, pinned, other = keys
    r = _fetch(tmp_path, _repo(tmp_path, gpg, signer=other, published=[other]), pinned)
    assert r.returncode == 1 and "not the pinned one" in r.stderr


def _preseed(work, *args):
    r = run(INST, "--ssh-key", "op.pub", *args, "--preseed-only", "p.cfg", cwd=work)
    assert r.returncode == 0, r.stderr
    return (work / "p.cfg").read_text()


def _seed(work, *args, name="/user-data"):
    r = run(SEED, "--ssh-key", "op.pub", *args, "--out", "s.iso", cwd=work)
    assert r.returncode == 0, r.stderr
    return read_iso_file(work / "s.iso", name, work)


def _write_file(user_data, path):
    """The content of one write_files entry, without yaml (not a dependency of the kit)."""
    lines = iter(user_data.split("  - path: %s\n" % path, 1)[1].split("    content: |\n", 1)[1].splitlines())
    body = []
    for line in lines:
        if line and not line.startswith("      "):
            break
        body.append(line[6:])
    return "\n".join(body).rstrip() + "\n"


@needs_iso_tools
@pytest.mark.parametrize("who", [["--hostname", "host-a"], ["--generic"]])
def test_the_seed_installs_and_enables_the_same_join_unit(work, who):
    """runcmd runs once per instance: without the unit a machine that powered off unjoined never tried again."""
    data = _seed(work, *who, "--netbird-key-file", "nb.key")
    assert _write_file(data, "/etc/systemd/system/efdi-join-mesh.service") == (ROOT / "provision/efdi-join-mesh.service").read_text()
    runcmd = data.split("\nruncmd:\n", 1)[1]
    assert "[systemctl, enable, --now, efdi-join-mesh.service]" in runcmd
    assert "[/usr/local/sbin/efdi-join-mesh.sh]" not in runcmd


def _lines(cfg, start):
    return [l for l in cfg.splitlines() if l.startswith(start)]


def test_security_updates_are_on_in_the_installer(work):
    cfg = _preseed(work, "--generic")
    assert 'APT::Periodic::Unattended-Upgrade "1";' in cfg and 'Unattended-Upgrade "0"' not in cfg
    assert "unattended-upgrades" in _lines(cfg, "d-i pkgsel/include string")[0].split()
    assert _lines(cfg, "d-i pkgsel/update-policy") == ["d-i pkgsel/update-policy select unattended-upgrades"]


def test_an_offline_install_gets_security_updates_once_it_is_online(work):
    """The package is not on the DVD-1 image: naming it for the installer would stop the install, so the machine fetches it itself."""
    cfg = _preseed(work, "--generic", "--offline")
    assert 'APT::Periodic::Unattended-Upgrade "1";' in cfg
    assert "unattended-upgrades" not in _lines(cfg, "d-i pkgsel/include string")[0]
    assert _lines(cfg, "d-i pkgsel/update-policy") == ["d-i pkgsel/update-policy select none"]
    unit = re.search(r"echo '([A-Za-z0-9+/=]+)' \| base64 -d > /target/etc/systemd/system/efdi-security-updates.service", cfg)
    text = base64.b64decode(unit.group(1)).decode()
    assert "apt-get install -y unattended-upgrades" in text and "Restart=on-failure" in text and "Type=oneshot" not in text
    assert "in-target systemctl enable efdi-security-updates.service" in cfg
    assert "efdi-security-updates" not in _preseed(work, "--generic")


@needs_iso_tools
def test_security_updates_are_on_in_the_seed(work):
    data = _seed(work, "--hostname", "host-a")
    assert "unattended-upgrades" in data.split("\npackages: [", 1)[1].split("]", 1)[0]
    assert 'APT::Periodic::Unattended-Upgrade "1";' in _write_file(data, "/etc/apt/apt.conf.d/20auto-upgrades")


def _pxe(work, *args):
    (work / "tftp").mkdir(exist_ok=True)
    (work / "http").mkdir(exist_ok=True)
    return run(PXE, "--netboot", str(_netboot_tree(work)), "--tftp-root", str(work / "tftp"), "--http-root", str(work / "http"),
               "--server", "http://192.0.2.5", "--mac", "aa:bb:cc:dd:ee:ff", "--ssh-key", "op.pub", *args, cwd=work)


@pytest.mark.parametrize("option", ["--disk", "--hostname", "--ssh-key", "--join", "--join-code-file", "--interface", "--resolvers", "--pick"])
def test_pxe_option_without_a_value_says_so(work, option):
    r = run(PXE, option, cwd=work)
    assert r.returncode != 0 and "needs a value" in r.stderr and "unbound" not in r.stderr


def test_pxe_passes_generic_pick_and_resolvers_on(work):
    r = _pxe(work, "--generic", "--pick", "smallest", "--resolvers", "192.0.2.53")
    assert r.returncode == 0, r.stderr
    cfg = (work / "http" / "aa-bb-cc-dd-ee-ff.cfg").read_text()
    assert "EFDI_PICK=smallest" in cfg and "/target/etc/efdi/fallback-resolvers" in cfg
    boot = (work / "tftp/debian-installer/amd64/pxelinux.cfg/01-aa-bb-cc-dd-ee-ff").read_text()
    assert "hostname=" not in boot, "--generic names the machine itself"


def _netinst(work):
    """A stand-in netinst ISO: only what make-installer.sh reads."""
    tree = work / "cd" / "install.amd"
    tree.mkdir(parents=True)
    (tree / "vmlinuz").write_bytes(b"k")
    (tree / "initrd.gz").write_bytes(subprocess.run(["gzip", "-9"], input=b"", capture_output=True, check=True).stdout)
    subprocess.run(["xorriso", "-as", "mkisofs", "-quiet", "-o", str(work / "netinst.iso"), "-J", "-r", str(work / "cd")], check=True, capture_output=True)


def _preseed_in(iso, work):
    subprocess.run(["xorriso", "-osirrox", "on", "-indev", str(iso), "-extract", "/install.amd/initrd.gz", str(work / "initrd")], check=True, capture_output=True)
    out = work / "unpacked"
    out.mkdir()
    subprocess.run("gzip -dc ../initrd | cpio -id --quiet", shell=True, cwd=out, check=True)
    return (out / "preseed.cfg").read_text()


@needs_iso_tools
@pytest.mark.skipif(shutil.which("cpio") is None, reason="cpio is not installed")
def test_an_iso_with_a_named_card_has_one_early_command(work):
    """The card choice is base64 in an ISO build, so the old line was not found and the preseed kept two early_command lines."""
    _netinst(work)
    r = run(INST, "--iso", "netinst.iso", "--generic", "--ssh-key", "op.pub", "--interface", "enp3s0", "--no-netbird-package", "--out", "i.iso", cwd=work)
    assert r.returncode == 0, r.stderr
    cfg = _preseed_in(work / "i.iso", work)
    assert len([l for l in cfg.splitlines() if l.startswith("d-i preseed/early_command ")]) == 1
    assert "d-i netcfg/choose_interface select enp3s0" in cfg and "net-step.sh" in cfg


@needs_iso_tools
def test_a_static_seed_address_needs_one_named_card(work):
    """match: e* put the same address on every wired card."""
    r = run(SEED, "--hostname", "host-a", "--ssh-key", "op.pub", "--ip", "192.0.2.9/24", "--gateway", "192.0.2.1", cwd=work)
    assert r.returncode == 2 and "--interface" in r.stderr
    net = _seed(work, "--hostname", "host-a", "--ip", "192.0.2.9/24", "--gateway", "192.0.2.1", "--interface", "enp3s0", name="/network-config")
    assert "  enp3s0:\n    addresses: [192.0.2.9/24]" in net and "match" not in net


@pytest.mark.parametrize("args,word", [
    (["--hostname", "host-a", "--netbird-url", "http://plain.example"], "--netbird-url"),
    (["--hostname", "host-a", "--timezone", "a b"], "--timezone"),
    (["--hostname", "host-a", "--ip", "192.0.2.9/24"], "--gateway"),
    (["--hostname", "bad host"], "--hostname"),
    (["--generic", "--suffix", "host"], "--suffix"),
    (["--generic", "--suffix", "-a b"], "--suffix"),
    (["--hostname", "host-a", "--label", 'x"y'], "--label"),
])
def test_both_builders_refuse_the_same_input(work, args, word):
    for script, tail in ((SEED, []), (INST, ["--preseed-only", "p.cfg", *([] if "--generic" in args else ["--disk", "/dev/sda"])])):
        if script is INST and "--netbird-url" in args:
            continue        # the installer has no NetBird options (tests/test_first_join.py)
        r = run(script, "--ssh-key", "op.pub", *args, *tail, cwd=work)
        assert r.returncode == 2 and word in r.stderr and "unknown option" not in r.stderr, (script.name, r.returncode, r.stderr)


def test_both_builders_refuse_a_quoted_ssh_key_comment(work):
    """The key is written into a shell line of the installer and into YAML."""
    (work / "bad.pub").write_text(PUB.rsplit(" ", 1)[0] + " a'; reboot; '\n")
    for script, tail in ((SEED, []), (INST, ["--disk", "/dev/sda", "--preseed-only", "p.cfg"])):
        r = run(script, "--hostname", "host-a", "--ssh-key", "bad.pub", *tail, cwd=work)
        assert r.returncode == 2 and "--ssh-key" in r.stderr, (script.name, r.stderr)


def test_the_installer_has_neutral_names_unless_given(work):
    plain = _preseed(work, "--generic")
    assert "EFDI-" not in plain and "EFDI edge" not in plain and "efdi-hostname.sh -host;" in plain
    assert "d-i passwd/user-fullname string Debian\n" in plain
    named = _preseed(work, "--generic", "--suffix", "-edge", "--label", "Site A")
    assert "efdi-hostname.sh -edge;" in named and "d-i passwd/user-fullname string Site A\n" in named
    assert "provisioned by Site A installer" in named and "SITE A INSTALL FAILED" in named.upper()


@needs_iso_tools
def test_the_seed_and_the_environment_take_the_names(work, monkeypatch):
    monkeypatch.setenv("EFDI_HOST_SUFFIX", "-edge")
    monkeypatch.setenv("EFDI_LABEL", "Site A")
    data = _seed(work, "--generic")
    assert 'efdi-generic-hostname.sh, "-edge", ""' in data and 'gecos: "Site A"\n' in data and "provisioned by Site A seed" in data


def test_iso_boot_menus_carry_the_label():
    text = INST.read_text()
    assert 'menuentry "$label installer' in text and "say $label installer" in text
