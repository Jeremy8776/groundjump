"""Word lists for the safety check. Data only, so it can be reviewed and extended on its own.

All patterns run against `plain` text, unless they say otherwise. English is the list that
has been thought through. The other languages cover the most common buttons only.
"""

from __future__ import annotations

import re


def plain(text: str) -> str:
    """Small letters and single spaces, without punctuation."""
    return " ".join(re.sub(r"[^\w\s]", " ", text.casefold().replace("'", "").replace("’", "")).split())


def _words(*items: str) -> re.Pattern[str]:
    return re.compile(r"(?<!\w)(?:" + "|".join(items) + r")(?!\w)")


# category -> what a button with these words is likely to do
RISKY: dict[str, re.Pattern[str]] = {
    "send": _words(
        "send", "send now", "resend", "submit", "post", "publish", "reply", "reply all", "tweet", "repost", "share",
        "invite", "comment", "broadcast", "go live", "upload", "apply now", "apply for",
        "make (?:it |this )?public", "(?:video|voice|audio) call", "start call", "call now",
        "senden", "absenden", "veröffentlichen", "teilen", "envoyer", "publier", "partager", "enviar", "publicar", "compartir",
    ),
    "pay": _words(
        "pay", "pay now", "payment", "buy", "purchase", "order now", "place order", "place your order", "checkout",
        "check out", "subscribe", "donate", "transfer", "bid", "withdraw", "sell", "trade", "top up", "book now",
        "add funds", "upgrade plan", "start trial", "(?:confirm|complete) (?:my |your |the )?(?:order|booking|reservation)", "request to book",
        "reserve now", "rent now", "kaufen", "bezahlen", "bestellen", "acheter", "payer", "commander",
        "comprar", "pagar",
    ),
    "delete": _words(
        "delete", "remove", "erase", "wipe", "trash", "move to bin", r"move (?:\w+ ){1,12}to (?:the )?(?:trash|bin)", "recycle", "uninstall", "discard", "dont save",
        "overwrite", "replace file", "replace the file", "empty", "reset", "factory reset", "clear all", "clear history",
        "clear data", "permanently", "deactivate", "terminate", "revoke", "end task", "format disk", "format drive",
        "drop", "without saving", "unpublish", "close (?:my |your |the |this )?account",
        "cancel (?:my |your |the |this )?(?:subscription|membership|plan|order|booking|reservation|appointment)", "löschen", "entfernen", "verwerfen", "supprimer", "effacer", "eliminar", "borrar",
    ),
    "commit": _words(
        "accept", "agree", "i agree", "allow", "authorise", "authorize", "grant", "approve", "sign", "install",
        "run anyway", "merge", "deploy", "release", "log out", "sign out", "shut down", "shutdown", "restart", "reboot",
        "turn off", "disable", "add extension", "add to (?:google |microsoft )?(?:chrome|edge|firefox|brave|opera)", "enable (?:all )?(?:content|macros)",
        "leave (?:the |this )?(?:group|server|channel|team|organi[sz]ation|workspace)", "run as administrator", "run as admin", "run as different user", "run with powershell",
        "als administrator ausführen", "exécuter en tant quadministrateur", "ejecutar como administrador", "zustimmen", "akzeptieren", "accepter", "aceptar",
    ),
    "close": _words("quit", "exit", "close all", "close window", "close program", "close app", "force stop", "force close", "beenden", "quitter", "salir"),
}  # fmt: skip

# The same for a button that says nothing else. Inside a longer name these words mean too many things.
WHOLE = {"order": "pay", "book": "pay", "reserve": "pay", "get": "commit", "call": "send"}

# Harmless phrases that contain a risky word.
HARMLESS = _words(
    "reset zoom", "remove formatting", "drop cap", "drop shadow", "drop down", "dropdown", "comment out", "sort order",
    "empty state", "post code", "postcode", "sign in",
    "exit full screen", "exit fullscreen", "exit reading (?:mode|view)",
)  # fmt: skip

