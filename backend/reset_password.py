"""
Sets a new dashboard password, for when the old one is forgotten. Run on
the router (SSH or a keyboard) as the account the router runs as:

    sudo -u "$(stat -c %U /var/lib/chardsoft-router-os)" /opt/chardsoft-router-os/.venv/bin/python /opt/chardsoft-router-os/backend/reset_password.py [username]

The new password is asked twice (never as an argument, so it stays out
of the shell history). Every device signed in to that account is signed
out. Two-step login stays as it is (reset_2fa.py turns it off).
"""

import getpass
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from werkzeug.security import generate_password_hash  # noqa: E402

from services import config, sessions  # noqa: E402
from services.logs import log_event  # noqa: E402
from setup import MIN_PASSWORD, MAX_PASSWORD  # noqa: E402

USERS = "users"

LAYERS = ((config.load_running, config.save_running), (config.load_persistent, config.save_persistent))


def account_names():

    names = set()

    for load, _ in LAYERS:
        users = load(USERS, None)

        if isinstance(users, dict):
            names.update(users)

    return sorted(names)


def set_password(username, password):
    """Writes the new hash to the running and the saved settings."""

    hashed = generate_password_hash(password)

    for load, save in LAYERS:
        users = load(USERS, None)

        if isinstance(users, dict) and isinstance(users.get(username), dict):
            users[username]["password"] = hashed
            save(USERS, users, secret=True)


def ask_password():

    password = getpass.getpass("New password: ")

    if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
        print(f"The password must be {MIN_PASSWORD}-{MAX_PASSWORD} characters.")
        return None

    if getpass.getpass("Repeat it: ") != password:
        print("The passwords do not match.")
        return None

    return password


def main(argv=None):

    argv = sys.argv[1:] if argv is None else argv
    names = account_names()

    if not names:
        print("The router is not set up yet: open /setup to create the account.")
        return 1

    if argv:
        username = argv[0]
    elif len(names) == 1:
        username = names[0]
    else:
        print("Which account? Run again with one of: " + ", ".join(names))
        return 1

    if username not in names:
        print(f"No account '{username}'. Accounts: " + ", ".join(names))
        return 1

    print(f"New password for '{username}'.")

    password = ask_password()

    if password is None:
        return 1

    set_password(username, password)

    signed_out = sessions.remove_user(username)

    log_event("auth", f"Password for {username} reset on the router.", "warning")

    print(f"Done. Sign in with the new password ({signed_out} device(s) signed out).")

    return 0


if __name__ == "__main__":
    sys.exit(main())
