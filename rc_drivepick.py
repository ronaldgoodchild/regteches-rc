"""Version 3's Map and Disconnect windows:  python rc_drivepick.py map | disconnect

Used by the desktop shortcut's right-click items. FTP and SFTP drives are mounted
from the app itself, because they use RC's own logins.
"""
import os
import sys

import drive_pick
import rc_drive_engine as engine
import rc_drives  # noqa: F401  (points the engine at version 3's data)
import rc_icon


def main(argv):
    if argv not in (["map"], ["disconnect"]):
        sys.exit(__doc__)
    if getattr(sys, "frozen", False):               # the installed RC.exe starts itself
        app_command = [sys.executable]
    else:
        app_command = [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "rc_manager.py")]
    rc_icon.claim_taskbar_identity()
    drive_pick.show(engine, argv[0], rc_icon.ICON_FILE, app_command)


if __name__ == "__main__":
    main(sys.argv[1:])