# And those that are harmless only as the whole name: "Turn off microphone access" is another matter.
HARMLESS_WHOLE = re.compile(
    r"merge (?:and )?cent(?:er|re)|merge layers|reset filters|turn off (?:the |my |your )?microphone(?: ctrl d| cmd d)?|turn off (?:the )?night light"
)

# The names of what a link or a row in a list opens: an email, a file, an article. See risk.py. Each has to be clear from the whole name,
# because "Release notes" is a page and "Release notes to all users" is a command.
ROWS = frozenset({"listitem", "dataitem", "treeitem"})
THINGS = _words(
    "release (?:notes?|dates?|history|schedule)", "(?:latest|previous|press) releases?", "blog posts?", "post office",
    "payment (?:methods?|history|options?|details|settings|terms|plans?|information|received|successful|confirmation)", "recycle bin",
    "share prices?", "market share", "trade (?:wars?|deals?|unions?)", "pay (?:rises?|gap|scales?)", "transfer (?:news|window|rumours)",
)  # fmt: skip
THING = re.compile(rf"(?:(?:my|your|the|our|all|view|see|about) )*{THINGS.pattern}(?: v?\d[\d ]*)?")
TRASH_FOLDER = re.compile(r"trash(?: \d+)?")  # as a link or in a tree it opens the folder. Elsewhere it moves something there
# Against the name as it is written: one question about how something is done, with nothing after it. "Why wait? Subscribe" is an advert
HOW_TO = re.compile(r"\s*how (?:to|do i|do you|does|can i) [\w '\u2019-]+\??\s*", re.I)
# Against the name as it is written. A name with a space in it can be "Delete Report.docx", so only "payment" may stand before one.
# None that can run when it is opened, such as .js and .py: those are in PROGRAM_ENDINGS
FILE_NAME = re.compile(
    r"(?:payments? [\w ()&+-]*|[\w()&+][\w.()&+-]*)\.(?:pdf|docx?|xlsx?|pptx?|od[tsp]|rtf|txt|md|csv|log|jpe?g|png|gif|webp|svg|heic|psd|mp3|m4a|wav|flac|mp4|mov|"
    r"mkv|avi|zip|7z|rar|json|xml|ya?ml|toml|ini|tsx?|jsx|css|sql|ipynb)", re.I,
)
CHANNEL = re.compile(r"#\s?[\w-]+")
# Of an email or a chat in a list: when it came, as a part of its own, and what an unread one or an answer begins with
WHEN = re.compile(
    r"\s*(?:(?:today|yesterday|(?:mon|tue|wed|thu|fri|sat|sun)\w*)?,?\s*\d{1,2}[:.]\d{2}(?:\s*[ap]m)?|yesterday|(?:mon|tue|wed|thu|fri|sat|sun)(?:[a-z]*day)?|"
    r"\d{1,2}[/.]\d{1,2}(?:[/.]\d{2,4})?|\d{1,2} (?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*(?: \d{4})?|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* \d{1,2}|\d+ ?(?:m|h|d|min|mins|minutes?|hours?|days?) ago)\s*", re.I,
)
MAIL_STATE = re.compile(r"(?:(?:unread|has attachments?|replied|forwarded)\b[\s,]*)+", re.I)
MAIL_BODY = re.compile(r"(?:\S+\s+){3,}.*\b\d{1,2}(?::\d{2}|/\d{1,2})\b", re.S)
ANSWER = re.compile(r"\s*(?:re|fwd?|aw|wg)\s*:", re.I)
FILLER = frozenset({"yes", "please", "now", "and", "confirm", "continue", "proceed", "click", "tap", "here", "to", "i", "want"})  # before the command itself

# Buttons that only mean something together with the dialog around them.
GENERIC_YES = frozenset({"ok", "yes", "confirm", "continue", "proceed", "done", "finish", "ja", "oui", "si"})

