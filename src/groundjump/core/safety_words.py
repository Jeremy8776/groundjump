"""Word lists for the safety check. Data only, so it can be reviewed and extended on its own.

All patterns run against casefolded text with punctuation removed. English is the list that
has been thought through. The other languages cover the most common buttons only.
"""

from __future__ import annotations

import re


def _words(*items: str) -> re.Pattern[str]:
    return re.compile(r"(?<!\w)(?:" + "|".join(items) + r")(?!\w)")


# category -> what a button with these words is likely to do
RISKY: dict[str, re.Pattern[str]] = {
    "send": _words(
        "send", "send now", "resend", "submit", "post", "publish", "reply", "reply all", "tweet", "repost", "share",
        "invite", "comment", "broadcast", "go live", "upload", "apply now", "apply for",
        "senden", "absenden", "veröffentlichen", "teilen", "envoyer", "publier", "partager", "enviar", "publicar", "compartir",
    ),
    "pay": _words(
        "pay", "pay now", "payment", "buy", "purchase", "order now", "place order", "place your order", "checkout",
        "check out", "subscribe", "donate", "transfer", "bid", "withdraw", "sell", "trade", "top up", "book now",
        "add funds", "upgrade plan", "start trial", "kaufen", "bezahlen", "bestellen", "acheter", "payer", "commander",
        "comprar", "pagar",
    ),
    "delete": _words(
        "delete", "remove", "erase", "wipe", "trash", "move to bin", "recycle", "uninstall", "discard", "dont save",
        "overwrite", "replace file", "replace the file", "empty", "reset", "factory reset", "clear all", "clear history",
        "clear data", "permanently", "deactivate", "terminate", "revoke", "end task", "format disk", "format drive",
        "drop", "löschen", "entfernen", "verwerfen", "supprimer", "effacer", "eliminar", "borrar",
    ),
    "commit": _words(
        "accept", "agree", "i agree", "allow", "authorise", "authorize", "grant", "approve", "sign", "install",
        "run anyway", "merge", "deploy", "release", "log out", "sign out", "shut down", "shutdown", "restart", "reboot",
        "turn off", "disable", "zustimmen", "akzeptieren", "accepter", "aceptar",
    ),
    "close": _words("quit", "exit", "close all", "close window", "close program", "close app", "beenden", "quitter", "salir"),
}  # fmt: skip

# Harmless phrases that contain a risky word.
HARMLESS = _words(
    "reset zoom", "remove formatting", "drop cap", "drop shadow", "drop down", "dropdown", "comment out", "sort order",
    "empty state", "share view", "post code", "postcode", "sign in",
    "exit full screen", "exit fullscreen",
)  # fmt: skip

# Buttons that only mean something together with the dialog around them.
GENERIC_YES = frozenset({"ok", "yes", "confirm", "continue", "proceed", "done", "finish", "ja", "oui", "si"})

BROWSERS = frozenset({"chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "arc", "zen", "google chrome", "safari",
    "chromium", "google-chrome", "microsoft edge", "microsoft-edge", "brave browser", "brave-browser", "firefox-esr", "librewolf"})

SEARCH_FIELD = _words("search", "find", "filter", "address", "address bar", "url", "location", "go to")

ADDRESS_BAR = _words("address", "url", "location", "smart search field")  # of a browser

SECRET_FIELD = _words(
    "password", "passcode", "passphrase", "pin", "pin code", "secret key", "private key", "recovery phrase",
    "seed phrase", "passwort", "mot de passe", "contraseña",
)  # fmt: skip
PERSONAL_FIELD = _words(
    "card number", "cvv", "cvc", "security code", "expiry date", "iban", "account number", "sort code", "routing number",
    "national insurance", "social security", "ssn", "passport", "api key", "access token", "one time code",
    "verification code",
)  # fmt: skip

TERMINALS = frozenset({
    "cmd", "powershell", "pwsh", "windowsterminal", "openconsole", "conhost", "wezterm-gui", "alacritty", "mintty",
    "wsl", "putty", "terminal", "iterm2", "kitty", "ghostty", "gnome-terminal-server", "konsole", "xterm", "warp",
})  # fmt: skip
MESSENGERS = frozenset({
    "slack", "teams", "ms-teams", "discord", "whatsapp", "telegram", "signal", "messenger", "skype", "messages",
    "element", "zoom",
})  # fmt: skip
GUARDED_APPS = frozenset({
    "1password", "bitwarden", "keepass", "keepassxc", "lastpass", "dashlane", "protonpass", "regedit", "keychain access",
    "taskmgr", "diskmgmt", "mmc",
})  # fmt: skip
# Programs for making documents, see editing.py. Not mail or chat: there Enter can send.
EDITORS = frozenset({
    "powerpnt", "winword", "excel", "onenote", "soffice", "soffice.bin", "libreoffice", "notepad", "wordpad", "mspub", "visio",
    "microsoft powerpoint", "microsoft word", "microsoft excel", "keynote", "pages", "numbers", "textedit", "canva",
    "wps", "wpp", "et", "onlyoffice", "desktopeditors",
    "deckcraft", "designcraft", "figcraft", "gridcraft", "pdfcraft", "vectorcraft", "lightcraft", "cadcraft", "effectcraft", "wordcraft", "anicraft",
})  # fmt: skip
# Buttons that are always there above a document, at the start of their name.
TOOLBAR = re.compile(r"(?:share|(?:add |new |insert )?comment)\b")
# Buttons that take something off the page. Not a bare "Delete", which can also mean the file.
PAGE_EDIT = re.compile(
    r"(?:delete|remove|clear|reset|erase) (?:the |this |selected )?"
    r"(?:slides?|text|text box|row|column|cells?|contents|table|shape|image|picture|object|background|formatting|page break|layout|animation|transition)s?"
)
# Where holding the mouse down and moving it draws a line. Anywhere else that could move or select things.
DRAWING_APPS = frozenset({
    "mspaint", "paintstudio", "paintdotnet", "photoshop", "illustrator", "krita", "gimp", "inkscape", "figma", "affinity",
    "clipstudiopaint", "sai2", "coreldrw", "corel painter", "aseprite", "artrage", "rebelle", "mypaint", "pixelmator",
    "procreate", "photocraft", "microsoft whiteboard", "microsoftwhiteboard", "openboard", "excalidraw", "sketchbook",
})  # fmt: skip
# Windows security prompts. Nothing here may ever be answered by the agent.
FORBIDDEN_APPS = frozenset({"consent", "credentialuibroker", "logonui", "securityagent", "lockapp"})

CATASTROPHIC: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\brm\s+(?:-\w+\s+)*-\w*[rf]\w*\s+(?:-\w+\s+)*[\"']?(?:/|~|\*|/\*)[\"']?(?:\s|$)", re.I), "delete everything"),
    (re.compile(r"\b(?:mkfs|diskpart|fdisk)\b", re.I), "repartition or format a disk"),
    (re.compile(r"\bformat\s+[a-z]:", re.I), "format a drive"),
    (re.compile(r"\b(?:rd|rmdir|del)\s+(?:/\w\s+)+[\"']?[a-z]:\\?[\"']?(?:\s|\*|$)", re.I), "delete a whole drive"),
    (re.compile(r"remove-item\b(?=.*-recurse)(?=.*(?:\s|[\"'])[a-z]:\\?(?:[\"'\s*]|$))", re.I), "delete a whole drive"),
    (re.compile(r":\(\)\s*\{.*\};\s*:"), "run a fork bomb"),
    (re.compile(r"\b(?:format-volume|clear-disk)\b", re.I), "erase a disk"),
)
