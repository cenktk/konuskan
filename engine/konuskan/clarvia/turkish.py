"""Turkish words for numbers, and the suffix rules that join endings to them.

Everything here works on spoken words, never on digits: a suffix written after a
numeral ("4'ü", "2025'te", "%50'si") is rebuilt on the word that is actually
said, so vowel harmony, buffer consonants, d/t and the d of "dördü" come out
right whatever the writer typed.
"""

VOWELS = "aeıioöuüâîû"
BACK = "aıouâû"
FRONT = "eiöüî"
ROUNDED = "oöuüû"
VOICELESS = set("fstkçşhp")

_ONES = ["", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"]
_TENS = ["", "on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan"]
_SCALES = ["", "bin", "milyon", "milyar", "trilyon", "katrilyon"]
DIGITS = ["sıfır", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"]
MONTHS = ["", "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos",
          "Eylül", "Ekim", "Kasım", "Aralık"]

# The ordinal ending goes on the last word of the cardinal.
_ORDINAL_LAST = {
    "bir": "birinci", "iki": "ikinci", "üç": "üçüncü", "dört": "dördüncü", "beş": "beşinci",
    "altı": "altıncı", "yedi": "yedinci", "sekiz": "sekizinci", "dokuz": "dokuzuncu",
    "on": "onuncu", "yirmi": "yirminci", "otuz": "otuzuncu", "kırk": "kırkıncı",
    "elli": "ellinci", "altmış": "altmışıncı", "yetmiş": "yetmişinci", "seksen": "sekseninci",
    "doksan": "doksanıncı", "yüz": "yüzüncü", "bin": "bininci", "milyon": "milyonuncu",
    "milyar": "milyarıncı", "trilyon": "trilyonuncu", "sıfır": "sıfırıncı",
}

_LOWER = str.maketrans({"I": "ı", "İ": "i"})
_UPPER = str.maketrans({"i": "İ", "ı": "I"})


def lower(text):
    """Turkish lower case: I -> ı, İ -> i (str.lower would give i̇ and i)."""
    return text.translate(_LOWER).lower()


def upper(text):
    return text.translate(_UPPER).upper()


def last_vowel(word, default="e"):
    for ch in reversed(word):
        if ch in VOWELS:
            return ch
    return default


def is_back(vowel):
    return vowel in BACK


def _three(n):
    h, t, o = n // 100, (n % 100) // 10, n % 10
    parts = []
    if h:
        parts.append("yüz" if h == 1 else _ONES[h] + " yüz")
    if t:
        parts.append(_TENS[t])
    if o:
        parts.append(_ONES[o])
    return " ".join(parts)


def cardinal(n):
    """Integer -> Turkish words. 100 is "yüz", 1000 is "bin", 1000000 "bir milyon"."""
    n = int(n)
    if n == 0:
        return "sıfır"
    if n < 0:
        return "eksi " + cardinal(-n)
    groups = []
    scale = 0
    while n > 0:
        groups.append((n % 1000, scale))
        n //= 1000
        scale += 1
    if scale > len(_SCALES):
        raise ValueError("number too large")
    words = []
    for value, sc in reversed(groups):
        if value == 0:
            continue
        if sc == 1 and value == 1:
            words.append("bin")
        else:
            words.append((_three(value) + (" " + _SCALES[sc] if sc else "")).strip())
    return " ".join(words)


def ordinal(n):
    """42 -> "kırk ikinci"."""
    words = cardinal(n).split()
    words[-1] = _ORDINAL_LAST.get(words[-1], words[-1] + "inci")
    return " ".join(words)


def digits(text, group=0):
    """"0417" -> "sıfır dört bir yedi". With ``group``, a comma every ``group``
    digits gives the listener a pause; a last group of one digit joins the one
    before it."""
    ds = [DIGITS[int(d)] for d in text if d.isdigit()]
    if not group or len(ds) <= group:
        return " ".join(ds)
    chunks = [ds[i:i + group] for i in range(0, len(ds), group)]
    if len(chunks) > 1 and len(chunks[-1]) == 1:
        chunks[-2].extend(chunks.pop())
    return ", ".join(" ".join(c) for c in chunks)


def digit_group(text):
    """A group of a phone number: "532" -> "beş yüz otuz iki", "05" -> "sıfır beş",
    "00" -> "sıfır sıfır", "012" -> "sıfır on iki"."""
    if not text:
        return ""
    if text[0] == "0":
        if len(text) == 1:
            return "sıfır"
        rest = text[1:]
        return "sıfır " + (digit_group(rest) if rest[0] == "0" else cardinal(int(rest)))
    return cardinal(int(text))


def pairs(text):
    """Four digits read in pairs, as in model names: "4090" -> "kırk doksan",
    "1080" -> "on seksen", "4005" -> "kırk sıfır beş", "3000" -> "otuz yüz"
    is avoided: a round hundred stays a cardinal ("üç bin")."""
    if len(text) != 4 or text[2:] == "00" or text[0] == "0":
        return cardinal(int(text))
    head, tail = text[:2], text[2:]
    return cardinal(int(head)) + " " + (("sıfır " + DIGITS[int(tail[1])]) if tail[0] == "0" else cardinal(int(tail)))


# ---- suffixes ----------------------------------------------------------------

def _harmonize(vowel, last):
    """Pick the harmonic variant of a suffix vowel after ``last``."""
    back = last in BACK
    rounded = last in ROUNDED
    if vowel in "ae":
        return "a" if back else "e"
    if vowel in "ıiuü":
        if back:
            return "u" if rounded else "ı"
        return "ü" if rounded else "i"
    return vowel


def _soften(word):
    """Voicing of a final stop before a vowel, only where numbers need it:
    dört -> dörd(ü). Monosyllables like üç, kırk, beş, on keep their consonant."""
    if word == "dört":
        return "dörd"
    return word


def attach_suffix(word, suffix):
    """Join a written suffix to a spoken word, rebuilding it for that word.

    attach_suffix("dört", "ü") -> "dördü"; attach_suffix("altı", "ya") -> "altıya";
    attach_suffix("elli", "si") -> "ellisi"; attach_suffix("beş", "te") -> "beşte";
    attach_suffix("doksan", "larda") -> "doksanlarda"; attach_suffix("on", "da") -> "onda";
    attach_suffix("kırk", "da") -> "kırkta"; attach_suffix("iki", "nin") -> "ikinin".
    """
    s = lower(suffix).strip("'’")
    if not s or not word:
        return word
    w = word
    ends_vowel = w[-1] in VOWELS
    buffer = ""
    rest = s
    if len(s) > 1 and s[0] in "yns" and s[1] in VOWELS:
        buffer, rest = s[0], s[1:]
    if rest[0] in VOWELS:
        if ends_vowel:
            if not buffer:
                buffer = "n" if (len(rest) >= 2 and rest[1] == "n" and rest[0] in "ıiuü" and len(rest) in (2,)) else "y"
        else:
            buffer = ""
            w = _soften(w)
    else:
        buffer = ""
    out = []
    last = last_vowel(w)
    prev = w[-1]
    # "-yor" and a final "-ki" do not harmonize.
    fixed_from = rest.find("yor")
    for i, ch in enumerate(buffer + rest):
        j = i - len(buffer)
        if ch in "ıiuüae" and not (fixed_from >= 0 and j >= fixed_from):
            if not (j == len(rest) - 1 and rest.endswith("ki") and ch == "i"):
                ch = _harmonize(ch, last)
        if j == 0 and ch in "dt":
            ch = "t" if prev in VOICELESS else "d"
        if j == 0 and ch in "cç":
            ch = "ç" if prev in VOICELESS else "c"
        if ch in VOWELS:
            last = ch
        out.append(ch)
        prev = ch
    return w + "".join(out)


def attach_to_phrase(phrase, suffix):
    """Attach a suffix to the last word of a spoken phrase (trailing punctuation kept)."""
    stripped = phrase.rstrip(" ,.")
    tail = phrase[len(stripped):]
    head, _, last = stripped.rpartition(" ")
    joined = attach_suffix(last, suffix)
    return (head + " " + joined if head else joined) + tail


def locative(word):
    return attach_suffix(word, "da")


def dative(word):
    return attach_suffix(word, "a")


def genitive(word):
    return attach_suffix(word, "ın")


def distributive(word):
    """üç -> üçer, altı -> altışar."""
    if word[-1] in VOWELS:
        return word + ("şar" if last_vowel(word) in BACK else "şer")
    return word + ("ar" if last_vowel(word) in BACK else "er")
