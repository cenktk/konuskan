"""Turkish text rules: everything that is not a plain word becomes words.

One pass over the text, left to right. At each position every rule that can
start there is tried; the longest match wins (ties go to the rule listed first)
and its verbalizer may decline by returning None. So "TL/kWh" is one per-unit
price rather than a currency followed by a stray unit, and "0555 987 12 34" is
one phone number rather than four integers, without the passes having to run in
a careful order.

A suffix written after any matched form ("4'ü", "2025'te", "TL'yi", "RTX'in",
"A.Ş.'nin") is rebuilt on the last spoken word (turkish.attach_suffix).

The rules are written for what Clarvia actually says on the phone: tesisat and
customer numbers (read digit by digit), phone numbers (in the usual 3-3-2-2
groups), CBS addresses (MAH., SK., No:, Kat:, Daire:), record and ticket codes,
outage times from ISO datetimes, TL amounts with kuruş, per-kWh prices, IBAN,
TC kimlik, plates, e-mail and web addresses.

Output: a string of Turkish words and punctuation, in which letter-by-letter
spellings sit between SPELL_OPEN and SPELL_CLOSE and a written root boundary
("Ankara'da") is marked with ROOT so stress can keep the root's own place.
"""

import re

from .turkish import (DIGITS, MONTHS, attach_to_phrase, cardinal, dative, digit_group, digits, distributive,
                      genitive, locative, lower, ordinal, pairs)

SPELL_OPEN, SPELL_CLOSE, ROOT = "", "", ""

UPPER = "A-ZÇĞİÖŞÜ"
LOWER = "a-zçğıöşüâîû"
LETTER = UPPER + LOWER

# Letter names as Turkish acronyms are read (PTT, KDV, THY): consonant + e,
# except ka and ha.
LETTER_NAMES = {
    "A": "a", "B": "be", "C": "ce", "Ç": "çe", "D": "de", "E": "e", "F": "fe", "G": "ge",
    "Ğ": "yumuşak ge", "H": "ha", "I": "ı", "İ": "i", "J": "je", "K": "ka", "L": "le", "M": "me",
    "N": "ne", "O": "o", "Ö": "ö", "P": "pe", "Q": "kü", "R": "re", "S": "se", "Ş": "şe", "T": "te",
    "U": "u", "Ü": "ü", "V": "ve", "W": "çift ve", "X": "iks", "Y": "ye", "Z": "ze",
}
# Acronyms said the English way, or otherwise not letter by letter in Turkish.
ACRONYMS_SAID = {
    "RTX": "ar ti iks", "GTX": "ci ti iks", "USB": "yu es bi", "HDMI": "eyç di em ay", "CEO": "si i o",
    "CPU": "si pi yu", "GPU": "ci pi yu", "IT": "ay ti", "WC": "ve ce", "DJ": "di cey", "OK": "okey",
    "PC": "pi si", "TC": "te ce", "LED": "led", "NATO": "nato", "UNESCO": "unesko", "AMD": "a me de",
}
# Spoken-only expansions kept from the fastapi-endpoints normalizer (its spec).
INSTITUTIONS = {
    "EPDK": "Enerji Piyasası Düzenleme Kurumu",
    "TEDAŞ": "Türkiye Elektrik Dağıtım Anonim Şirketi",
    "TEİAŞ": "Türkiye Elektrik İletim Anonim Şirketi",
    "EPİAŞ": "Enerji Piyasaları İşletme Anonim Şirketi",
    "TBMM": "Türkiye Büyük Millet Meclisi",
    "YÖK": "Yükseköğretim Kurulu",
    "TÜİK": "Türkiye İstatistik Kurumu",
    "PTT": "Posta ve Telgraf Teşkilatı",
    "OSB": "Organize Sanayi Bölgesi",
}
TECH_ACRONYMS = {
    "API": "uygulama programlama arayüzü", "AI": "yapay zekâ", "TTS": "metinden konuşmaya dönüştürme",
    "SMS": "kısa mesaj", "GPS": "küresel konumlandırma sistemi",
    "IBAN": "iban", "ATM": "bankamatik",
}
# Dotted abbreviations. A value with "|" is "after a number|after a name":
# "123. Sk." is "yüz yirmi üçüncü sokak", "Gül Sk." is "Gül Sokağı".
ABBREVIATIONS = {
    "T.C.": "Türkiye Cumhuriyeti", "Dr.": "Doktor", "Prof.": "Profesör", "Doç.": "Doçent",
    "Av.": "Avukat", "Uzm.": "Uzman", "Yrd.": "Yardımcı", "Müh.": "Mühendis", "Hz.": "Hazreti",
    "vb.": "ve benzeri", "vd.": "ve diğerleri", "vs.": "vesaire", "örn.": "örneğin", "yakl.": "yaklaşık",
    "bkz.": "bakınız", "Tel.": "telefon", "Tel:": "telefon", "Fax:": "faks", "Faks:": "faks",
    "A.Ş.": "Anonim Şirketi", "Ltd.": "Limited", "Şti.": "Şirketi", "San.": "Sanayi", "Tic.": "Ticaret",
    "Mah.": "mahalle|Mahallesi", "MAH.": "mahalle|Mahallesi", "Mh.": "mahalle|Mahallesi",
    "MH.": "mahalle|Mahallesi", "Mahl.": "mahalle|Mahallesi",
    "Cad.": "cadde|Caddesi", "CAD.": "cadde|Caddesi", "Cd.": "cadde|Caddesi", "CD.": "cadde|Caddesi",
    "Sok.": "sokak|Sokağı", "SOK.": "sokak|Sokağı", "Sk.": "sokak|Sokağı", "SK.": "sokak|Sokağı",
    "Bulv.": "bulvar|Bulvarı", "Blv.": "bulvar|Bulvarı", "BLV.": "bulvar|Bulvarı",
    "Apt.": "Apartmanı", "APT.": "Apartmanı", "Ap.": "Apartmanı", "Sit.": "Sitesi", "SİT.": "Sitesi",
    "Bl.": "blok", "Blk.": "blok", "Mevk.": "Mevkii", "Köy.": "Köyü", "Mrk.": "Merkezi",
    "Org.": "Organize", "Böl.": "Bölgesi", "Ünv.": "Üniversitesi", "Üniv.": "Üniversitesi",
    "Hst.": "Hastanesi", "İlk.": "İlkokulu", "No.": "numara", "Nu.": "numara", "P.K.": "posta kutusu",
    "Tic.Ltd.Şti.": "Ticaret Limited Şirketi",
}

