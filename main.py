import os
import re
import time
import unicodedata
from typing import Any

import requests
import streamlit as st
from fpdf import FPDF
from indic_transliteration import sanscript
from indic_transliteration.sanscript import transliterate
from streamlit.errors import StreamlitSecretNotFoundError


st.set_page_config(page_title="Hindi Audio Transcriber", page_icon="🎙️", layout="wide")

DEEPGRAM_URL = "https://api.deepgram.com/v1/listen"
DEFAULT_NAMES = ["Akshay", "Rahul", "Devender", "Saurabh", "Deepak", "Pankaj", "Jamuna"]
PUNCT = " ,.?!;:।…\"'()-"
DEVANAGARI = re.compile(r"[\u0900-\u097F]+")

HI_NUMBERS = """0 शून्य/ज़ीरो
1 एक
2 दो
3 तीन
4 चार
5 पाँच/पांच
6 छह/छः/छे
7 सात
8 आठ
9 नौ
10 दस
11 ग्यारह
12 बारह
13 तेरह
14 चौदह
15 पंद्रह/पन्द्रह
16 सोलह
17 सत्रह
18 अठारह
19 उन्नीस
20 बीस
21 इक्कीस
22 बाईस/बाइस
23 तेईस/तेइस
24 चौबीस
25 पच्चीस
26 छब्बीस
27 सत्ताईस/सत्ताइस
28 अट्ठाईस/अठाईस
29 उनतीस
30 तीस
31 इकतीस
32 बत्तीस
33 तैंतीस/तेंतीस
34 चौंतीस
35 पैंतीस
36 छत्तीस
37 सैंतीस
38 अड़तीस
39 उनतालीस
40 चालीस
41 इकतालीस
42 बयालीस
43 तैंतालीस
44 चवालीस/चौवालीस
45 पैंतालीस
46 छियालीस
47 सैंतालीस
48 अड़तालीस
49 उनचास
50 पचास
51 इक्यावन
52 बावन
53 तिरपन/तिरेपन
54 चौवन
55 पचपन
56 छप्पन
57 सत्तावन
58 अट्ठावन/अठावन
59 उनसठ
60 साठ
61 इकसठ
62 बासठ
63 तिरसठ
64 चौंसठ
65 पैंसठ
66 छियासठ
67 सड़सठ
68 अड़सठ
69 उनहत्तर
70 सत्तर
71 इकहत्तर
72 बहत्तर
73 तिहत्तर
74 चौहत्तर
75 पचहत्तर
76 छिहत्तर
77 सतहत्तर
78 अठहत्तर
79 उन्यासी
80 अस्सी
81 इक्यासी
82 बयासी
83 तिरासी
84 चौरासी
85 पचासी
86 छियासी
87 सत्तासी
88 अट्ठासी/अठासी
89 नवासी
90 नब्बे
91 इक्यानवे
92 बानवे
93 तिरानवे
94 चौरानवे
95 पंचानवे
96 छियानवे
97 सत्तानवे
98 अट्ठानवे/अठानवे
99 निन्यानवे"""


def normalize_hindi(text: str) -> str:
    text = unicodedata.normalize("NFD", text).replace("\u093c", "").replace("\u0901", "\u0902")
    return unicodedata.normalize("NFC", text)


HINDI_NUMBER_LOOKUP: dict[str, int] = {}
for _line in HI_NUMBERS.splitlines():
    _number, _spellings = _line.split(" ", 1)
    for _spelling in _spellings.split("/"):
        HINDI_NUMBER_LOOKUP[normalize_hindi(_spelling)] = int(_number)

HINDI_MULTIPLIERS = {
    normalize_hindi(word): value
    for word, value in [
        ("सौ", 100),
        ("हज़ार", 1000),
        ("हजार", 1000),
        ("लाख", 100000),
        ("करोड़", 10**7),
        ("करोड", 10**7),
    ]
}
AMBIGUOUS_NUMBERS = {normalize_hindi("एक"), normalize_hindi("दो")}
NUMBER_UNITS = {
    normalize_hindi(word)
    for word in (
        "बजे दिन मिनट घंटे घंटा हफ्ते महीने साल रुपये रुपए रुपया "
        "प्रतिशत बार लोग"
    ).split()
} | {"percent", "minute", "minutes", "hours", "days", "rupees"}


def to_hinglish(text: str) -> str:
    def convert(match: re.Match[str]) -> str:
        roman = transliterate(match.group(0), sanscript.DEVANAGARI, sanscript.ITRANS).lower()
        for source, target in [
            ("aa", "a"),
            ("ii", "i"),
            ("uu", "u"),
            ("ee", "e"),
            ("~n", "n"),
            (".n", "n"),
            (".N", "n"),
            ("ch", "chh"),
            ("r^i", "ri"),
            ("^", ""),
            (".", ""),
        ]:
            roman = roman.replace(source, target)
        return roman

    return DEVANAGARI.sub(convert, text)


