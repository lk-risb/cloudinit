"""Secret input files read by make-installer.sh and make-seed.sh. The content is never printed."""
import pathlib
import re
import sys


def setup_key(path):
    """A NetBird setup key is a UUID. A stray character would only be found at the first boot, as "key refused"."""
    secret = pathlib.Path(path).read_text().strip()
    if not re.fullmatch(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}", secret):
        sys.exit("--netbird-key-file: not a NetBird setup key (expected a UUID, XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX; %d characters found, 36 expected)" % len(secret))
    return secret


def password_hash(path):
    crypted = pathlib.Path(path).read_text().strip()
    if not re.fullmatch(r"\$(y|6|5)\$[A-Za-z0-9./$,=-]{8,200}", crypted):
        sys.exit("--console-password-hash-file: not a crypted hash (expected $y$..., $6$... or $5$...; make one with mkpasswd -m yescrypt)")
    return crypted


def join_code(path):
    """The batch code goes into a quoted shell line of the installer: only the characters a code can have."""
    code = pathlib.Path(path).read_text().strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", code):
        sys.exit("--join-code-file: not a batch code (8 to 128 letters, digits, - and _)")
    return code
