"""Heuristic feature extraction from ChatGPT conversations (the only authorized semantic source).

Only the user's own messages are scanned, so assistant text ("this is done!") never
counts as evidence. We persist only small features: title, keyword counts and short
sentences that match a category (progress, decision, scope change, milestone...).

This module is the replaceable "semantic engine": a future LLM-based extractor only has
to return the same feature dict from conversation_day_features().
"""
import re

from .textutil import clip, keyword_counts, normalize, sentences

FEATURES_VERSION = 2

PROGRESS_MARKERS = [
    "ya funciona", "funciona correctamente", "funciona bien", "quedo listo", "quedo lista", "esta listo",
    "esta lista", "ya esta", "termine", "terminamos", "terminado", "terminada", "complete", "completado",
    "completada", "completamos", "implemente", "implementado", "implementada", "implementamos", "decidi",
    "decidimos", "decision tomada", "vamos con", "elegimos", "resolvi", "resolvimos", "resuelto", "solucionado",
    "solucione", "verificado", "verifique", "validado", "valide", "aprobado", "aprobaron", "entregue",
    "entregado", "entregada", "publicado", "publique", "desplegado", "lanzado", "lance", "cerrado el",
    "listo el", "lista la", "conseguimos", "logre", "logramos",
    "it works", "works now", "is done", "done with", "finished", "shipped", "fixed", "decided", "resolved",
    "verified", "completed", "deployed", "approved", "delivered", "launched",
]

BLOCKER_MARKERS = [
    "bloqueado", "bloqueada", "bloqueo", "atascado", "atascada", "estancado", "no puedo", "no logro",
    "no consigo", "no funciona", "sigue fallando", "sigue sin", "me trabe", "esperando a", "esperando que",
    "dependo de", "no se como", "sin respuesta de", "retrasado", "retraso",
    "stuck", "blocked", "can't", "cannot", "doesn't work", "not working", "still failing", "waiting for",
]

DECISION_MARKERS = [
    "decidi", "decidimos", "vamos con", "elegimos", "elegi", "nos quedamos con", "me quedo con", "opte por",
    "optamos", "la decision es", "decision tomada", "decided", "we'll go with", "going with",
]

INTENT_MARKERS = [
    "quiero crear", "quiero hacer", "quiero construir", "quiero lanzar", "quiero desarrollar", "quiero montar",
    "quiero terminar", "estoy creando", "estoy construyendo", "estoy desarrollando", "estoy haciendo",
    "estoy montando", "estamos construyendo", "estamos desarrollando", "mi proyecto", "mi app", "mi aplicacion",
    "mi web", "mi sitio", "mi tienda", "el proyecto", "el objetivo es", "objetivo es", "la idea es", "mvp",
    "i want to build", "i'm building", "we are building", "my project", "the goal is",
]

WAITING_MARKERS = [
    "algun dia", "cuando tenga tiempo", "mas adelante", "en el futuro", "me gustaria", "a futuro",
    "cuando pueda", "por ahora no", "queda pendiente para", "someday", "one day", "later on",
]

MILESTONE_NEXT_MARKERS = [
    "siguiente paso es", "proximo paso es", "proximo hito", "siguiente hito", "el hito es", "hito:", "meta:",
    "la meta es", "objetivo de esta semana", "para el lanzamiento hay que", "tener listo", "tenerlo listo",
    "next milestone", "next step is",
]

MILESTONE_REACHED_MARKERS = [
    "hito alcanzado", "hito cumplido", "alcanzamos el hito", "cumplimos el hito", "lanzamos", "ya esta en produccion",
    "ya esta publicado", "salimos en vivo", "completamos el hito", "primera version lista", "prototipo terminado",
    "entrega aprobada", "aprobaron la entrega", "milestone reached", "we launched",
]

CRITERION_MARKERS = [
    "estara listo cuando", "listo cuando", "lista cuando", "sabre que", "se considera terminado cuando",
    "criterio", "done when", "complete when",
]

SCOPE_ADD_MARKERS = [
    "hay que anadir", "hay que agregar", "hay que incluir", "hay que integrar", "tambien hay que",
    "tambien necesitamos", "ademas hay que", "ademas necesitamos", "necesitamos integrar", "necesitamos agregar",
    "necesitamos anadir", "vamos a incluir", "vamos a anadir", "vamos a agregar", "vamos a integrar",
    "decidimos incorporar", "decidimos agregar", "decidimos anadir", "decidimos incluir", "decidimos integrar",
    "nuevo requisito", "agregamos al alcance", "ampliamos el alcance", "incorporamos", "we need to add",
    "we will add", "new requirement",
]

SCOPE_CUT_MARKERS = [
    "lo dejamos fuera", "dejamos fuera", "fuera del alcance", "no vamos a hacer", "quitamos", "recortamos",
    "eliminamos del alcance", "lo sacamos", "simplificamos el alcance", "reducimos el alcance", "descartamos",
    "out of scope", "we dropped", "we cut",
]

