"""Handle normalisation to block look-alike (homoglyph) impersonation, e.g. N0VA vs NOVA."""

_CONFUSABLES = str.maketrans(
    {"0": "o", "1": "l", "i": "l", "|": "l", "5": "s", "$": "s", "@": "a", "4": "a"}
)


def normalize_handle(handle: str) -> str:
    lowered = handle.strip().lower().translate(_CONFUSABLES)
    return "".join(ch for ch in lowered if ch.isalnum())