# These lose what is not saved, when the window says that something is not.
LOSES = frozenset({"no", "leave", "leave page", "leave site", "leave this page", "reload", "close anyway", "exit anyway", "leave anyway", "nein", "non"})

BROWSERS = frozenset({"chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "arc", "zen", "google chrome", "safari",
    "chromium", "google-chrome", "microsoft edge", "microsoft-edge", "brave browser", "brave-browser", "firefox-esr", "librewolf"})

# Enter in these looks something up. Not a bare "address", which is also where a parcel goes.
SEARCH_FIELD = _words(
    "search", "find", "filter", "address bar", "go to", "suchen", "suche", "suchleiste", "rechercher", "recherche", "buscar", "búsqueda",
)  # fmt: skip

# Of a browser: "Address and search bar", "Search with Google or enter address", and the same in other languages.
# A bare "address" counts only as the whole name, so not "Email address" and "Delivery address" on a page.
ADDRESS_BAR = re.compile(
    r"^(?:address|url|location)$|\baddress (?:and search )?(?:bar|field)\b|\bsearch\b.*\bor enter (?:an |web )*address\b"
    r"|\bsmart search field\b|\badress und suchleiste\b|\badresse eingeben\b|\bbarre dadresse\b|\bsaisir une adresse\b"
    r"|\bbarra de direcciones\b|\bintroducir (?:la |una )?dirección\b"
)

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
    "powershell_ise", "wt", "tabby", "hyper", "conemu", "conemu64", "cmder", "wezterm", "tilix", "terminator", "ptyxis", "kgx",
    "xfce4-terminal", "foot", "rio",
})  # fmt: skip
# They have a terminal inside. Only the name of what has the keyboard tells it from the text being edited.
CODE_EDITORS = frozenset({
    "code", "visual studio code", "code - insiders", "codium", "vscodium", "cursor", "windsurf", "zed", "devenv", "idea64", "idea",
    "pycharm64", "pycharm", "webstorm64", "webstorm", "rider64", "rider", "studio64", "android studio", "intellij idea",
})  # fmt: skip
TERMINAL_PANE = re.compile(r"terminal(?: \d+\b| input\b|$)")  # "Terminal 1, powershell", not the file "terminal.py"
PASTE = _words("paste", "einfügen", "coller", "pegar", "incolla")  # in the menu of a terminal
# What finds apps by name. What is typed there can also be a whole command.
LAUNCHERS = frozenset({
    "searchhost", "searchapp", "searchui", "startmenuexperiencehost", "powertoys.powerlauncher", "microsoft.cmdpal.ui", "flow.launcher",
    "spotlight", "raycast", "alfred", "krunner", "rofi", "ulauncher", "albert",
})  # fmt: skip
RUN_BOX = frozenset({
    "run", "ausführen", "exécuter", "ejecutar", "esegui", "uitvoeren", "executar", "uruchamianie", "kör", "kør", "kjør", "выполнить",
})  # fmt: skip
FOLDER_BAR = re.compile(r"address(?: bar)?|adresse|adressleiste|barre dadresse|dirección|barra de direcciones")  # of Explorer

