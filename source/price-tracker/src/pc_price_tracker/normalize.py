from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Iterable

from .config import ProductGroupConfig


DEFAULT_EXCLUDE_REGEXES = [
    r"\bб\s*/?\s*у\b",
    r"\bused\b",
    r"\brefurbished\b",
    r"\bopen\s*box\b",
    r"уцен",
    r"ноутбук|laptop|mobile",
    r"аксессуар|креплен|держател",
    r"водоблок|water\s*block|waterblock",
    r"пустая\s+коробка|коробка\s+от|упаковка\s+от",
    r"наклейк|стикер",
    r"услуг|ремонт|гаранти|страхов",
]

GPU_VENDOR_ALIASES = {
    "MSI": ["msi"],
    "ASUS": ["asus", "асус", "rog", "tuf"],
    "Gigabyte": ["gigabyte", "гигабайт", "aorus"],
    "Palit": ["palit", "палит"],
    "KFA2": ["kfa2"],
    "Zotac": ["zotac"],
    "Inno3D": ["inno3d", "inno 3d"],
    "PNY": ["pny"],
    "Gainward": ["gainward"],
    "Colorful": ["colorful"],
    "Manli": ["manli"],
    "AFOX": ["afox"],
    "Sapphire": ["sapphire"],
    "PowerColor": ["powercolor", "power color"],
}


def normalize_text(value: str | None) -> str:
    text = html.unescape(value or "")
    text = unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")
    text = re.sub(r"[\u00a0\t\r\n]+", " ", text)
    text = re.sub(r"[-_/.,;:()\[\]{}+]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def compact_model_text(value: str | None) -> str:
    return re.sub(r"[^0-9a-zа-я]+", "", normalize_text(value))


def price_to_float(value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value)
    text = text.replace("\u00a0", " ").replace("₽", "").replace("руб.", "")
    text = re.sub(r"[^\d,.]", "", text)
    if not text:
        return None
    if "," in text and "." in text:
        text = text.replace(" ", "").replace(",", "")
    else:
        text = text.replace(" ", "").replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def has_excluded_terms(title: str, extra_terms: Iterable[str] | None = None) -> bool:
    normalized = normalize_text(title)
    for pattern in DEFAULT_EXCLUDE_REGEXES:
        if re.search(pattern, normalized, flags=re.IGNORECASE):
            return True
    for term in extra_terms or []:
        needle = normalize_text(term)
        if needle and needle in normalized:
            return True
    return False


def matches_group(title: str, group: ProductGroupConfig, global_exclude: Iterable[str] | None = None) -> bool:
    if has_excluded_terms(title, [*(global_exclude or []), *group.exclude]):
        return False

    normalized = normalize_text(title)
    compact = compact_model_text(title)

    if group.include_regex:
        if not _regex_matches(group.include_regex, normalized, compact):
            return False

    if group.include_all:
        if not all(normalize_text(term) in normalized for term in group.include_all):
            return False

    if group.include_any:
        if not any(normalize_text(term) in normalized for term in group.include_any):
            return False

    if not (group.include_regex or group.include_all or group.include_any):
        aliases = [compact_model_text(alias) for alias in group.aliases]
        if aliases and not any(alias and alias in compact for alias in aliases):
            return False

    return True


def _regex_matches(pattern_text: str, normalized: str, compact: str) -> bool:
    pattern = re.compile(pattern_text, flags=re.IGNORECASE)
    if pattern.search(normalized):
        return True

    # Marketplace titles often collapse model names: RTX5070Ti, i5-14600KF.
    # Config regexes stay readable, while this compact variant handles those cards.
    compact_pattern = pattern_text.replace(r"\b", "")
    compact_pattern = re.sub(r"\\s[+*?]?", "", compact_pattern)
    compact_pattern = compact_pattern.replace(r"\s", "")
    try:
        return re.search(compact_pattern, compact, flags=re.IGNORECASE) is not None
    except re.error:
        return False


def extract_vendor(title: str, configured_vendors: Iterable[str] | None = None) -> str | None:
    normalized = normalize_text(title)
    configured = [vendor for vendor in configured_vendors or [] if vendor]

    for vendor in configured:
        vendor_norm = normalize_text(vendor)
        if re.search(rf"\b{re.escape(vendor_norm)}\b", normalized):
            return vendor

    for vendor, aliases in GPU_VENDOR_ALIASES.items():
        for alias in aliases:
            if re.search(rf"\b{re.escape(normalize_text(alias))}\b", normalized):
                return vendor

    if "ryzen" in normalized or "amd" in normalized:
        return "AMD"
    if "intel" in normalized or "core i" in normalized:
        return "Intel"
    return None


def stable_external_id(store: str, url: str, title: str) -> str:
    import hashlib

    basis = f"{store}|{url}|{normalize_text(title)}"
    return hashlib.sha1(basis.encode("utf-8")).hexdigest()[:20]


def status_for_price(current: float | None, previous: float | None, target: float | None) -> str:
    if current is None:
        return "нет данных"
    if target is not None and current <= target:
        return "ниже цели"
    if previous is None:
        return "без изменений"
    if current < previous:
        return "подешевело"
    if current > previous:
        return "подорожало"
    return "без изменений"
