"""Tiny, dependency-free text helpers (Spanish + English), used only on ChatGPT content."""
import re
import unicodedata
from collections import Counter

STOPWORDS = set("""
a al algo algun alguna ante antes aqui asi aun bien cada casi como con contra cual cuales cuando de del desde
donde dos el ella ellas ellos en entre era eres es esa esas ese eso esos esta estas este esto estos estoy fue
fueron ha han has hay hace hacer hola gracias la las le les lo los mas me mi mis mismo mucho muy nada ni no nos
nuestro o otra otras otro otros para pero poco por porque puede puedes pues que quien quiero se sea ser si
sin sobre solo son su sus tambien tan tengo tiene todo todos tu tus un una uno unos unas vez y ya yo usted
ayuda ayudame dame favor necesito quisiera podrias seria tenemos vamos voy hoy ahora luego despues mejor
the and for with from that this what how why are is was were you your can could would should have has had
not but about into will just get got make need want please thanks hello there their them they then than
also like some more most other only over such very when where which while who whom does did done doing
siguiente proximo paso pasos quiero queremos decidimos decidi estoy estamos funciona termine terminamos tener
listo lista version primera primer gustaria algun dia idea necesitamos vamos usar hay que tambien ademas podriamos
creo crear hacer probe comparemos compara recomiendas cual
""".split())


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.lower()


def stem(token: str) -> str:
    if len(token) > 4 and token.endswith("s"):
        token = token[:-1]
    return token[:6]


def tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", normalize(text)) if len(t) >= 3 and t not in STOPWORDS]


def stems(text: str) -> set[str]:
    return {stem(t) for t in tokens(text)}


def keyword_counts(text: str) -> Counter:
    return Counter(stem(t) for t in tokens(text) if not t.isdigit())


def sentences(text: str):
    """Yield (sentence, is_question)."""
    for m in re.finditer(r"[^.!?\n]+[.!?]*", text or ""):
        s = m.group(0).strip()
        if len(s) >= 3:
            yield s, s.endswith("?") or s.startswith("¿")


def clip(text: str, n: int = 240) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0
