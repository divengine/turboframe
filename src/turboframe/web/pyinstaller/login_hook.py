# SPDX-License-Identifier: GPL-3.0-or-later
# TurboFrame's PyInstaller runtime hook (docs/multiuser-web.md, 7.1): it runs before the application's script.
# It marks the executable as having it (turboframe.web.hosted refuses a frozen executable without the mark), and
# for a login context (TURBOFRAME_WEB_ROLE=login) it runs the login desktop and exits: the application's script
# never starts, so the login context runs none of the application's code.
import os
import sys

sys._turboframe_login_hook = True  # turboframe.web.hosted.HOOK_MARK

if os.environ.get("TURBOFRAME_WEB_ROLE") == "login":  # turboframe.web.hosted.ROLE_ENV
    from turboframe.ui.login import main

    main()
    sys.exit(0)