UNITS = {
    "kWh": "kilovat saat", "MWh": "megavat saat", "GWh": "gigavat saat", "Wh": "vat saat",
    "kW": "kilovat", "MW": "megavat", "W": "vat", "kVA": "kilovolt amper", "kVAr": "kilovolt amper reaktif",
    "kV": "kilovolt", "V": "volt", "mA": "miliamper", "A": "amper",
    "kHz": "kilohertz", "MHz": "megahertz", "GHz": "gigahertz", "Hz": "hertz",
    "kg": "kilogram", "mg": "miligram", "g": "gram", "ton": "ton",
    "km": "kilometre", "cm": "santimetre", "mm": "milimetre", "m³": "metreküp", "m²": "metrekare",
    "m3": "metreküp", "m2": "metrekare", "m": "metre", "mL": "mililitre", "ml": "mililitre", "L": "litre", "lt": "litre",
    "°C": "santigrat derece", "°F": "fahrenhayt derece", "°": "derece",
    "dk": "dakika", "dak": "dakika", "sn": "saniye", "ms": "milisaniye", "sa": "saat",
    "KB": "kilobayt", "MB": "megabayt", "GB": "gigabayt", "TB": "terabayt",
    "kişi": "kişi", "adet": "adet",
}
RATE_UNITS = {"Gbps": ("saniyede", "gigabit"), "Mbps": ("saniyede", "megabit"), "Kbps": ("saniyede", "kilobit"),
              "km/sa": ("saatte", "kilometre"), "km/s": ("saatte", "kilometre")}
LOCATIVE = {"saat": "saatte", "saniye": "saniyede", "dakika": "dakikada", "kilometre": "kilometrede",
            "metrekare": "metrekarede", "mililitre": "mililitrede", "litre": "litrede", "gün": "günde",
            "ay": "ayda", "yıl": "yılda", "hafta": "haftada"}
TIME_DENOMS = {"sa": "saat", "saat": "saat", "s": "saniye", "sn": "saniye", "dk": "dakika", "h": "saat",
               "gün": "gün", "ay": "ay", "yıl": "yıl", "hafta": "hafta"}
CURRENCIES = {
    "TL": ("lira", "kuruş"), "₺": ("lira", "kuruş"), "TRY": ("lira", "kuruş"), "lira": ("lira", "kuruş"),
    "USD": ("dolar", "sent"), "$": ("dolar", "sent"), "dolar": ("dolar", "sent"),
    "EUR": ("avro", "sent"), "€": ("avro", "sent"), "avro": ("avro", "sent"), "euro": ("avro", "sent"),
    "GBP": ("sterlin", "peni"), "£": ("sterlin", "peni"),
}
SCALES = ("bin", "milyon", "milyar", "trilyon")

# Words in the few words before a number that make it an identifier read digit by
# digit ("tesisat numaranız 04815162"). Strong ones work from four digits up,
# "numara"/"no" alone from five (so "No: 5" stays "numara beş").
ID_WORDS_STRONG = ("tesisat", "abone", "sözleşme", "müşteri", "sayaç", "seri", "kayıt", "başvuru", "talep",
                   "arıza", "bildirim", "referans", "sipariş", "fatura", "takip", "kimlik", "uavt", "kod",
                   "şifre", "pin", "doğrulama", "onay", "hesap", "poliçe", "dosya", "barkod", "ticket", "id")
ID_WORDS_WEAK = ("numara", "no", "nu")
# Words that name the number itself: "numaranız", "no", "kodunuz", "şifreniz".
NUMBER_NOUNS = ("numara", "no", "nu", "kod", "şifre", "pin", "id")
# An identifier written right after its name: "tesisat 4815162", "TC 111…".
ID_NAMES = frozenset(("tesisat", "abone", "sayaç", "tc", "uavt", "kimlik", "iban"))
YEAR_FOLLOWERS = ("yıl", "sene", "ocak", "şubat", "mart", "nisan", "mayıs", "haziran", "temmuz", "ağustos",
                  "eylül", "ekim", "kasım", "aralık", "dönem", "yaz", "kış", "bahar", "güz")
