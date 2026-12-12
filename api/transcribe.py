"""Vercel function: audio bytes -> Deepgram nova-3 -> speaker turns in Roman script.

Hindi that Deepgram writes in Devanagari is turned into everyday Hinglish
(rahul, akshay, karte, hain), English stays as spoken, numbers become digits.
"""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from difflib import SequenceMatcher
from http.server import BaseHTTPRequestHandler

DG_URL = "https://api.deepgram.com/v1/listen"

# ---------------------------------------------------------------- Devanagari
VOWELS = {"अ": "a", "आ": "A", "इ": "i", "ई": "I", "उ": "u", "ऊ": "U", "ऋ": "ri",
          "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au", "ऍ": "e", "ऑ": "o", "ऎ": "e", "ऒ": "o"}
MATRAS = {"ा": "A", "ि": "i", "ी": "I", "ु": "u", "ू": "U", "ृ": "ri", "े": "e",
          "ै": "ai", "ो": "o", "ौ": "au", "ॅ": "e", "ॉ": "o", "ॆ": "e", "ॊ": "o"}
CONS = {"क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh",
        "ज": "j", "झ": "jh", "ञ": "n", "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh",
        "ण": "n", "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n", "प": "p",
        "फ": "ph", "ब": "b", "भ": "bh", "म": "m", "य": "y", "र": "r", "ल": "l",
        "व": "v", "श": "sh", "ष": "sh", "स": "s", "ह": "h", "ळ": "l",
        "क़": "q", "ख़": "kh", "ग़": "gh", "ज़": "z", "ड़": "r", "ढ़": "rh", "फ़": "f", "य़": "y"}
NUKTA_MAP = {"क": "क़", "ख": "ख़", "ग": "ग़", "ज": "ज़", "ड": "ड़", "ढ": "ढ़", "फ": "फ़", "य": "य़"}
HALANT, NUKTA, ANUSVARA, CANDRA, VISARGA = "्", "़", "ं", "ँ", "ः"
LABIALS = {"p", "ph", "b", "bh", "m"}
SOFT_SECOND = {"r", "y", "l", "v"}  # mitra, satya, shukla: keep the final a

WORDS = {"हाँ": "haan", "हां": "haan", "नहीं": "nahi", "नही": "nahi", "मैं": "main",
         "में": "mein", "मैंने": "maine", "है": "hai", "हैं": "hain", "वह": "woh",
         "वो": "wo", "यह": "yeh", "ये": "ye", "गांव": "gaon", "गाँव": "gaon",
         "क्यों": "kyun", "कहाँ": "kahan", "कहां": "kahan", "यहाँ": "yahan",
         "यहां": "yahan", "वहाँ": "wahan", "वहां": "wahan", "ठीक": "theek",
         "सर": "sir", "मैडम": "madam", "ओके": "ok", "जी": "ji", "भी": "bhi",
         "क्या": "kya", "और": "aur", "हम": "hum", "तुम": "tum", "आप": "aap",
         "कल": "kal", "हूँ": "hoon", "हूं": "hoon", "रुपये": "rupaye", "रुपए": "rupaye", "आज": "aaj", "अब": "ab", "सब": "sab", "कब": "kab", "तब": "tab"}

HI_NUM = {"तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "छः": 6, "छे": 6,
          "सात": 7, "आठ": 8, "नौ": 9, "दस": 10, "ग्यारह": 11, "बारह": 12, "तेरह": 13,
          "चौदह": 14, "पंद्रह": 15, "पन्द्रह": 15, "सोलह": 16, "सत्रह": 17, "अठारह": 18,
          "उन्नीस": 19, "बीस": 20, "पच्चीस": 25, "तीस": 30, "चालीस": 40, "पचास": 50,
          "साठ": 60, "सत्तर": 70, "अस्सी": 80, "नब्बे": 90}
HI_SOFT = {"एक": 1, "दो": 2}  # only as a number before सौ / हज़ार ...
HI_MULT = {"सौ": 100, "हज़ार": 1000, "हजार": 1000, "लाख": 100000,
           "करोड़": 10000000, "करोड": 10000000}
EN_NUM = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
EN_NUM.update({"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
               "seventy": 70, "eighty": 80, "ninety": 90})
EN_MULT = {"hundred": 100, "thousand": 1000, "lakh": 100000, "lakhs": 100000,
           "crore": 10000000, "crores": 10000000, "million": 1000000}
EN_SOFT = {"zero", "one"}  # "this one", "zero" left alone unless part of a number

DEV_DIGITS = str.maketrans("०१२३४५६७८९।॥", "0123456789..")
DEV_RUN = re.compile(r"[ऀ-ॿ]+")