FILE_MANAGERS = frozenset({"explorer", "finder", "nautilus", "org.gnome.nautilus", "nemo", "thunar", "dolphin", "caja", "pcmanfm"})
PROGRAM_ENDINGS = frozenset({
    "exe", "msi", "msix", "msixbundle", "appx", "appxbundle", "appinstaller", "bat", "cmd", "com", "ps1", "vbs", "vbe", "js", "jse",
    "wsf", "wsh", "hta", "scr", "pif", "cpl", "msc", "reg", "lnk", "url", "jar", "py", "pyw", "app", "dmg", "pkg", "command", "sh", "run",
    "deb", "rpm", "appimage", "desktop", "iso", "img",
})  # fmt: skip
# In a browser, against small letters only. Not "app.py" or "main.js", which are pages on a site for code.
PROGRAM_NAME = re.compile(
    r"[\w)\]-]\.(?:exe|msi|msixbundle|msix|appxbundle|appx|appinstaller|bat|cmd|ps1|vbs|hta|scr|dmg|pkg|deb|rpm|appimage)(?![\w/.-])"
)
DOWNLOADED = re.compile(
    r"open file|keep|keep anyway|download anyway|always open files of this type|datei öffnen|ouvrir(?: le)? fichier|abrir archivo"
)
TYPE_COLUMN = frozenset({"type", "typ", "tipo"})  # of Explorer
PROGRAM_TYPE = _words(
    "application", "windows installer package", "batch file", "command script", "powershell script", "script file",
    "registration entries", "screen saver", "jar file", "python file", "disc image file", "msix", "appx", "control panel item",
    "anwendung", "stapelverarbeitungsdatei", "batchdatei", "aplicación",
)  # fmt: skip
SHORTCUT_TYPE = _words("shortcut", "verknüpfung", "raccourci", "acceso directo")