SCORE_WORDS = ("maç", "skor", "sonuç", "bitti", "kazandı", "yendi", "galibiyet", "mağlubiyet", "berabere", "set")
VERSION_WORDS = ("sürüm", "versiyon", "gpt", "python", "ios", "android", "windows", "v")
ORDINAL_NOUNS = ("sokak", "sok", "sk", "cadde", "cad", "cd", "bulvar", "blok", "kat", "daire", "etap", "kısım",
                 "yüzyıl", "yy", "bölüm", "madde", "sayfa", "sınıf", "bölge", "fıkra", "derece", "sıra",
                 "kez", "defa", "gün", "hafta", "ay", "yıl", "mahalle", "mh", "mah", "tur", "el", "kademe")
PAIR_PREFIXES = frozenset("RTX GTX RX GT MX HD".split())
COMMON_SHORT = frozenset("ve bu şu o da de ki mi mı ne en ya ön iç üç on al el il ev iş at su un ay öz aç ak "
                         "ben sen biz siz var yok her çok az ile".split())
TLDS = "com|net|org|edu|gov|info|io|ai|app|dev|biz|co|me|tr"
WEB_WORDS = {"www": "ve ve ve", "com": "kom", "tr": "te re", "http": "", "https": "", "net": "net",
             "org": "org", "gov": "gov", "edu": "edu", "info": "info", "io": "ay o"}

_VOWELS = set("aeıioöuüâîû")
_FINAL_CLUSTERS = frozenset("rt rk nt nk st şt lt lk ft rç nç ks rs rp lp mp rm rn rz ns rd".split())


def spell(letters):
    """Letter names between spell markers: "KDV" -> "ka de ve"."""
    names = [LETTER_NAMES.get(ch, LETTER_NAMES.get(ch.upper(), "")) for ch in letters
             if ch.isalpha()]
    names = [n for n in names if n]
    return SPELL_OPEN + " ".join(names) + SPELL_CLOSE if names else ""


def pronounceable(word):
    """Can a capitalised token be read as a Turkish word ("ASELSAN", "NATO") rather
    than spelled ("PTT", "KDV", "ATM")?"""
    w = lower(word)
    if not any(ch in _VOWELS for ch in w):
        return False
    if len(w) >= 5:
        return True  # long capitals are shouted words (ELEKTRİK), not initialisms
    if len(w) <= 2:
        return w in COMMON_SHORT
    if len(w) >= 2 and w[0] not in _VOWELS and w[1] not in _VOWELS:
        return False
    run = 0
    for ch in w:
        run = run + 1 if ch not in _VOWELS else 0
        if run >= 3:
            return False
    if len(w) >= 2 and w[-1] not in _VOWELS and w[-2] not in _VOWELS and w[-2:] not in _FINAL_CLUSTERS:
        return False
    return True


def say_letters(token):
    """A capitalised token as it is said: known acronym, expansion, word or spelling."""
    if token in CURRENCIES:
        return CURRENCIES[token][0]
    if token in ACRONYMS_SAID:
        return ACRONYMS_SAID[token]
    if token in INSTITUTIONS:
        return INSTITUTIONS[token]
    if token in TECH_ACRONYMS:
        return TECH_ACRONYMS[token]
    if pronounceable(token):
        return lower(token)
    return spell(token)


# ---- amounts -----------------------------------------------------------------

def parse_amount(text, english=False):
    """"1.250,50" -> (1250, "50"); "4,090" -> (4090, ""); "3,5" -> (3, "5");
    "1,250.50" -> (1250, "50") when ``english``. Returns (whole, fraction digits)."""
    text = text.strip()
    if "." in text and "," in text:
        dec = "." if text.rfind(".") > text.rfind(",") else ","
        whole, frac = text.rsplit(dec, 1)
        return int(re.sub(r"[.,]", "", whole)), frac
    for sep in ",.":
        if sep in text:
            parts = text.split(sep)
            if len(parts) > 2 or (len(parts[-1]) == 3 and (sep == "." or english or len(parts[0]) <= 3)):
                return int("".join(parts)), ""
            return int(parts[0]), parts[1]
    return int(text), ""


def decimal_words(whole, frac):
    """3,5 -> "üç virgül beş"; 3,140 and 0,05 are read digit by digit after the comma."""
    head = cardinal(whole)
    if not frac:
        return head
    if len(frac) >= 3 or frac[0] == "0":
        return head + " virgül " + digits(frac)
    return head + " virgül " + cardinal(int(frac))


def money(whole, frac, currency, scale=None):
    main, sub = CURRENCIES[currency]
    if scale:
        amount = cardinal(whole) + " buçuk" if frac == "5" else decimal_words(whole, frac)
        return f"{amount} {scale} {main}"
    if frac and len(frac) > 2:
        return f"{decimal_words(whole, frac)} {main}"
    cents = int(frac.ljust(2, "0")) if frac else 0
    if cents and whole == 0:
        return f"{cardinal(cents)} {sub}"
    out = f"{cardinal(whole)} {main}"
    if cents:
        out += f" {cardinal(cents)} {sub}"
    return out


# ---- the rules -----------------------------------------------------------------

def _alt(keys):
    return "|".join(re.escape(k) for k in sorted(keys, key=len, reverse=True))


NUM_TR = r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?"
NUM_ANY = r"\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d+)?"
_UNIT_ALT = _alt(UNITS)
_CUR_SYMBOLS = "$€£₺"
_CUR_CODES = "TL|TRY|USD|EUR|GBP"
_CUR_AFTER = _alt([k for k in CURRENCIES])
_SUFFIX_RE = re.compile(r"['’]([" + LETTER + r"]+)")
_WORD_RE = re.compile(r"[" + LETTER + r"]+")


