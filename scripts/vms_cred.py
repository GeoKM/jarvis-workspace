#!/usr/bin/env python3
"""Resolve the OpenVMS SYSTEM password for the VAXcluster tooling.

Resolution order:
  1. $VMS_SYSTEM_PW in the environment
  2. ~/.openclaw/credentials/vms_system_pw (mode 0600, one line)
  3. the legacy literal fallback in the calling script

The credential file is preferred over an in-repo literal so a rotated
password does not have to be committed to version control.
"""
import os

CRED_FILE = os.path.join(os.path.expanduser("~"), ".openclaw", "credentials",
                          "vms_system_pw")


def resolve(fallback=None):
    env = os.environ.get("VMS_SYSTEM_PW")
    if env:
        return env
    try:
        with open(CRED_FILE, "r") as f:
            val = f.read().strip()
        if val:
            return val
    except OSError:
        pass
    return fallback