CLOSING_MARKERS = [
    "proyecto terminado", "cerramos el proyecto", "lo damos por terminado", "proyecto cerrado",
    "ya termine el proyecto", "project is finished", "project closed",
]

# Tentative language: an idea is never a scope change.
IDEA_MARKERS = ["podriamos", "podria", "quizas", "quiza", "tal vez", "seria bueno", "y si", "idea:",
                "se me ocurre", "maybe", "what if", "could we"]

NEGATIONS = {"no", "nunca", "ni", "sin", "not", "never", "isn", "isnt", "hasn", "hasnt", "haven", "didn"}

CATEGORIES = {
    "progress": (PROGRESS_MARKERS, True), "blockers": (BLOCKER_MARKERS, False),
    "decisions": (DECISION_MARKERS, True), "intent": (INTENT_MARKERS, True), "waiting": (WAITING_MARKERS, False),
    "milestone_next": (MILESTONE_NEXT_MARKERS, False), "milestone_reached": (MILESTONE_REACHED_MARKERS, True),
    "criterion": (CRITERION_MARKERS, False), "scope_add": (SCOPE_ADD_MARKERS, True),
    "scope_cut": (SCOPE_CUT_MARKERS, True), "closing": (CLOSING_MARKERS, True),
}

_ALL = {m for ms, _ in CATEGORIES.values() for m in ms} | set(IDEA_MARKERS)
_marker_re = {m: re.compile(r"(?<![a-z])" + re.escape(m) + r"(?![a-z])") for m in _ALL}


def _negated(norm_sentence: str, idx: int) -> bool:
    """A negation among the three words before the marker ("todavía no está terminado")."""
    before = re.findall(r"[a-z]+", norm_sentence[:idx])[-3:]
    return any(w in NEGATIONS for w in before)


def _hit(ns: str, markers, check_negation):
    for m in markers:
        mm = _marker_re[m].search(ns)
        if mm and not (check_negation and _negated(ns, mm.start())):
            return m
    return None


def categorize(text: str) -> dict:
    """{category: [{text, marker}]} for one user message."""
    out = {c: [] for c in CATEGORIES}
    out["ideas"] = 0
    for sentence, is_question in sentences(text):
        if is_question:
            continue
        ns = normalize(sentence)
        hits = {c: _hit(ns, ms, neg) for c, (ms, neg) in CATEGORIES.items()}
        if _hit(ns, IDEA_MARKERS, False):
            out["ideas"] += 1
            hits["scope_add"] = hits["scope_cut"] = None  # tentative: not committed scope
            hits["progress"] = hits["decisions"] = None
        if hits["blockers"]:
            hits["progress"] = None
        if hits["scope_add"] or hits["scope_cut"]:
            hits["progress"] = None  # a scope decision is not progress by itself
            hits["milestone_next"] = None
        for c, m in hits.items():
            if m:
                out[c].append({"text": clip(sentence), "marker": m})
    return out


def find_markers(text: str):
    """Return (progress_sentences, blocker_sentences)."""
    c = categorize(text)
    return c["progress"], c["blockers"]


_NAME_RE = re.compile(r"[A-ZÁÉÍÓÚÑ][\wáéíóúñÁÉÍÓÚÑ]*(?:\s+(?:(?:de|del|la|el|y)\s+)?[A-ZÁÉÍÓÚÑ][\wáéíóúñÁÉÍÓÚÑ]*)*")


def proper_names(texts) -> list[str]:
    """Capitalized word sequences ("Mi Tienda", "Plan Verano"), normalized. Used to recognise
    project names that are made of ordinary words."""
    found = []
    for t in texts:
        for m in _NAME_RE.finditer(t or ""):
            words = normalize(m.group(0)).split()[:6]
            # every contiguous sub-phrase, so "Para De Crear" also yields "de crear"
            for i in range(len(words)):
                for j in range(i + 1, min(len(words), i + 4) + 1):
                    n = " ".join(words[i:j])
                    if len(n) >= 3 and n not in found:
                        found.append(n)
    return found[:40]


def conversation_day_features(title: str, user_texts: list[str]) -> dict:
    """Features for one conversation on one day."""
    counts = keyword_counts(" ".join(user_texts))
    for k, v in keyword_counts(title).items():
        counts[k] += 3 * v  # the auto-generated title is the strongest topic hint
    merged = {c: [] for c in CATEGORIES}
    ideas = 0
    for t in user_texts:
        c = categorize(t)
        ideas += c.pop("ideas")
        for k, v in c.items():
            merged[k] += v
    feats = {
        "v": FEATURES_VERSION,
        "title": (title or "").strip() or "Conversación sin título",
        "keywords": dict(counts.most_common(30)),
        "ideas": ideas,
        "names": proper_names([title] + list(user_texts)),
    }
    feats.update({k: v[:8] for k, v in merged.items()})
    return feats