class Context:
    def __init__(self, text, start, end):
        self.text, self.start, self.end = text, start, end

    def before(self, n=4):
        return [lower(w) for w in _WORD_RE.findall(self.text[:self.start])[-n:]]

    def after(self, n=2):
        return [lower(w) for w in _WORD_RE.findall(self.text[self.end:])[:n]]

    def before_has(self, stems, n=4):
        return any(w.startswith(s) for w in self.before(n) for s in stems)

    def after_has(self, stems, n=2):
        return any(w.startswith(s) for w in self.after(n) for s in stems)


RULES = []


def rule(pattern, flags=0):
    def register(fn):
        RULES.append((re.compile(pattern, flags), fn))
        return fn
    return register


# ---- addresses on the web, e-mail ----

def _web(text):
    out = []
    for part in re.split(r"([./@_:-])", re.sub(r"^https?://", "", text)):
        if not part:
            continue
        if part in ".":
            out.append("nokta")
        elif part == "@":
            out.append("et")
        elif part == "/":
            out.append("eğik çizgi")
        elif part == "-":
            out.append("tire")
        elif part == "_":
            out.append("alt çizgi")
        elif part == ":":
            continue
        elif part.isdigit():
            out.append(digits(part))
        elif lower(part) in WEB_WORDS:
            if WEB_WORDS[lower(part)]:
                out.append(WEB_WORDS[lower(part)])
        elif pronounceable(part) or len(part) > 4:
            out.append(lower(part))
        else:
            out.append(spell(part))
    return " ".join(out)