def _units(word):
    """Split a Devanagari word into [consonant, vowel, nasal] units.

    vowel: 'a' inherent, '' after halant, else the matra code.
    """
    units, chars, i = [], list(word), 0
    while i < len(chars):
        c = chars[i]
        if i + 1 < len(chars) and chars[i + 1] == NUKTA and c in NUKTA_MAP:
            c = NUKTA_MAP[c]
            i += 1
        if c in CONS:
            units.append([CONS[c], "a", ""])
        elif c in VOWELS:
            units.append(["", VOWELS[c], ""])
        elif c in MATRAS and units:
            units[-1][1] = MATRAS[c]
        elif c == HALANT and units:
            units[-1][1] = ""
        elif c in (ANUSVARA, CANDRA) and units:
            units[-1][2] = "N"
        elif c == VISARGA and units:
            units[-1][2] = "h"
        i += 1
    return units


def translit_word(word):
    if word in WORDS:
        return WORDS[word]
    u = _units(word)
    if not u:
        return ""
    n = len(u)
    keep = [True] * n
    # word-final schwa: rahul, akshay, kal ... but mitra, devendra
    last = u[-1]
    if n > 1 and last[0] and last[1] == "a" and not last[2]:
        cluster = n >= 2 and u[-2][0] and u[-2][1] == ""
        if not (cluster and last[0] in SOFT_SECOND):
            keep[-1] = False
    # medial schwa between VC _ CV: karate -> karte, apane -> apne
    for i in range(n - 2, 0, -1):
        cur, prev, nxt = u[i], u[i - 1], u[i + 1]
        if (cur[0] and cur[1] == "a" and not cur[2] and prev[1] and keep[i - 1]
                and nxt[0] and nxt[1] and keep[i + 1]):
            keep[i] = False
    out = []
    for i, (c, v, nas) in enumerate(u):
        vowel = v if (v != "a" or keep[i]) else ""
        closed = i + 1 < n and (not keep[i + 1] or u[i + 1][1] == "" or
                                (i + 2 < n and u[i + 1][0] and u[i + 2][0] and u[i + 1][1] == ""))
        closed = closed or (i + 1 == n - 1 and not keep[i + 1])
        if vowel == "A":
            vowel = "aa" if (i == 0 and not c) or closed or (nas and i + 1 < n) else "a"
        elif vowel == "I":
            vowel = "ee" if i < n - 1 and (i == 0 or closed) else "i"
        elif vowel == "U":
            vowel = "oo" if i < n - 1 and (i == 0 or closed) else "u"
        if not c and vowel == "e" and i > 0 and u[i - 1][1]:
            vowel = "ye"  # liye, boliye
        nasal = ""
        if nas == "N":
            nxt = u[i + 1][0] if i + 1 < n else ""
            nasal = "m" if nxt in LABIALS else "n"
        elif nas == "h":
            nasal = "h"
        out.append(c + vowel + nasal)
    return "".join(out)


def _num_words(tokens, nums, soft, mults, key):
    """Join runs of number words into digits. tokens: list of strings."""
    out, i = [], 0
    while i < len(tokens):
        j, total, cur, seen = i, 0, 0, False
        while j < len(tokens):
            w = key(tokens[j])
            nxt = key(tokens[j + 1]) if j + 1 < len(tokens) else ""
            if w in nums and w not in soft:
                cur += nums[w]
            elif w in soft and (nxt in mults or seen):
                cur += nums[w]
            elif w in mults and (seen or w in ("सौ", "hundred")):
                m = mults[w]
                if m == 100:
                    cur = (cur or 1) * 100
                else:
                    total += (cur or 1) * m
                    cur = 0
            elif w == "and" and seen and nxt in nums:
                j += 1
                continue
            else:
                break
            seen = True
            j += 1
        if seen and j > i:
            tail = re.sub(r"^[\wऀ-ॿ]+", "", tokens[j - 1])
            out.append(str(total + cur) + tail)
            i = j
        else:
            out.append(tokens[i])
            i += 1
    return out


def _hi_key(t):
    return re.sub(r"[^ऀ-ॿ]", "", t)


def _en_key(t):
    return re.sub(r"[^a-z]", "", t.lower())


def to_roman(text):
    text = text.translate(DEV_DIGITS)
    toks = text.split()
    toks = _num_words(toks, {**HI_NUM, **HI_SOFT}, set(HI_SOFT), HI_MULT, _hi_key)
    toks = _num_words(toks, {**EN_NUM}, EN_SOFT, EN_MULT, _en_key)
    text = " ".join(toks)
    return DEV_RUN.sub(lambda m: translit_word(m.group(0)), text)