def name_skeleton(text: str) -> str:
    text = text.replace("\u0902", "न").replace("\u0901", "न")
    if DEVANAGARI.search(text):
        text = transliterate(text, sanscript.DEVANAGARI, sanscript.ITRANS)
    consonants = re.sub(r"[^a-z]", "", text.lower())
    return re.sub(r"[aeiou]", "", consonants)


def make_name_lookup(names: list[str]) -> dict[str, str]:
    return {name_skeleton(name): name for name in names if name_skeleton(name)}


def fix_name(token: str, name_lookup: dict[str, str]) -> str:
    core = token.strip(PUNCT)
    skeleton = name_skeleton(core)
    if len(skeleton) < 2 or skeleton not in name_lookup:
        return token
    start = len(token) - len(token.lstrip(PUNCT))
    end = len(token.rstrip(PUNCT))
    return token[:start] + name_lookup[skeleton] + token[end:]


def classify_number(token: str) -> tuple[str, int, str] | None:
    clean = normalize_hindi(token.strip(PUNCT))
    if clean in HINDI_MULTIPLIERS:
        return "m", HINDI_MULTIPLIERS[clean], clean
    if clean in HINDI_NUMBER_LOOKUP:
        return "n", HINDI_NUMBER_LOOKUP[clean], clean
    return None


def hindi_number_value(items: list[tuple[str, int, str]]) -> int:
    total = current = 0
    for kind, value, _ in items:
        if kind == "n":
            current += value
        elif value == 100:
            current = (current or 1) * 100
        else:
            total += (current or 1) * value
            current = 0
    return total + current


def wrap_number(first: str, last: str, replacement: str) -> str:
    first_core = first.strip(PUNCT)
    last_core = last.strip(PUNCT)
    prefix = first[: first.find(first_core)] if first_core else ""
    suffix = last[last.rfind(last_core) + len(last_core) :] if last_core else ""
    return prefix + replacement + suffix


def convert_number_run(
    tokens: list[str], kinds: list[tuple[str, int, str]], next_token: str
) -> list[str]:
    output: list[str] = []
    index = 0
    while index < len(tokens):
        end = index
        while end < len(tokens) and kinds[end][0] == "n" and kinds[end][1] <= 9:
            end += 1
        if end - index >= 5:
            digits = "".join(str(item[1]) for item in kinds[index:end])
            output.append(wrap_number(tokens[index], tokens[end - 1], digits))
            index = end
            continue

        end = index + 1
        while end < len(tokens) and not (
            kinds[end][0] == "n" and kinds[end - 1][0] == "n"
        ):
            end += 1
        group = kinds[index:end]
        if len(group) == 1 and group[0][2] in AMBIGUOUS_NUMBERS:
            following = tokens[end] if end < len(tokens) else next_token
            following = normalize_hindi(following.strip(PUNCT)).lower()
            if (
                following not in NUMBER_UNITS
                and following not in HINDI_NUMBER_LOOKUP
                and following not in HINDI_MULTIPLIERS
            ):
                output.extend(tokens[index:end])
                index = end
                continue
        output.append(
            wrap_number(tokens[index], tokens[end - 1], str(hindi_number_value(group)))
        )
        index = end
    return output


def fix_numbers(tokens: list[str]) -> list[str]:
    kinds = [classify_number(token) for token in tokens]
    output: list[str] = []
    index = 0
    while index < len(tokens):
        if kinds[index] is None:
            output.append(tokens[index])
            index += 1
            continue
        end = index
        while end < len(tokens) and kinds[end] is not None:
            end += 1
        number_kinds = [kind for kind in kinds[index:end] if kind is not None]
        output.extend(
            convert_number_run(
                tokens[index:end],
                number_kinds,
                tokens[end] if end < len(tokens) else "",
            )
        )
        index = end
    return output


def get_api_key() -> str:
    api_key = os.environ.get("DEEPGRAM_API_KEY")
    if api_key:
        return api_key
    try:
        return st.secrets.get("DEEPGRAM_API_KEY", "")
    except StreamlitSecretNotFoundError:
        return ""


