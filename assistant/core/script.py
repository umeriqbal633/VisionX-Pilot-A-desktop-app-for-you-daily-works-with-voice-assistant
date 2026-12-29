"""Writing-system checks. Speech-to-text may return Urdu (Arabic script), Latin (English /
Roman Urdu) or, wrongly, Devanagari for Roman Urdu speech. Devanagari must never get through."""
from __future__ import annotations

import re
import unicodedata

DEVANAGARI = re.compile(r"[ऀ-ॿ꣠-ꣿ]")
ARABIC = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]")
NON_LATIN_RUN = re.compile(
    r"[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿ऀ-ॿ꣠-ꣿ]"
    r"[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿ऀ-ॿ꣠-ꣿ\s،؟۔.,!?]*"
)


def has_devanagari(text: str) -> bool:
    return bool(DEVANAGARI.search(text or ""))


def has_arabic(text: str) -> bool:
    return bool(ARABIC.search(text or ""))


def script_of(text: str) -> str:
    """'devanagari', 'urdu', 'latin', or 'mixed' (for logs and the script test tool)."""
    dev, ara = has_devanagari(text), has_arabic(text)
    latin = bool(re.search(r"[A-Za-z]", text or ""))
    if dev:
        return "devanagari"
    if ara and latin:
        return "mixed"
    return "urdu" if ara else "latin"


_DOTTED = {"क": "ق", "ख": "خ", "ग": "غ", "ज": "ز", "ड": "ڑ", "ढ": "ڑھ", "फ": "ف"}       # letter + a dot below
_LETTERS = {
    "अ": "ا", "आ": "آ", "इ": "ا", "ई": "ئی", "उ": "ا", "ऊ": "او", "ऋ": "ر", "ए": "ے", "ऐ": "اے", "ओ": "و", "औ": "او",
    "क": "ک", "ख": "کھ", "ग": "گ", "घ": "گھ", "ङ": "ن", "च": "چ", "छ": "چھ", "ज": "ج", "झ": "جھ", "ञ": "ن",
    "ट": "ٹ", "ठ": "ٹھ", "ड": "ڈ", "ढ": "ڈھ", "ण": "ن", "त": "ت", "थ": "تھ", "द": "د", "ध": "دھ", "न": "ن",
    "प": "پ", "फ": "پھ", "ब": "ب", "भ": "بھ", "म": "م", "य": "ی", "र": "ر", "ल": "ل", "व": "و", "श": "ش", "ष": "ش",
    "स": "س", "ह": "ہ", "ा": "ا", "ी": "ی", "ू": "و", "े": "ے", "ै": "ے", "ो": "و", "ौ": "و", "ं": "ں", "ँ": "ں", "।": "۔"}


def to_urdu_script(text: str) -> str:
    """Live transcripts sometimes slip into Hindi or Gurmukhi letters: show Urdu and Punjabi in Urdu letters."""
    if re.search("[\u0a01-\u0a71]", text or ""):              # Gurmukhi is laid out like Devanagari, 0x100 further on
        text = text.replace("\u0a70", "\u0a02").replace("\u0a71", "")
        text = "".join(chr(ord(c) - 0x100) if "\u0a01" <= c <= "\u0a4d" else c for c in unicodedata.normalize("NFD", text))
    if not has_devanagari(text):
        return text
    text = unicodedata.normalize("NFD", text)
    text = re.sub("(.)\u093c", lambda m: _DOTTED.get(m[1], m[1]), text)
    text = re.sub("(?<=\u092e\u0948\u0902)(?=\u0928\u0947)", " ", text)       # "main ne" is two words in Urdu
    text = re.sub("[\u0901\u0902](?=[\u0904-\u0939])", "ن", text)             # a nasal inside a word
    text = re.sub("[\u0947\u0948](?=[\u0901-\u0963])", "ی", text)            # "e" inside a word
    return unicodedata.normalize("NFC", "".join(_LETTERS.get(c, "" if DEVANAGARI.match(c) else c) for c in text))


def without_phone(text: str) -> str:
    """Phone numbers stay on screen; nobody wants to hear them."""
    return re.sub(r"\s*\(\+?[\d\s]{7,}\)", "", text)


def speakable(text: str) -> str:
    """A version of a reply that an English voice can read: drops '(+92 ...)' phone numbers and
    replaces quoted Urdu/Devanagari text with 'the message on screen'. The screen always shows
    the original text."""
    text = without_phone(text)
    text = re.sub(r"'[^']*'", lambda m: "the message on screen" if NON_LATIN_RUN.search(m.group()) else m.group(), text)
    return NON_LATIN_RUN.sub("the text on screen ", text).replace("  ", " ").strip()


_ENGLISH = set("""a about again all an and any are at battery be call can cancel close computer could date delete do does email
file find for from give go good hello help how i i'm in internet is it it's joke latest list look lower make me message
mute my new news next no of off okay on open pause play please put read remind reminder repeat restart screen search send set
show some start stop tell text thank thanks that the this time timer to today tomorrow turn up use volume wake weather what
what's whats when where which who why will with write yes you your""".split())
_ROMAN_URDU = set("""abhi acha ae aaj ap aap apna aur baje band bata batao bhai bhej bhejo bolo chahiye chalao da dekho di dikhao dilana
dilao dou ek gaya ha haal haan hai hain han ho hoga hon hoon hua hun hunn jao ji ka kaam kab kahan kaisa kaise kaisi kal kar
karna karo kaun ke khol kholo ki kia kidhar kinna kinni kitna kitne kitni kiven ko koi kon kro kuch kya kyun lagao liye main
mainu mein mera mere meri mujhe nahi nahin naal ne nu oye par phir raha rahi raho ruko sab se shaam subah suna sunao suno
tenu theek tuhada tuhadi tum tumhara tusi vich wala wali wo yaad ye yeh""".split())


def plain_english(text: str) -> bool:
    """Surely English, not Roman Urdu or Punjabi. When in doubt: False."""
    if not text or not text.isascii():
        return False
    words = re.findall(r"[a-z']+", text.lower())
    return any(w in _ENGLISH for w in words) and not any(w in _ROMAN_URDU for w in words)