def fix_names(text, names):
    """Replace near-miss spellings with the names the user typed."""
    if not names:
        return text
    lows = [(n.lower(), n) for n in names if len(n) >= 3]

    def rep(m):
        w = m.group(0)
        lw = w.lower()
        best, score = None, 0.0
        for ln, n in lows:
            if abs(len(ln) - len(lw)) > 2 or ln[0] != lw[0]:
                continue
            s = SequenceMatcher(None, ln, lw).ratio()
            if s > score:
                best, score = n, s
        return best if best and score >= 0.7 else w
    return re.sub(r"[A-Za-z]+", rep, text)


def fix_splits(turns):
    """Give a rare speaker's turn back to the previous speaker when it only
    continues an unfinished sentence (diarization split one person in two),
    then join neighbouring turns and number speakers 1, 2, 3 in order."""
    talk = {}
    for t in turns:
        talk[t["speaker"]] = talk.get(t["speaker"], 0) + t["end"] - t["start"]
    total = sum(talk.values()) or 1
    for i in range(1, len(turns)):
        prev, cur = turns[i - 1], turns[i]
        open_end = not re.search(r"[.?!।]$", prev["words"][-1])
        if (talk[cur["speaker"]] / total < 0.1 and open_end
                and cur["start"] - prev["end"] < 0.5):
            cur["speaker"] = prev["speaker"]
    joined = []
    for t in turns:
        if joined and joined[-1]["speaker"] == t["speaker"]:
            joined[-1]["words"] += t["words"]
            joined[-1]["end"] = t["end"]
        else:
            joined.append(t)
    order = {}
    for t in joined:
        t["speaker"] = order.setdefault(t["speaker"], len(order) + 1)
    return joined


def build_turns(words, names):
    turns, last = [], None
    for w in words:
        s = w.get("speaker", 0) + 1
        t = w.get("punctuated_word") or w.get("word", "")
        if s == last:
            turns[-1]["words"].append(t)
            turns[-1]["end"] = w.get("end", 0)
        else:
            turns.append({"speaker": s, "start": w.get("start", 0), "end": w.get("end", 0), "words": [t]})
            last = s
    turns = fix_splits(turns)
    out = []
    for t in turns:
        text = fix_names(to_roman(" ".join(t["words"])), names)
        text = re.sub(r"\s+([,.?!])", r"\1", text).strip()
        if text:
            text = text[0].upper() + text[1:]
        out.append({"speaker": t["speaker"], "start": round(t["start"], 2),
                    "end": round(t["end"], 2), "text": text})
    return out


# ---------------------------------------------------------------- Deepgram
def deepgram(body, ctype, names, key):
    params = [("model", "nova-3"), ("language", "multi"), ("diarize", "true"),
              ("smart_format", "true"), ("punctuate", "true"), ("numerals", "true")]
    for n in names[:50]:
        params.append(("keyterm", n))
    for attempt in (params, params[:6]):  # retry without keyterms if refused
        req = urllib.request.Request(
            DG_URL + "?" + urllib.parse.urlencode(attempt), data=body, method="POST",
            headers={"Authorization": "Token " + key, "Content-Type": ctype})
        try:
            with urllib.request.urlopen(req, timeout=290) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            err = e.read().decode("utf-8", "replace")[:300]
            if e.code == 400 and len(attempt) > 6:
                continue
            raise RuntimeError(f"Deepgram {e.code}: {err}")


def transcribe(body, ctype, names):
    key = os.environ.get("DEEPGRAM_API_KEY", "").strip()
    if not key:
        raise RuntimeError("DEEPGRAM_API_KEY is not set on the server")
    res = deepgram(body, ctype, names, key)
    alt = res["results"]["channels"][0]["alternatives"][0]
    words = alt.get("words", [])
    turns = build_turns(words, names)
    return {"duration": res.get("metadata", {}).get("duration", 0),
            "speakers": len({t["speaker"] for t in turns}), "turns": turns}


class handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        pw = os.environ.get("APP_PASSWORD", "")
        if pw and self.headers.get("X-App-Key", "") != pw:
            return self._send(401, {"error": "password"})
        size = int(self.headers.get("Content-Length") or 0)
        if not size:
            return self._send(400, {"error": "Empty file"})
        body = self.rfile.read(size)
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        names = [n.strip() for n in q.get("names", [""])[0].split(",") if n.strip()]
        ctype = self.headers.get("Content-Type") or "application/octet-stream"
        try:
            self._send(200, transcribe(body, ctype, names))
        except Exception as e:  # noqa: BLE001
            self._send(502, {"error": str(e)})