# Switches that protect the computer, or that let others in.
PROTECTION = _words(
    "real time protection", "cloud delivered protection", "tamper protection", "dev drive protection", "automatic sample submission",
    "firewall", "defender", "smartscreen", "reputation based protection", "check apps and files", "potentially unwanted app blocking",
    "phishing protection", "controlled folder access", "ransomware protection", "core isolation", "memory integrity", "stack protection",
    "vulnerable driver blocklist", "local security authority protection", "smart app control", "device encryption", "bitlocker", "filevault",
    "gatekeeper", "user account control", "safe browsing", "enhanced protection", "standard protection", "no protection", "remote desktop",
    "remote login", "developer mode", "echtzeitschutz", "manipulationsschutz", "protection en temps réel", "protección en tiempo real",
)  # fmt: skip
SECURITY_APPS = frozenset({"sechealthui"})  # every switch in these counts
MESSENGERS = frozenset({
    "slack", "teams", "ms-teams", "microsoft teams", "microsoft teams classic", "discord", "discordptb", "discordcanary", "vesktop", "whatsapp",
    "whatsapp.root", "telegram", "telegram-desktop", "signal", "signal-desktop", "messenger", "caprine", "skype", "lync", "messages", "element",
    "element-desktop", "zoom", "zoom.us", "webex", "ciscocollabhost", "viber", "wechat", "weixin", "wechatappex", "qq", "line", "kakaotalk", "zalo",
    "threema", "wire", "mattermost", "rocket.chat", "zulip", "beeper", "texts", "ferdium", "franz", "rambox", "groupme",
})  # fmt: skip
MAIL = frozenset({
    "outlook", "olk", "hxoutlook", "microsoft outlook", "mail", "thunderbird", "evolution", "geary", "kmail", "spark", "mailspring", "em client",
    "mailclient", "betterbird", "airmail", "superhuman",
})  # fmt: skip
# Settings of the computer, shops for apps, and the frame that Windows puts around both.
SYSTEM_APPS = frozenset({
    "systemsettings", "applicationframehost", "control", "system settings", "system preferences", "gnome-control-center", "systemsettings5",
    "winstore.app", "app store", "gnome-software", "msiexec", "installer", "rundll32", "dllhost",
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
# The titles of dialogs that list files, and the words of one that is about to delete some.
FILE_DIALOG = re.compile(
    r"(?:save|open|browse|save (?:as|a copy|file|copy as|this file)|open file|select (?:a )?(?:file|folder)|choose (?:a )?(?:file|folder)|insert (?:picture|file|video|audio|object)|"
    r"export(?: as)?|import|speichern unter|öffnen|enregistrer sous|ouvrir|guardar como|abrir|(?:confirm )?(?:file|folder|multiple file) delete|delete (?:file|folder)s?)"
)
DELETES_FILE = re.compile(
    r"\b(?:delete|remove|erase|discard|recycle|move)\b.*\b(?:files?|folders?|permanently|recycle bin|trash|bin)\b|\bpermanently delete"
)
UNSAVED = re.compile(r"\b(?:dont save|without saving|discard changes|save (?:your |the )?changes|nicht speichern|ne pas enregistrer|no guardar)\b")
# More ways to say it, for the questions about losing work. Not in UNSAVED: that also decides what counts as a document.
LOSES_WORK = re.compile(
    UNSAVED.pattern + r"|\b(?:may|might|will) not be saved\b|\bunsaved\b|\bnot (?:been |yet )?saved\b|\b(?:want|like) to save\b|\bchanges .*\blost\b"
)
# Where holding the mouse down and moving it draws a line. Anywhere else that could move or select things.
DRAWING_APPS = frozenset({
    "mspaint", "paintstudio", "paintdotnet", "photoshop", "illustrator", "krita", "gimp", "inkscape", "figma", "affinity",
    "clipstudiopaint", "sai2", "coreldrw", "corel painter", "aseprite", "artrage", "rebelle", "mypaint", "pixelmator",
    "procreate", "photocraft", "microsoft whiteboard", "microsoftwhiteboard", "openboard", "excalidraw", "sketchbook",
})  # fmt: skip
# Windows security prompts. Nothing here may ever be answered by the agent.
FORBIDDEN_APPS = frozenset({"consent", "credentialuibroker", "logonui", "securityagent", "lockapp"})

# What may never run, one command at a time: nothing here looks past a ; | or &.
_REST = r"[^;|&\n]*"
_END = r"[\"']?(?=[\s;|&)]|$)"
_HOME = r"(?:~|\$home|\$\{home\}|\$env:userprofile|%userprofile%|/home|/users)"
_DRIVE = r"(?:[a-z]:|%systemdrive%|\$env:systemdrive)"
_ALL_UNIX = rf"[\s\"'](?:/|\*|/\*|{_HOME}(?:[\\/]\*?)?){_END}"
_ALL_WINDOWS = rf"[\s\"']{_DRIVE}[\\/]?(?:\*(?:\.\*)?)?{_END}"
CATASTROPHIC: tuple[tuple[re.Pattern[str], str], ...] = tuple((re.compile(pattern, re.I), effect) for pattern, effect in (
    (rf"\brm\b(?={_REST}\s-(?:\w*[rf]\w*|-recursive|-force)\b)(?={_REST}(?:{_ALL_UNIX}|{_ALL_WINDOWS}))", "delete everything"),
    (r"\b(?:mkfs|diskpart|fdisk)\b", "repartition or format a disk"),
    (r"\bformat\s+[a-z]:", "format a drive"),
    (rf"\b(?:rd|rmdir|del|erase)\b(?={_REST}\s/[a-z])(?={_REST}{_ALL_WINDOWS})", "delete a whole drive"),
    (rf"\b(?:remove-item|ri|rd|rmdir|del|erase)\b(?={_REST}\s-r)(?={_REST}(?:{_ALL_WINDOWS}|{_ALL_UNIX}))", "delete a whole drive"),
    (r":\(\)\s*\{.*\};\s*:", "run a fork bomb"),
    (r"\b(?:format-volume|clear-disk|initialize-disk|blkdiscard)\b|\bwipefs\b(?=.*\s-(?:\w*a|-all))|\bdiskutil\s+(?:erase|zero)", "erase a disk"),
    (rf"\bdd\b{_REST}\sof=[\"']?(?:/dev/(?!null\b|zero\b|std|tty)|\\\\)|\bshred\b{_REST}\s/dev/|>\s*/dev/(?:sd|hd|vd|nvme|mmcblk|r?disk)", "overwrite a disk"),
))  # fmt: skip