@rule(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
def _email(m, ctx):
    return _web(m.group(0))


@rule(r"(?:https?://)?(?:www\.)?[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.(?:" + TLDS + r")(?:\.tr)?\b(?:/[^\s,;!?]*[^\s,;!?.])?")
def _url(m, ctx):
    return _web(m.group(0))


# ---- identifiers ----

@rule(r"\bTR\s?(\d{2})((?:\s?\d{4}){5})\s?(\d{2})\b")
def _iban(m, ctx):
    groups = [m.group(1)] + re.findall(r"\d{4}", m.group(2)) + [m.group(3)]
    return spell("TR") + ", " + ", ".join(digits(g) for g in groups)


@rule(r"(?:\+\s?90[\s.-]?|\b0\s?)\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{2}[\s.-]?\d{2}\b"
      r"|\(0?\d{3}\)\s?\d{3}[\s.-]?\d{2}[\s.-]?\d{2}\b"
      r"|\b5\d{2}[\s.-]?\d{3}[\s.-]?\d{2}[\s.-]?\d{2}\b")
def _phone(m, ctx):
    raw = m.group(0)
    d = re.sub(r"\D", "", raw)
    prefix = ""
    if raw.lstrip().startswith("+"):
        prefix, d = "artı doksan, ", d[2:]
    if len(d) == 11 and d[0] == "0":
        head, d = "sıfır ", d[1:]
    else:
        head = ""
    if len(d) != 10:
        return digits(d, group=3)
    groups = [d[0:3], d[3:6], d[6:8], d[8:10]]
    return prefix + head + ", ".join(digit_group(g) for g in groups)


@rule(r"\b444[\s.-]?(\d)[\s.-]?(\d{3})\b")
def _call_center(m, ctx):
    return f"dört yüz kırk dört, {DIGITS[int(m.group(1))]}, {digit_group(m.group(2))}"


@rule(r"\b(0[1-9]|[1-7]\d|8[01])\s?([A-Z]{1,3})\s?(\d{2,4})\b")
def _plate(m, ctx):
    if m.group(2) in ("TL", "KB", "MB", "GB", "TB", "W", "V", "A", "L", "M", "G"):
        return None
    if not (ctx.before_has(("plaka", "araç", "araba", "otomobil")) or ctx.after_has(("plaka",))):
        if len(m.group(2)) < 2:
            return None
    return f"{cardinal(int(m.group(1)))}, {spell(m.group(2))}, {cardinal(int(m.group(3)))}"


_ID_GROUPS = {6: (3, 3), 7: (3, 4), 8: (4, 4), 9: (3, 3, 3), 10: (3, 3, 2, 2), 11: (3, 3, 3, 2), 12: (4, 4, 4)}


def _id_digits(d):
    """Digit by digit, with a short pause between groups the ear can hold:
    8 digits (tesisat) 4+4, 7 digits 3+4, 11 digits (TC kimlik) 3+3+3+2."""
    sizes = _ID_GROUPS.get(len(d))
    if not sizes:
        return digits(d, group=4)
    out, k = [], 0
    for size in sizes:
        out.append(digits(d[k:k + size]))
        k += size
    return ", ".join(out)


def _id_context(ctx):
    """"strong" when the number is named as an identifier ("tesisat numaranız",
    "doğrulama kodunuz", "tesisat 4815162"), "weak" for a bare "numara"/"no",
    else None. "Aboneliğiniz 2019 yılında" or "Faturanız 2026 Ocak" is not one."""
    words = ctx.before(4)
    if not words:
        return None
    prev = words[-1]
    if prev in ID_NAMES:
        return "strong"
    if prev.startswith(NUMBER_NOUNS):
        if any(w.startswith(ID_WORDS_STRONG) for w in words[:-1]) or prev.startswith(("kod", "şifre", "pin")):
            return "strong"
        return "weak"
    return None


def _looks_like_year(d, ctx):
    return len(d) == 4 and 1900 <= int(d) <= 2099 and ctx.after_has(YEAR_FOLLOWERS, n=1)


@rule(r"\b\d{1,4}(?: \d{2,4}){1,3}\b")
def _spaced_id(m, ctx):
    """"11 745 22" after "tesisat numarası": digits, in the groups written."""
    if _id_context(ctx) is None:
        return None
    return ", ".join(digits(g) for g in m.group(0).split())


@rule(r"\b\d{4,}\b")
def _long_number(m, ctx):
    d = m.group(0)
    if _looks_like_year(d, ctx):
        return None
    context = _id_context(ctx)
    if len(d) >= 7 or (context == "strong" and len(d) >= 4) or (context == "weak" and len(d) >= 5) \
            or (d[0] == "0" and len(d) >= 4):
        return _id_digits(d)
    return None


def _code_part(part):
    if part.isdigit():
        return digits(part) if (len(part) >= 3 or part[0] == "0") else cardinal(int(part))
    m = re.fullmatch(r"([A-Za-zÇĞİÖŞÜçğıöşü]+)(\d+)", part)
    if m:
        return _code_part(m.group(1)) + " " + _code_part(m.group(2))
    m = re.fullmatch(r"(\d+)([A-Za-zÇĞİÖŞÜçğıöşü]+)", part)
    if m:
        return _code_part(m.group(1)) + " " + _code_part(m.group(2))
    if part.isupper() and (len(part) <= 3 or not pronounceable(part)):
        return spell(part)
    return say_letters(part) if part.isupper() else lower(part)


@rule(r"(?<![\w-])#?(?=[A-Za-z0-9-]*\d)[A-Za-z0-9]+(?:[-/][A-Za-z0-9]+)+(?![\w-])")
def _code(m, ctx):
    """MOCK-20260805-0417, SN-778899, B-12, TR-001, 20260921-4522."""
    text = m.group(0).lstrip("#")
    parts = re.split(r"[-/]", text)
    has_letters = any(re.search(r"[A-Za-z]", p) for p in parts)
    long_digits = any(p.isdigit() and (len(p) >= 5 or p[0] == "0") for p in parts)
    if not (has_letters or long_digits):
        return None
    if "/" in text and not has_letters:
        return None
    return ", ".join(_code_part(p) for p in parts)


# ---- product and model names ----

@rule(r"\b([" + UPPER + r"]{2,5})\s?(\d{4})\b")
def _model_pairs(m, ctx):
    """RTX 4090 -> ar ti iks kırk doksan; a year after a word in capitals stays a year."""
    letters, number = m.group(1), m.group(2)
    if letters in ("TL", "NO", "TC") or letters in INSTITUTIONS:
        return None
    if letters not in PAIR_PREFIXES and pronounceable(letters):
        return None  # a word in capitals (CBS text: "ADA 1532", "BORÇ 1250"), not a model name
    year = 1900 <= int(number) <= 2099
    if year and letters not in PAIR_PREFIXES:
        return None
    return say_letters(letters) + " " + pairs(number)


@rule(r"\b([A-Za-z]{1,3})(\d{1,4})\b")
def _model_glued(m, ctx):
    """A320, S24, i7, M2."""
    letters, number = m.group(1), m.group(2)
    if letters in ("TR",) or lower(letters) in ("no", "nu"):
        return None
    said = ACRONYMS_SAID.get(letters) or spell(letters)
    return said + " " + (pairs(number) if len(number) == 4 else cardinal(int(number)))


@rule(r"\b(\d)([GK])\b")
def _generation(m, ctx):
    """4G, 5G, 4K."""
    return cardinal(int(m.group(1))) + " " + spell(m.group(2))


# ---- dates and times ----

def _date(day, month, year):
    return f"{cardinal(int(day))} {MONTHS[int(month)]} {cardinal(int(year))}"


def _clock(hour, minute):
    h, mi = int(hour), int(minute)
    if h == 0 and mi == 0:
        return "gece yarısı"
    words = cardinal(h)
    if mi:
        words += " " + ("sıfır " + DIGITS[mi] if mi < 10 else cardinal(mi))
    return words


@rule(r"\b((?:19|20)\d{2})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])(?:[T ]([01]\d|2[0-3]):([0-5]\d)(?::[0-5]\d(?:\.\d+)?)?)?\b")
def _iso_datetime(m, ctx):
    out = _date(m.group(3), m.group(2), m.group(1))
    if m.group(4):
        out += ", saat " + _clock(m.group(4), m.group(5))
    return out


@rule(r"\b(0?[1-9]|[12]\d|3[01])([./-])(0?[1-9]|1[0-2])\2((?:19|20)\d{2})\b")
def _date_dmy(m, ctx):
    return _date(m.group(1), m.group(3), m.group(4))


@rule(r"\b([01]?\d|2[0-3])[:.]([0-5]\d)\s?[-–]\s?([01]?\d|2[0-3])[:.]([0-5]\d)\b")
def _time_range(m, ctx):
    return f"{_clock(m.group(1), m.group(2))} ile {_clock(m.group(3), m.group(4))}"


@rule(r"\b([01]?\d|2[0-3]):([0-5]\d)(?::[0-5]\d)?\b")
def _time(m, ctx):
    return _clock(m.group(1), m.group(2))


@rule(r"\b([01]?\d|2[0-3])\.([0-5]\d)\b(?![.,]\d)")
def _time_dot(m, ctx):
    """"saat 09.30" is a time; "3.50" elsewhere is not."""
    if ctx.before_has(("saat",), n=1) or m.string[m.end():m.end() + 1] in ("'", "’"):
        return _clock(m.group(1), m.group(2))
    return None


# ---- money, percentages, units ----

@rule(r"([" + _CUR_SYMBOLS + r"])\s?(" + NUM_ANY + r")(?:\s?(" + "|".join(SCALES) + r")\b)?")
def _money_symbol_first(m, ctx):
    whole, frac = parse_amount(m.group(2), english=m.group(1) in "$£")
    return money(whole, frac, m.group(1), m.group(3))


@rule(r"(" + NUM_ANY + r")\s?(?:(" + "|".join(SCALES) + r")\s)?\s?(" + _CUR_AFTER + r")(?![" + LETTER + r"])")
def _money_after(m, ctx):
    whole, frac = parse_amount(m.group(1))
    return money(whole, frac, m.group(3), m.group(2))


@rule(r"(\d+)\s?(?:krş|kr)\.?(?![" + LETTER + r"])")
def _kurus(m, ctx):
    return cardinal(int(m.group(1))) + " kuruş"


def _num_words(text):
    whole, frac = parse_amount(text)
    return decimal_words(whole, frac)


@rule(r"(" + NUM_ANY + r")\s?(" + _alt(CURRENCIES) + r")\s?/\s?(" + _UNIT_ALT + r"|ay|yıl|gün)(?![" + LETTER + r"])")
def _per_unit_price(m, ctx):
    """569,4 TL/kWh -> kilovat saat başına beş yüz altmış dokuz lira kırk kuruş."""
    unit = UNITS.get(m.group(3), TIME_DENOMS.get(m.group(3), m.group(3)))
    whole, frac = parse_amount(m.group(1))
    head = LOCATIVE.get(unit, unit + " başına") if unit in ("ay", "yıl", "gün") else unit + " başına"
    return f"{head} {money(whole, frac, m.group(2))}"


@rule(r"(" + NUM_TR + r")\s?(" + _alt(RATE_UNITS) + r")(?![" + LETTER + r"])")
def _rate(m, ctx):
    locative_word, unit = RATE_UNITS[m.group(2)]
    return f"{locative_word} {_num_words(m.group(1))} {unit}"


@rule(r"(" + NUM_TR + r")\s?(" + _UNIT_ALT + r")\s?/\s?(" + NUM_TR + r")\s?(" + _UNIT_ALT + r")(?![" + LETTER + r"])")
def _per_quantity(m, ctx):
    """4 L/100 km -> yüz kilometrede dört litre."""
    denom = UNITS[m.group(4)]
    head = LOCATIVE.get(denom, denom + " başına")
    return f"{_num_words(m.group(3))} {head} {_num_words(m.group(1))} {UNITS[m.group(2)]}"


@rule(r"(" + NUM_TR + r")\s?(" + _UNIT_ALT + r")\s?/\s?(" + _alt(list(UNITS) + list(TIME_DENOMS)) + r")(?![" + LETTER + r"])")
def _per_unit_rate(m, ctx):
    """60 km/sa -> saatte altmış kilometre; 5 mg/kg -> kilogram başına beş miligram."""
    denom = TIME_DENOMS.get(m.group(3)) or UNITS.get(m.group(3), m.group(3))
    head = LOCATIVE.get(denom, denom + " başına")
    return f"{head} {_num_words(m.group(1))} {UNITS[m.group(2)]}"


@rule(r"(" + NUM_TR + r")\s?(" + _UNIT_ALT + r")(?![" + LETTER + r"²³])")
def _unit(m, ctx):
    return f"{_num_words(m.group(1))} {UNITS[m.group(2)]}"


@rule(r"(?<![" + LETTER + r"])(kWh|MWh|kW|MW|kVA|kV|kHz|MHz|GHz|KB|MB|GB|TB)(?![" + LETTER + r"])")
def _bare_unit(m, ctx):
    return UNITS[m.group(1)]


@rule(r"%\s?(" + NUM_TR + r")")
def _percent(m, ctx):
    return "yüzde " + _num_words(m.group(1))


@rule(r"(" + NUM_TR + r")\s?%")
def _percent_after(m, ctx):
    return "yüzde " + _num_words(m.group(1))


@rule(r"‰\s?(" + NUM_TR + r")")
def _permille(m, ctx):
    return "binde " + _num_words(m.group(1))


# ---- addresses ----

@rule(r"\b(?:No|NO|no|Nu|N[º°o])\s?[:.]?\s?(\d+)(?:\s?/\s?(\d+|[" + LETTER + r"])\b)?")
def _door_number(m, ctx):
    out = "numara " + cardinal(int(m.group(1)))
    if m.group(2):
        out += (" bölü " + cardinal(int(m.group(2)))) if m.group(2).isdigit() else " " + spell(m.group(2).upper())
    return out


@rule(r"\b(?:Kat|KAT|K)\s?:\s?(-?\d+)")
def _floor(m, ctx):
    n = int(m.group(1))
    return "kat " + ("eksi " + cardinal(-n) if n < 0 else cardinal(n))


@rule(r"\b(?:Daire|DAİRE|D)\s?:\s?(\d+)")
def _flat(m, ctx):
    return "daire " + cardinal(int(m.group(1)))


@rule(r"\b(?:Blok|BLOK)\s?:\s?([" + UPPER + r"])\b")
def _block(m, ctx):
    return "blok " + spell(m.group(1))


@rule(r"\b(\d+)\.(?=\s*([" + LETTER + r"]+))")
def _ordinal(m, ctx):
    """"123. SOKAK", "3. kat", "2. el": a number with a dot before a lower-case word
    or an address noun is an ordinal; before a capitalised word it ends a sentence."""
    nxt = re.match(r"\s*([" + LETTER + r"]+)", m.string[m.end():]).group(1)
    if lower(nxt).rstrip(".") in ORDINAL_NOUNS or nxt[0].islower():
        return ordinal(int(m.group(1)))
    return None


@rule(r"\b(\d+)['’](?:inci|ıncı|uncu|üncü|nci|ncı|ncu|ncü)\b")
def _ordinal_suffix(m, ctx):
    return ordinal(int(m.group(1)))


@rule(r"\b(\d+)['’](?:ş?er|ş?ar)\b")
def _distributive(m, ctx):
    return distributive(cardinal(int(m.group(1))))


@rule(r"(?m)^([ \t]*)(\d{1,2})[.)]\s+(?=[" + UPPER + r"])")
def _list_marker(m, ctx):
    """"1. Başvuru yapın" at the start of a line: a list item, read as "birinci,"."""
    return m.group(1) + ordinal(int(m.group(2))) + ", "


# ---- ranges, fractions, decimals, plain numbers ----

@rule(r"(?<![\w.,:/-])([1-9]\d{0,3})\s?[-–]\s?([1-9]\d{0,3})(?![\w-]|[.,]\d)")
def _range(m, ctx):
    a, b = cardinal(int(m.group(1))), cardinal(int(m.group(2)))
    if ctx.before_has(SCORE_WORDS, n=5) or ctx.after_has(SCORE_WORDS, n=2):
        return f"{a} {b}"
    return f"{a} ile {b}"


@rule(r"\b([1-9]\d?):([1-9])\b(?![:.,]?\d)")
def _ratio(m, ctx):
    """"2:1 oranında" -> ikiye bir. A one-digit right side cannot be a clock time."""
    return f"{dative(cardinal(int(m.group(1))))} {cardinal(int(m.group(2)))}"


@rule(r"\b7/24\b")
def _seven_24(m, ctx):
    return "yedi yirmi dört"


@rule(r"(?<![\d/.,])([1-9]\d?)\s?/\s?([1-9]\d?)(?![\d/.,])")
def _fraction(m, ctx):
    num, den = int(m.group(1)), int(m.group(2))
    if (num, den) == (1, 2):
        return "yarım"
    if (num, den) == (1, 4):
        return "çeyrek"
    return f"{locative(cardinal(den))} {cardinal(num)}"


@rule(r"(\d+)\s?½")
def _and_half(m, ctx):
    return cardinal(int(m.group(1))) + " buçuk"


@rule(r"\b[vV]?(\d+)\.(\d+)(?:\.(\d+))+\b")
def _version(m, ctx):
    parts = re.findall(r"\d+", m.group(0))
    head = "ve " if m.group(0)[0] in "vV" else ""
    return head + " nokta ".join(cardinal(int(p)) for p in parts)


@rule(r"\b\d{1,3}(?:\.\d{3})+(?:,\d+)?\b")
def _thousands(m, ctx):
    return _num_words(m.group(0))


@rule(r"\b(\d+),(\d+)\b")
def _decimal_comma(m, ctx):
    return decimal_words(int(m.group(1)), m.group(2))


@rule(r"\b(\d+)\.(\d{1,2})\b(?![.,]\d)")
def _decimal_dot(m, ctx):
    """English-style "3.5": "nokta" after a version word, "virgül" otherwise."""
    if ctx.before_has(VERSION_WORDS, n=1):
        return cardinal(int(m.group(1))) + " nokta " + cardinal(int(m.group(2)))
    return decimal_words(int(m.group(1)), m.group(2))


@rule(r"\d+")
def _integer(m, ctx):
    s = m.group(0)
    if len(s) > 1 and s[0] == "0":
        return digits(s)
    if len(s) > 15:
        return digits(s, group=4)
    return cardinal(int(s))


# ---- Roman numerals (only where context makes them numbers) ----

_ROMAN = r"(?:X{0,3})(?:IX|IV|V?I{0,3})"
_ROMAN_VALUES = (("X", 10), ("IX", 9), ("V", 5), ("IV", 4), ("I", 1))


def _roman(text):
    total, i = 0, 0
    while i < len(text):
        for sym, val in _ROMAN_VALUES:
            if text.startswith(sym, i):
                total += val
                i += len(sym)
                break
        else:
            return 0
    return total


@rule(r"\b(Bölüm|Kısım|Cilt|Madde|Ek|Etap|BÖLÜM|ETAP)\s+(" + _ROMAN + r")\b")
def _roman_after_noun(m, ctx):
    n = _roman(m.group(2))
    return f"{ordinal(n)} {lower(m.group(1))}" if n else None


@rule(r"\b(" + _ROMAN + r")\.\s*(?=yüzyıl|Yüzyıl|YÜZYIL|[" + UPPER + r"])")
def _roman_ordinal(m, ctx):
    n = _roman(m.group(1))
    return ordinal(n) + " " if n else None


# ---- signs and symbols ----

@rule(r"(?:(?<=^)|(?<=[\s(]))-(?=\d)")
def _minus(m, ctx):
    return "eksi "


@rule(r"(?:(?<=^)|(?<=[\s(]))\+(?=\d)")
def _plus(m, ctx):
    return "artı "


@rule(r"(?:(?<=^)|(?<=[\s(]))~\s*(?=\d)")
def _approx(m, ctx):
    return "yaklaşık "


_MATH = {"+": "artı", "×": "çarpı", "*": "çarpı", "÷": "bölü", "=": "eşittir", ">": "büyüktür",
         "<": "küçüktür", "≥": "büyük veya eşittir", "≤": "küçük veya eşittir", "≠": "eşit değildir",
         "±": "artı eksi"}


@rule(r"(?<=[\w])(?:\s+(" + _alt(_MATH) + r")\s+|(" + _alt(_MATH) + r"))(?=[\w])")
def _math(m, ctx):
    """An operator between two operands, spaced on both sides or on neither:
    "5 + 3", "5+3"; never the sign of "+90" after a word."""
    return " " + _MATH[m.group(1) or m.group(2)] + " "


@rule(r"\s*&\s*")
def _ampersand(m, ctx):
    return " ve "


@rule(r"#\s*(?=\d)")
def _hash(m, ctx):
    return "numara "


@rule(r"§\s?(\d+(?:\.\d+)*)")
def _section(m, ctx):
    """"§2.1" -> madde iki nokta bir."""
    return "madde " + " nokta ".join(cardinal(int(p)) for p in m.group(1).split("."))


@rule(r"(?<=[" + LETTER + r"0-9])\.(pdf|xlsx|xls|docx|doc|csv|txt|jpg|jpeg|png|mp3|wav|zip)\b", re.IGNORECASE)
def _file_extension(m, ctx):
    """"rapor.pdf" -> rapor nokta pe de fe."""
    return " nokta " + spell(m.group(1).upper())


@rule(r"∞")
def _infinity(m, ctx):
    return "sonsuz"


# ---- words: abbreviations, acronyms, capitals ----

@rule(_alt(ABBREVIATIONS))
def _abbreviation(m, ctx):
    value = ABBREVIATIONS[m.group(0)]
    start = m.start()
    if start and m.string[start - 1].isalpha():
        return None
    if "|" in value:
        after_number, after_name = value.split("|")
        before = m.string[:start].rstrip()
        return after_number if re.search(r"(?:\d|\d\.|" + ROOT + r")$", before) else after_name
    return value


@rule(r"\b([" + UPPER + r"]{2,})(?![" + LOWER + r"])\b")
def _capitals(m, ctx):
    return say_letters(m.group(1))


@rule(r"\b([" + UPPER + r"])\b(?![.'’]\w)")
def _single_letter(m, ctx):
    return spell(m.group(1))


@rule(r"([" + LETTER + r"]+)['’]([" + LOWER + r"]+)")
def _apostrophe_word(m, ctx):
    """"Ankara'da" -> root marker kept for stress, apostrophe dropped."""
    root = m.group(1)
    if root.isupper() and len(root) > 1:
        return attach_to_phrase(say_letters(root), m.group(2))
    return root + ROOT + m.group(2)


# ---- cleanup ----

_EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF←-⇿☀-➿⬀-⯿︀-️‍⃣]+")
_HTML_RE = re.compile(r"<[^<>]{1,40}>")
_MARKDOWN_RE = re.compile(r"(?m)^\s*(?:#{1,6}\s+|[-*•]\s+)|\*\*|__|`")
_DROP_RE = re.compile(r"[©®™\\|`^{}\[\]<>*_\"“”„«»]")


