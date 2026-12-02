#!/usr/bin/env python3
"""Rotate the OpenVMS SYSTEM password on a VAXcluster node.

The monitor's plain login path (vms_cmd.VMS.login) cannot pass an
expired-password prompt: VMS accepts the credential, then demands a new
one, and every subsequent DCL command is swallowed by the prompt. This
helper completes that conversation, then verifies the new password works.

Usage (passwords come from the environment, never the command line):

    export VMS_OLD_PW='<current expired SYSTEM password>'
    export VMS_NEW_PW='<new SYSTEM password>'
    python3 scripts/vms_password_rotate.py 192.168.1.137
    python3 scripts/vms_password_rotate.py 192.168.1.138

On OpenVMS the SYSTEM UAF record lives on the shared cluster system disk
(SYS$COMMON:[SYSEXE]SYSUAF.DAT), so a rotation on either node normally
applies to both. Verify with the AUTHORIZE utility afterwards:

    export VMS_PW="$VMS_NEW_PW"
    python3 scripts/vms_uaf.py 192.168.1.137 SYSTEM SHOW

VMS refuses a new password identical to the current one ("New password
must be different from current password"), so VMS_NEW_PW must differ
from VMS_OLD_PW.

After a successful rotation, update the credential the health monitor
uses, otherwise the next scheduled check fails to log in:

  * scripts/vms_cluster_health.py  (PW default)
  * scripts/vms_binfile.py         (argv default)
  * scripts/vms_type.py            (argv default)

Better: export VMS_SYSTEM_PW in the environment that runs the monitor
and leave the literals alone.
"""
import os
import select
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vms_cmd import VMS

NEWPW = os.environ.get("VMS_NEW_PW")
OLDPW = os.environ.get("VMS_OLD_PW")


def read_available(v, seconds):
    """Drain the pty for up to `seconds`, returning the decoded buffer."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        r, _, _ = select.select([v.fd], [], [], 0.5)
        if r:
            try:
                d = os.read(v.fd, 8192)
            except OSError:
                break
            if not d:
                break
            v.buf += d
        else:
            wp, _ = os.waitpid(v.pid, os.WNOHANG)
            if wp != 0:
                break
    return v.buf.decode('latin-1', errors='replace')


def wait_for(v, needle, timeout):
    deadline = time.time() + timeout
    while time.time() < deadline:
        read_available(v, min(1.0, max(0.1, deadline - time.time())))
        if needle.encode() in v.buf:
            return True
    return False


def rotate(host):
    if not OLDPW or not NEWPW:
        print("VMS_OLD_PW and VMS_NEW_PW must both be set in the environment")
        return 2
    if OLDPW == NEWPW:
        print("VMS_NEW_PW must differ from VMS_OLD_PW (VMS rejects a repeat)")
        return 2

    v = VMS(host, "SYSTEM", OLDPW)

    if not wait_for(v, "Username:", 30):
        print(f"[{host}] no Username prompt - banner not served")
        v.logout()
        return 3
    v.buf = b""
    os.write(v.fd, b"SYSTEM\r\n")
    time.sleep(1.5)

    if not wait_for(v, "Password:", 30):
        print(f"[{host}] no Password prompt")
        v.logout()
        return 3
    v.buf = b""
    os.write(v.fd, f"{OLDPW}\r\n".encode())
    time.sleep(3)
    out = read_available(v, 12)
    low = out.lower()

    if "authorization failure" in low:
        print(f"[{host}] AUTHORIZATION FAILURE - old password rejected outright")
        print(out[-600:])
        v.logout()
        return 4

    if "new password:" not in low:
        # No expiry prompt: the credential is still valid, so rotation is
        # not required here. Report the unexpected state rather than
        # forcing a change.
        print(f"[{host}] no expired-password prompt - credential still valid, "
              f"nothing rotated")
        v.logout()
        return 5

    os.write(v.fd, f"{NEWPW}\r\n".encode())
    time.sleep(2)
    v.buf = b""
    out2 = read_available(v, 12)
    low2 = out2.lower()

    if "must be different" in low2:
        print(f"[{host}] VMS rejected the new password as identical to the current one")
        print(out2[-400:])
        v.logout()
        return 6

    if "verification:" in low2:
        os.write(v.fd, f"{NEWPW}\r\n".encode())
        time.sleep(2)
        v.buf = b""
        read_available(v, 12)

    # Verify the new credential reaches a DCL prompt.
    v.buf = b""
    os.write(v.fd, b"SHOW SYSTEM\r\n")
    time.sleep(2)
    res = read_available(v, 25)
    tail = res.rstrip(" \t\r\n\x00")
    if "authorization failure" in res.lower() or "password has expired" in res.lower():
        print(f"[{host}] rotation did not take - login still failing")
        print(res[-600:])
        v.logout()
        return 7
    if not tail.endswith("$"):
        print(f"[{host}] rotation issued but no DCL prompt reached")
        print(res[-600:])
        v.logout()
        return 8

    print(f"[{host}] password rotated, new credential reaches a DCL prompt")
    v.logout()
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(rotate(sys.argv[1]))
