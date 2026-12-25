"""Connecting the candidate's mailbox: what the app shows to guide them, and the check.

Visaly saves application emails in the mailbox's Drafts with the CV and cover letter attached,
sends automatic ones from it, and reads employers' replies, all with an app password the
candidate creates at their email provider and stores themselves in their computer's password
store (Keychain, Credential Manager). Visaly never asks for it, shows it or types it.
"""

import imaplib

from .. import keystore, mail
from . import state

# where each provider makes app passwords, and how it names them
PROVIDERS = {
    "gmail": {"name": "Gmail", "domains": ("gmail.com", "googlemail.com"),
              "two_step": "https://myaccount.google.com/signinoptions/twosv",
              "app_passwords": "https://myaccount.google.com/apppasswords",
              "what": "Google shows a code of 16 letters in four groups, like abcd efgh ijkl mnop."},
    "outlook": {"name": "Outlook", "domains": ("outlook.com", "hotmail.com", "live.com"),
                "two_step": "https://account.live.com/proofs/manage/additional",
                "app_passwords": "https://account.live.com/proofs/manage/additional",
                "what": "On that page, under App passwords, choose Create a new app password. "
                        "Microsoft shows a code of 16 letters."},
    "icloud": {"name": "iCloud Mail", "domains": ("icloud.com", "me.com"),
               "two_step": "https://account.apple.com/account/manage",
               "app_passwords": "https://account.apple.com/account/manage",
               "what": "Under Sign-In and Security, choose App-Specific Passwords. Apple shows a "
                       "code like abcd-efgh-ijkl-mnop."},
    "yahoo": {"name": "Yahoo Mail", "domains": ("yahoo.com",),
              "two_step": "https://login.yahoo.com/myaccount/security/",
              "app_passwords": "https://login.yahoo.com/myaccount/security/app-password",
              "what": "Yahoo shows a code of 16 letters."},
}


def provider(address):
    domain = (address or "").strip().lower().rsplit("@", 1)[-1]
    return next((key for key, p in PROVIDERS.items() if domain in p["domains"]), None)


def status():
    from .inbox import _address  # noqa: PLC0415

    try:
        address = _address(state.folder())
    except ValueError:  # no candidate set up yet
        address = ""
    # stored and looked for in lower case, as mail.imap_for asks for it: an address typed
    # "Ada@Gmail.com" was stored under that spelling and then never found
    key = address.strip().lower()
    which = provider(address)
    try:
        stored = bool(key) and mail.has_secret(key)
    except Exception:  # noqa: BLE001 - the password store itself failed: not stored, said so
        stored = False
    return {
        "address": address,
        "provider": which,
        "provider_info": PROVIDERS.get(which),
        "stored": stored,
        "command": keystore.store_command(mail.KEYCHAIN_SERVICE, key) if key else None,
        "store": keystore.store_name() or "your computer's password store",
        "system": "windows" if keystore.windows() else "mac" if mail.mailapp_available() else "other",
    }


def explain(error):
    """What a failed sign-in means, in the candidate's words."""
    text = str(error)
    low = text.lower()
    if "application-specific password required" in low or "web login required" in low:
        return ("Your provider refused your normal password. Store the app password (the "
                "16-letter code from step 2), not the password you sign in with.")
    if "invalid credentials" in low or "authenticationfailed" in low or "login failed" in low:
        return ("Your provider did not accept the stored app password. It was probably copied "
                "with a missing letter. Create a new one (step 2) and store it again (step 3).")
    if "certificate" in low:
        return ("Visaly could not check your mailbox's security certificate. A network that "
                "inspects traffic (at work or school) can cause this: try another network.")
    if any(w in low for w in ("network is unreachable", "timed out", "nodename nor servname",
                              "getaddrinfo", "connection refused", "no route to host",
                              # Windows and Linux say it in their own words
                              "winerror 10051", "winerror 10060", "winerror 10061",
                              "winerror 10065", "did not properly respond", "actively refused",
                              "temporary failure in name resolution", "name or service not known",
                              "unreachable network", "unreachable host")):
        return ("Visaly could not reach your mailbox: this computer seems to be offline. "
                "Check the internet connection and press Test the connection again.")
    if "too many simultaneous" in low or "[unavailable]" in low:
        return ("Your mailbox is busy with other connections just now. Wait a few minutes and "
                "try again.")
    if "mail_no_password" in low:
        return "No app password is stored yet. Do step 3."
    return f"Visaly could not sign in to your mailbox: {text[:160]}"


def test(connect=None):
    """Sign in to the mailbox and find its Drafts folder. Changes nothing in it."""
    from . import mailer  # noqa: PLC0415

    info = status()
    if not info["address"]:
        return {"ok": False, "error": "Add the email address you apply with on your Profile first."}
    if not info["provider"]:
        return {"ok": False, "error": "Visaly can connect Gmail, Outlook, Hotmail, iCloud and "
                                      "Yahoo addresses. Yours is not one of those yet."}
    try:
        settings = mail.imap_for(info["address"])
    except Exception:  # noqa: BLE001 - the password store itself failed
        settings = None
    if not settings:
        return {"ok": False, "error": "No app password is stored yet. Do step 3."}
    try:
        client = (connect or mail.connect)(settings)
        try:
            drafts = mailer._drafts_folder(client)  # noqa: SLF001
            shown = next((name for _f, quoted, name in mailer.folders(client) if quoted == drafts),
                         drafts.strip('"'))
        finally:
            try:
                client.logout()
            except (imaplib.IMAP4.error, OSError):
                pass
    except RuntimeError as error:
        return {"ok": False, "error": str(error).removeprefix("Mail: ")}
    except (imaplib.IMAP4.error, OSError, ValueError) as error:
        return {"ok": False, "error": explain(error)}
    return {"ok": True, "drafts": shown}