def _cleanup(text):
    text = _EMOJI_RE.sub(" ", text)
    text = _HTML_RE.sub(" ", text)
    text = _MARKDOWN_RE.sub(" ", text)
    text = re.sub(r"\.{3,}|…", "…", text)
    text = re.sub(r"[–—]", " — ", text)
    return text


def normalize(text):
    """Text -> spoken Turkish words and punctuation (see the module docstring)."""
    text = _cleanup(text)
    out = []
    plain = []
    i = 0
    n = len(text)
    while i < n:
        best = None
        ch = text[i]
        prev = text[i - 1] if i else " "
        # Rules start at a digit, a symbol, a capital, or the start of a word.
        if ch.isdigit() or not ch.isalpha() or ch.isupper() or not prev.isalpha():
            for index, (pattern, fn) in enumerate(RULES):
                m = pattern.match(text, i)
                if not m or m.end() == i:
                    continue
                if best and (m.end() < best[0].end()):
                    continue
                if best and m.end() == best[0].end():
                    continue  # earlier rule wins a tie
                said = fn(m, Context(text, m.start(), m.end()))
                if said is None:
                    continue
                best = (m, said)
        if best is None:
            plain.append(ch)
            i += 1
            continue
        m, said = best
        end = m.end()
        suffix = _SUFFIX_RE.match(text, end) if ROOT not in said else None
        if suffix and said.strip():
            closed = said.endswith(SPELL_CLOSE)
            core = said[:-1] if closed else said
            said = attach_to_phrase(core, suffix.group(1)) + (SPELL_CLOSE if closed else "")
            end = suffix.end()
        out.append("".join(plain))
        plain = []
        # keep a space on both sides so spoken words never fuse with plain ones
        out.append(" " + said + " ")
        i = end
    out.append("".join(plain))
    text = "".join(out)
    text = _DROP_RE.sub(" ", text)
    text = re.sub(r"(?<=[" + LETTER + r"])\s*/\s*(?=[" + LETTER + r"])", ", ", text)
    text = text.replace("/", " ")
    text = re.sub(r"(?<=[" + LETTER + r"])-(?=[" + LETTER + r"])", " ", text)
    text = text.replace("-", " ")
    text = re.sub(r"['’]", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\s+([,.;:!?…)])", r"\1", text)
    text = re.sub(r"([,;:])(?:\s*[,;:])+", r"\1", text)
    return text.strip()