def transcribe_audio(audio_data: bytes, content_type: str, api_key: str, names: list[str]) -> dict[str, Any]:
    params: list[tuple[str, str]] = [
        ("model", "nova-3"),
        ("language", "multi"),
        ("diarize", "true"),
        ("smart_format", "true"),
        ("punctuate", "true"),
        ("numerals", "true"),
    ]
    params.extend(("keyterm", name) for name in names)
    response = requests.post(
        DEEPGRAM_URL,
        params=params,
        headers={
            "Authorization": f"Token {api_key}",
            "Content-Type": content_type,
        },
        data=audio_data,
        timeout=600,
    )
    if response.status_code != 200:
        raise RuntimeError(f"Deepgram error ({response.status_code}): {response.text[:1000]}")
    return response.json()


def build_turns(result: dict[str, Any], names: list[str]) -> list[tuple[int, float, str]]:
    try:
        words = result["results"]["channels"][0]["alternatives"][0]["words"]
    except (KeyError, IndexError, TypeError) as error:
        raise ValueError("Deepgram returned an unexpected or empty transcript.") from error
    if not words:
        raise ValueError("No speech was detected in this audio.")

    name_lookup = make_name_lookup(names)
    grouped: list[list[Any]] = []
    last_speaker: int | None = None
    for word in words:
        speaker = int(word.get("speaker", 0)) + 1
        token = fix_name(word.get("punctuated_word", word.get("word", "")), name_lookup)
        if speaker == last_speaker:
            grouped[-1][2].append(token)
        else:
            grouped.append([speaker, float(word.get("start", 0)), [token]])
            last_speaker = speaker

    return [
        (
            speaker,
            start,
            to_hinglish(" ".join(fix_numbers(tokens))),
        )
        for speaker, start, tokens in grouped
    ]


def format_timestamp(seconds: float) -> str:
    return f"{int(seconds // 60):02d}:{int(seconds % 60):02d}"


def format_transcript(turns: list[tuple[int, float, str]]) -> str:
    return "\n\n".join(
        f"Speaker {speaker} [{format_timestamp(start)}]\n{text}"
        for speaker, start, text in turns
    )


def make_pdf(transcript: str) -> bytes:
    pdf = FPDF()
    pdf.set_margins(15, 15, 15)
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", size=11)
    for line in transcript.splitlines():
        safe_line = unicodedata.normalize("NFKD", line).encode("latin-1", "replace").decode("latin-1")
        pdf.multi_cell(0, 6, safe_line)
    return bytes(pdf.output())


st.title("🎙️ Hindi Audio Transcriber")
st.caption("Upload audio to get a speaker-labelled Hinglish transcript and downloadable files.")

with st.sidebar:
    st.header("Transcript settings")
    names_text = st.text_area(
        "Names and correct spellings",
        value=", ".join(DEFAULT_NAMES),
        help="Add names separated by commas. Similar pronunciations such as 'Rahula' will be corrected to 'Rahul'.",
    )
    st.caption("Your Deepgram API key is read from DEEPGRAM_API_KEY or Streamlit Secrets.")

names = [name.strip() for name in re.split(r"[,;\n]+", names_text) if name.strip()]
uploaded_audio = st.file_uploader(
    "Choose an audio file",
    type=["wav", "mp3", "m4a", "flac", "ogg", "webm", "mp4"],
)

if uploaded_audio is not None:
    st.audio(uploaded_audio)

if st.button("Transcribe audio", type="primary", disabled=uploaded_audio is None):
    api_key = get_api_key()
    if not api_key:
        st.error("Set DEEPGRAM_API_KEY in your environment or Streamlit Secrets before transcribing.")
        st.stop()

    try:
        with st.spinner("Uploading audio to Deepgram and preparing your transcript..."):
            result = transcribe_audio(
                uploaded_audio.getvalue(),
                uploaded_audio.type or "application/octet-stream",
                api_key,
                names,
            )
            turns = build_turns(result, names)
    except requests.RequestException as error:
        st.error(f"Could not reach Deepgram: {error}")
        st.stop()
    except (RuntimeError, ValueError) as error:
        st.error(str(error))
        st.stop()

    st.session_state["transcript"] = format_transcript(turns)
    st.success(f"Transcription complete — {len(turns)} speaker turn(s).")

if st.session_state.get("transcript"):
    st.subheader("Transcript")
    transcript = st.text_area(
        "Review or edit the transcript before downloading",
        value=st.session_state["transcript"],
        height=360,
        key="transcript_editor",
    )
    text_file, pdf_file = st.columns(2)
    with text_file:
        st.download_button(
            "Download transcript (.txt)",
            data=transcript,
            file_name="transcript.txt",
            mime="text/plain",
            use_container_width=True,
        )
    with pdf_file:
        st.download_button(
            "Download transcript (.pdf)",
            data=make_pdf(transcript),
            file_name="transcript.pdf",
            mime="application/pdf",
            use_container_width=True,
        )
