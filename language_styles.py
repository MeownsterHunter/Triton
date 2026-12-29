# SPDX-License-Identifier: GPL-3.0-only
"""Display alphabets and an original Minionese UI vocabulary, applied before formatting."""
import re
from string import ascii_lowercase, ascii_uppercase

_BHED = "ypltavkrezgmshubxncdijfqow"
AL_BHED = str.maketrans(ascii_lowercase + ascii_uppercase, _BHED + _BHED.upper())
WINGDINGS = str.maketrans(ascii_uppercase + ascii_lowercase,
                         "✌👌👍👎☜☞☝☟🖐☺😐☹💣☠🏳🏱✈☼💧❄🕆✞🕈✠✡☪"
                         "♋♌♍♎♏♐♑♒♓🙰🙵●🔾■□🞐❑❒⬧⧫◆❖⬥⌧⮹⌘")
# A modern cartouche-style spelling of English, using sound groups where practical.
SIGNS = dict(zip(ascii_lowercase, "𓄿𓃀𓎡𓂧𓇋𓆑𓎼𓉔𓇋𓆓𓎡𓃭𓅓𓈖𓍯𓊪𓈎𓂋𓋴𓏏𓅱𓆑𓅱𓐍𓇌𓊃", strict=True))
SIGNS.update(sh="𓈙", ch="𓍿", ph="𓆑", kh="𓐍", ck="𓎡", th="𓏏𓉔", ee="𓇌", oo="𓅱", x="𓎡𓋴")
SOUNDS = re.compile("sh|ch|ph|kh|ck|th|ee|oo|[a-z]")
# Keep format arguments, key bindings, physical labels and units literal.
WORDS = re.compile(r"\{[^{}]+\}|Ctrl\+(?:Shift\+)?[A-Z]|[a-zA-Z]+")
KEEP = {"Triton", "Steam", "Valve", "Hyprland", "Windows", "Linux", "USB", "JSON", "GPL",
        "LT", "RT", "Hz", "ms", "s", "dBm", "FW", "X", "Y", "V", "A", "G", "R", "T", "F"}

# Minionese is improvised. Use short phrases for controls and a consistent vocabulary in help.
PHRASES = {
    "Quit": "Poopaye!", "Quit Triton": "Poopaye Triton!", "Close": "Bai!",
    "Open Triton": "Bello Triton!", "Show Triton": "Bello Triton!", "Hide Triton": "Shh, Triton!",
    "Language": "Bello?", "Themes": "Kolora", "Automation": "Bananamatik",
    "Automation Studio": "Lab Bananamatik", "Undo": "Oopsie", "Redo": "Encore!",
    "Yes": "Si!", "No": "Na!", "New rule": "Nova regla", "Apply": "Papoy!",
    "Apply {mode}": "Papoy {mode}!", "Try an example": "Proba dis!", "Stop now": "Stupa!",
    "Stop simulation": "Stupa prova!", "Wake display": "Bello, TV!", "Wake controller": "Bello, pad!",
    "No events yet": "Nada yeti...", "Rule name": "Noma regla", "Step library": "Caja pasitos",
    "Rule canvas": "Mesa reglas", "Rule triggers": "Go-go", "Delete rule": "Bye regla",
    "Docked": "Pucko!", "Undocked": "Libero!", "Pickup · {grip}": "Upa · {grip}",
    "Recenter": "Centro!", "Stick contact": "Toca palito", "No contact": "No toca",
    "LEFT": "IZZA", "RIGHT": "DECHA", "Left": "Izza", "Right": "Decha", "Both": "Dos",
    "Preview": "Prova", "Live": "Go-go", "Off": "Zzz", "On": "Si", "Fit": "Justo",
    "Signal strength": "Bello-bar", "Signal history": "Diario bello", "Waiting for input": "Bello? Bello?",
    "Battery": "Banana", "Battery level": "Banana %", "Full": "Banana!", "Charging": "Nom nom",
    "Battery rises to {value}%": "Banana ↑ {value}%", "Battery falls to {value}%": "Banana ↓ {value}%",
    "WHEN": "QUANDO", "THEN": "POI", "WITH": "CON", "IF": "SI", "BRANCH": "RAMO",
}
VOCAB = {
    "action": "azione", "actions": "aziones", "activity": "fiesta", "active": "vivo", "add": "plus",
    "all": "tutti", "and": "y", "app": "appo", "application": "appo", "apply": "papoy",
    "auto": "auto", "automation": "bananamatik", "battery": "banana", "both": "dos",
    "branch": "ramo", "branches": "ramos", "button": "boton", "buttons": "botones", "can": "pou",
    "choose": "pikka", "click": "klik", "combo": "kombo", "condition": "si", "conditions": "si-si",
    "connect": "junta", "connection": "junta", "contact": "toca", "controller": "pad", "cooldown": "fresko",
    "create": "makka", "delete": "poopaye", "disabled": "dodo", "disconnect": "bye", "dock": "parka",
    "drag": "tira", "duplicate": "dos!", "each": "cada", "edit": "fixa", "enabled": "vivo", "error": "oops",
    "example": "proba", "failed": "oops!", "file": "ficha", "first": "uno", "for": "por", "from": "de",
    "grip": "mano", "grips": "manos", "gyro": "giro", "hold": "agarra", "idle": "zzz", "in": "en",
    "input": "toca", "is": "es", "launch": "vamos", "left": "izza", "lift": "upa", "live": "go-go",
    "mode": "modo", "motion": "wiggle", "move": "movi", "new": "nova", "no": "na", "not": "no",
    "notify": "bello", "off": "zzz", "on": "si", "open": "abre", "or": "o", "pad": "padda",
    "paused": "dodo", "permission": "prego", "permissions": "prego", "pressure": "squish",
    "preview": "prova", "puck": "pucko", "remove": "bye", "right": "decha", "rule": "regla",
    "rules": "reglas", "run": "vamos", "save": "salva", "saved": "salva!", "second": "dos",
    "select": "pikka", "sensors": "ojitos", "settings": "ajustes", "show": "mira",
    "signal": "bello", "simulate": "proba", "simulation": "prova", "slot": "casa",
    "step": "pasito", "steps": "pasitos", "stick": "palito", "sticks": "palitos",
    "stop": "stupa", "the": "la", "this": "dis", "time": "tempo", "to": "a", "touch": "toca",
    "trigger": "gatillo", "triggers": "gatillos", "unavailable": "nada", "wait": "uno momento",
    "waiting": "momento", "wake": "bello", "when": "quando", "with": "con", "you": "tu", "your": "tu",
}


def render(locale, source):
    if locale == "minionese" and source in PHRASES:
        return PHRASES[source]

    def word(match):
        text = match.group()
        if text.startswith(("{", "Ctrl+")) or text in KEEP:
            return text
        if locale == "al_bhed":
            return text.translate(AL_BHED)
        if locale == "wingdings":
            return text.translate(WINGDINGS)
        if locale == "egy":
            return "".join(SIGNS[s] for s in SOUNDS.findall(text.lower()))
        lower = text.lower()
        value = VOCAB.get(lower, lower.rstrip("e") + "o")
        return value.upper() if text.isupper() else value.capitalize() if text.istitle() else value

    return WORDS.sub(word, source)
