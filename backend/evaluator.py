"""Meaning-Based Rubric Evaluator (Python TF-IDF + Cosine Similarity + Synonym Expansion)
and Confidence-Gated Routing Engine.

Matches Mummadi Venkata Sai Dharahas's resume stack: Python, TF-IDF / NLP, scikit-learn concepts.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any, Dict, List, Set

from .math_grader import evaluate_numerical

STOP_WORDS: Set[str] = {
    "the", "a", "an", "is", "are", "was", "were", "to", "of", "in", "for", "on", "with",
    "as", "by", "at", "and", "or", "that", "this", "it", "be", "from", "can", "into",
    "when", "which", "also", "very", "its", "their", "they", "we", "has", "have", "had",
}

SYNONYM_CLUSTERS: List[List[str]] = [
    ["redundancy", "duplicate", "repetition", "repeated", "repeating", "unnecessary copies", "redundant"],
    ["anomaly", "anomalies", "inconsistency", "inconsistent", "error", "corruption", "conflict"],
    ["organize", "structure", "decompose", "split", "separate", "break down", "arrange", "divide"],
    ["atomic", "single value", "indivisible", "one value", "non-repeating", "scalar"],
    ["partial dependency", "part of key", "subset of key", "composite key"],
    ["transitive dependency", "indirect dependency", "chained dependency", "chain"],
    ["foreign key", "reference key", "linked key", "references primary"],
    ["integrity", "consistency", "reliable", "accurate", "valid data"],
    ["performance", "speed", "slow", "latency", "overhead", "query time"],
    ["overfitting", "memorizes", "memorizing", "high variance", "fits noise"],
    ["generalization", "unseen data", "new data", "test accuracy"],
    ["regularization", "penalty", "l1", "l2", "dropout", "pruning", "ridge", "lasso"],
]


def _stem(word: str) -> str:
    w = re.sub(r"[^a-z0-9]", "", word.lower())
    for suf, rep in (
        ("ization", "iz"), ("isation", "iz"), ("ation", ""), ("ition", ""),
        ("ement", ""), ("ment", ""), ("ness", ""), ("ties", "ty"),
        ("tion", ""), ("sion", ""), ("ing", ""), ("ies", "y"), ("ed", ""), ("es", ""), ("s", ""),
    ):
        if len(w) > len(suf) + 2 and w.endswith(suf):
            return w[: -len(suf)] + rep
    return w


def _tokens(text: str) -> List[str]:
    words = re.findall(r"[a-z0-9]+", str(text or "").lower())
    return [_stem(w) for w in words if len(w) > 2 and w not in STOP_WORDS]


def tfidf_cosine_similarity(text_a: str, text_b: str, corpus: List[str] | None = None) -> float:
    """Pure-Python TF-IDF cosine similarity (mirrors scikit-learn TfidfVectorizer + cosine_similarity)."""
    docs = [_tokens(text_a), _tokens(text_b)]
    if corpus:
        docs.extend(_tokens(d) for d in corpus)
    if not docs[0] or not docs[1]:
        return 0.0

    vocab = sorted({t for d in docs for t in d})
    n_docs = len(docs)
    idf: Dict[str, float] = {}
    for term in vocab:
        df = sum(1 for d in docs if term in d)
        idf[term] = math.log((1 + n_docs) / (1 + df)) + 1.0

    def _vec(toks: List[str]) -> Dict[str, float]:
        counts = Counter(toks)
        total = max(1, len(toks))
        return {t: (c / total) * idf.get(t, 1.0) for t, c in counts.items()}

    va, vb = _vec(docs[0]), _vec(docs[1])
    dot = sum(va.get(k, 0.0) * vb.get(k, 0.0) for k in set(va) | set(vb))
    mag_a = math.sqrt(sum(v * v for v in va.values()))
    mag_b = math.sqrt(sum(v * v for v in vb.values()))
    return (dot / (mag_a * mag_b)) if (mag_a and mag_b) else 0.0


def _expand_concepts(keywords: List[str]) -> List[str]:
    out: Set[str] = set()
    for kw in keywords:
        low = kw.lower().strip()
        if not low:
            continue
        out.add(low)
        for cluster in SYNONYM_CLUSTERS:
            if any(term in low or low in term for term in cluster):
                out.update(cluster)
    return sorted(out)


def evaluate_subjective(
    student_text: str,
    rubric_points: List[Dict[str, Any]],
    ocr_summary: Dict[str, Any],
) -> Dict[str, Any]:
    """Compare student answer meaning against teacher-approved rubric key points with partial credit."""
    lower = str(student_text or "").lower()
    stu_stems = set(_tokens(student_text))
    highlights: Set[str] = set()
    corpus = [kp.get("point", "") + " " + " ".join(kp.get("keywords", [])) for kp in rubric_points]

    breakdown: List[Dict[str, Any]] = []
    for kp in rubric_points:
        kws = list(kp.get("keywords", []))
        expanded = _expand_concepts(kws)
        matched: List[str] = []

        for phrase in expanded:
            if len(phrase) >= 3 and phrase in lower and phrase not in matched:
                matched.append(phrase)
                highlights.add(phrase)

        for kw in kws:
            if " " not in kw and _stem(kw) in stu_stems and kw not in matched:
                matched.append(kw)
                highlights.add(kw)

        ref_text = kp.get("point", "") + " " + " ".join(kws)
        tfidf_sim = tfidf_cosine_similarity(student_text, ref_text, corpus)
        concept_ratio = min(1.0, len(matched) / max(1, int(kp.get("min_hits", 2))))
        semantic_ratio = min(1.0, tfidf_sim * 2.1)
        combined = max(concept_ratio, semantic_ratio * 0.85, concept_ratio * 0.72 + semantic_ratio * 0.28)

        if combined >= 0.72:
            award_ratio, status = 1.0, "covered"
        elif combined >= 0.34:
            award_ratio, status = 0.5, "partial"
        else:
            award_ratio, status = 0.0, "missing"

        max_m = float(kp["max_marks"])
        awarded = round(max_m * award_ratio, 2)
        breakdown.append({
            "id": kp["id"],
            "point": kp["point"],
            "max_marks": max_m,
            "awarded": awarded,
            "award_ratio": award_ratio,
            "status": status,
            "similarity_pct": round(combined * 100),
            "tfidf_pct": round(tfidf_sim * 100),
            "matched_terms": matched[:4],
        })

    total_score = round(sum(b["awarded"] for b in breakdown), 2)
    max_total = round(sum(b["max_marks"] for b in breakdown), 2)

    borderline = sum(1 for b in breakdown if 28 <= b["similarity_pct"] <= 60)
    avg_ocr = float(ocr_summary.get("avg_confidence", 0.94))
    pending_ocr = int(ocr_summary.get("pending_count", 0))
    confidence = min(0.97, avg_ocr * 0.96 - borderline * 0.09 - pending_ocr * 0.14)
    if len(str(student_text or "").strip()) < 25:
        confidence = min(confidence, 0.35)
    confidence = round(max(0.18, confidence), 2)

    covered = [b["point"] for b in breakdown if b["status"] == "covered"]
    partial = [b["point"] for b in breakdown if b["status"] == "partial"]
    missing = [b["point"] for b in breakdown if b["status"] == "missing"]

    fb_parts: List[str] = []
    if covered:
        fb_parts.append("Strong coverage of: " + "; ".join(covered) + ".")
    if partial:
        fb_parts.append("Partial credit for: " + "; ".join(partial) + " — add key terminology/examples for full marks.")
    if missing:
        fb_parts.append("Missing key point(s): " + "; ".join(missing) + ".")
    feedback = " ".join(fb_parts) or "Answer lacks expected rubric concepts. Please rewrite clearly."

    return {
        "mode": "subjective",
        "breakdown": breakdown,
        "score": total_score,
        "max_marks": max_total,
        "confidence": confidence,
        "highlights": sorted(highlights),
        "feedback": feedback,
    }


def route_decision(eval_result: Dict[str, Any], ocr_summary: Dict[str, Any], gate_threshold: float) -> Dict[str, Any]:
    """Confidence Gate: auto-grades ONLY when confident and zero unclear OCR words remain."""
    reasons: List[str] = []
    pending = int(ocr_summary.get("pending_count", 0))
    if pending > 0:
        reasons.append(f"{pending} unclear OCR word(s) marked for teacher approval")
    if float(eval_result.get("confidence", 0)) < float(gate_threshold):
        reasons.append(f"Confidence {round(eval_result['confidence'] * 100)}% below {round(gate_threshold * 100)}% threshold")
    if eval_result.get("mode") == "numerical" and eval_result.get("extracted_value") is None:
        reasons.append("No final numeric answer extracted")
    auto_graded = len(reasons) == 0
    return {
        "auto_graded": auto_graded,
        "route": "auto" if auto_graded else "review",
        "reasons": reasons,
    }


def evaluate_script(question: Dict[str, Any], tokens: List[Dict[str, Any]], gate_threshold: float, ocr_pipeline) -> Dict[str, Any]:
    """Run full CheckMate pipeline on a single submission."""
    summary = ocr_pipeline.summarize(tokens).to_dict()
    clean_text = ocr_pipeline.tokens_to_text(tokens, exclude_illegible=True)
    if question["q_type"] == "numerical":
        result = evaluate_numerical(clean_text, question, ocr_pending_count=summary["pending_count"])
    else:
        result = evaluate_subjective(clean_text, question.get("rubric", []), summary)
    routing = route_decision(result, summary, gate_threshold)
    # Compute explicit AI Question-to-Answer Match % for display widgets
    ref_q = question.get("prompt", "") + " " + " ".join(
        k for kp in question.get("rubric", []) for k in kp.get("keywords", [])
    )
    raw_rel = tfidf_cosine_similarity(ref_q, clean_text)
    if question["q_type"] == "numerical":
        score_ratio = (float(result["score"]) / float(question["max_marks"])) if float(question["max_marks"]) else 0.0
        q_match_pct = round(min(99.0, max(raw_rel * 140.0, score_ratio * 85.0 + (12.0 if result.get("formula_shown") else 0.0))), 1)
    else:
        avg_kp = (sum(b["similarity_pct"] for b in result.get("breakdown", [])) / max(1, len(result.get("breakdown", []))))
        q_match_pct = round(min(99.0, max(raw_rel * 160.0, avg_kp)), 1)
    result["qa_match_pct"] = q_match_pct
    result["score_pct"] = round((float(result["score"]) / float(question["max_marks"])) * 100.0, 1) if float(question["max_marks"]) else 0.0
    return {"ocr_summary": summary, "result": result, "routing": routing}
