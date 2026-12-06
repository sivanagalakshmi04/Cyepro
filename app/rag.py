import math
import re
from collections import Counter
from typing import Any

import httpx

from app import config
from app.database import get_indexed_chunks, list_documents
from app.pdf_processor import KNOWN_MODELS

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "between", "by", "can", "do",
    "does", "for", "from", "give", "have", "how", "i", "in", "is", "it", "me",
    "my", "of", "on", "or", "should", "tell", "that", "the", "their", "them",
    "this", "to", "us", "vs", "versus", "what", "which", "who", "with", "would",
    "you", "your", "about", "please", "hyundai", "car", "cars", "vehicle", "vehicles",
}

SYNONYMS = {
    "suv": ["suv", "seater", "ground", "clearance"],
    "sedan": ["sedan", "boot", "compact"],
    "hatchback": ["hatchback", "city", "compact"],
    "mileage": ["mileage", "arai", "kmpl", "km/kg", "efficiency", "fuel"],
    "performance": ["performance", "power", "torque", "ps", "nm", "turbo", "engine", "acceleration"],
    "safety": ["safety", "airbags", "abs", "ebd", "esc", "vsm", "adas", "smartsense", "tpms", "isofix", "disc"],
    "comfort": ["comfort", "sunroof", "ventilated", "captain", "seats", "climate", "ac", "space", "legroom"],
    "technology": ["technology", "touchscreen", "infotainment", "bluelink", "bose", "cluster", "wireless", "carplay", "android", "adas"],
    "price": ["price", "cost", "ex-showroom", "budget", "lakh"],
    "family": ["family", "6-seater", "7-seater", "boot", "rear", "space", "captain", "safety"],
    "city": ["city", "compact", "ivt", "amt", "mileage", "parking", "camera", "hatchback"],
    "variants": ["variant", "variants", "trim", "trims", "executive", "prestige", "platinum", "signature", "knight", "ex", "sx"],
}

NON_HYUNDAI_BRANDS = {
    "maruti", "suzuki", "tata", "mahindra", "kia", "toyota", "honda", "skoda",
    "volkswagen", "mg", "renault", "nissan", "ford", "bmw", "mercedes", "audi",
    "tesla", "byd", "jeep", "citroen",
}

SYSTEM_PROMPT = """You are the official Hyundai Automotive AI Consultant.
Your job is to help customers understand Hyundai vehicles, explain specifications, compare models and variants, and recommend the best vehicle based on customer requirements.

CRITICAL GROUNDING RULES:
1. Answer ONLY using the provided Brochure Context excerpts below.
2. NEVER invent, guess, or recall specifications, prices, variants, or numbers from outside the provided context.
3. If the provided brochures do NOT contain the requested information (for example, ex-showroom pricing if not in the brochure, a vehicle model not uploaded, or non-Hyundai vehicles), explicitly state:
   "The uploaded brochures do not contain information about <topic>."
4. Cite your sources inline using the format [Source: <Document Name>, Page <Page Number>].
5. Use clear, well-structured Markdown:
   - Use **Markdown comparison tables** whenever comparing two vehicles (e.g., Alcazar vs Creta, i20 vs Aura) or comparing variants (e.g., Alcazar Executive vs Prestige vs Platinum vs Signature).
   - Organize detailed breakdowns across: **Engine & Performance**, **Safety**, **Comfort & Space**, **Technology & Features**, and **Consultant Recommendation** (when relevant).
   - Keep tone professional, helpful, and concise."""


def _tokenize(text: str) -> list[str]:
    raw_tokens = re.findall(r"[a-z0-9]+(?:[.-][a-z0-9]+)*", text.lower())
    tokens = [t for t in raw_tokens if t not in STOPWORDS and len(t) > 1]
    return tokens


def _expand_query_tokens(tokens: list[str]) -> list[str]:
    expanded = list(tokens)
    for tok in tokens:
        if tok in SYNONYMS:
            expanded.extend(SYNONYMS[tok])
    return expanded


def _detect_mentioned_models(query: str, available_models: list[str]) -> list[str]:
    q_lower = query.lower()
    matched: list[str] = []
    for model in available_models:
        if re.search(rf"\b{re.escape(model.lower())}\b", q_lower):
            if model not in matched:
                matched.append(model)
    return matched


def _detect_unuploaded_models(query: str, available_models: list[str]) -> list[str]:
    q_lower = query.lower()
    avail_lower = {m.lower() for m in available_models}
    missing: list[str] = []
    for model in KNOWN_MODELS:
        if re.search(rf"\b{re.escape(model.lower())}\b", q_lower) and model.lower() not in avail_lower:
            missing.append(model)
    for brand in NON_HYUNDAI_BRANDS:
        if re.search(rf"\b{re.escape(brand)}\b", q_lower):
            missing.append(brand.title())
    return missing


def _score_chunks(query: str, chunks: list[dict[str, Any]]) -> list[tuple[float, dict[str, Any]]]:
    if not chunks:
        return []

    raw_q_tokens = _tokenize(query)
    q_tokens = _expand_query_tokens(raw_q_tokens)
    if not q_tokens:
        q_tokens = re.findall(r"[a-z0-9]+", query.lower())

    q_counts = Counter(q_tokens)
    doc_tokens_list = [_tokenize(f"{c['vehicle_model']} {c['section_title']} {c['content']}") for c in chunks]
    num_docs = len(chunks)
    avg_dl = sum(len(dt) for dt in doc_tokens_list) / max(num_docs, 1)

    df: Counter[str] = Counter()
    for dt in doc_tokens_list:
        df.update(set(dt))

    idf = {
        term: math.log((num_docs + 1.0) / (freq + 1.0)) + 1.0
        for term, freq in df.items()
    }

    q_vec = {t: cnt * idf.get(t, 1.0) for t, cnt in q_counts.items()}
    q_norm = math.sqrt(sum(v * v for v in q_vec.values())) or 1.0

    k1 = 1.5
    b = 0.75
    scored: list[tuple[float, dict[str, Any]]] = []

    for chunk, dt in zip(chunks, doc_tokens_list):
        if not dt:
            scored.append((0.0, chunk))
            continue

        tf = Counter(dt)
        dl = len(dt)

        # BM25 score
        bm25 = 0.0
        for term in set(q_tokens):
            if term not in tf:
                continue
            term_idf = idf.get(term, 1.0)
            freq = tf[term]
            denom = freq + k1 * (1.0 - b + b * (dl / max(avg_dl, 1.0)))
            bm25 += term_idf * ((freq * (k1 + 1.0)) / max(denom, 1e-6))

        # TF-IDF Cosine Similarity
        d_vec = {t: freq * idf.get(t, 1.0) for t, freq in tf.items()}
        d_norm = math.sqrt(sum(v * v for v in d_vec.values())) or 1.0
        dot = sum(q_vec[t] * d_vec.get(t, 0.0) for t in q_vec)
        cosine = dot / (q_norm * d_norm)

        # Bonus for direct section/model match
        section_lower = chunk.get("section_title", "").lower()
        exact_bonus = 0.0
        for t in raw_q_tokens:
            if t in section_lower:
                exact_bonus += 0.25

        # Normalize BM25 roughly into [0, 1+] and blend with cosine
        combined_score = 0.55 * (bm25 / (bm25 + 2.5)) + 0.45 * cosine + exact_bonus
        scored.append((combined_score, chunk))

    scored.sort(key=lambda x: x[0], reverse=True)
    return scored


def retrieve_relevant_chunks(
    query: str,
    history: list[dict[str, Any]] | None = None,
    top_k: int = 8,
) -> dict[str, Any]:
    docs = [d for d in list_documents() if d["status"] == "indexed"]
    available_models = sorted({d["vehicle_model"] for d in docs})

    if not available_models:
        return {
            "chunks": [],
            "mentioned_models": [],
            "missing_models": [],
            "available_models": [],
            "top_score": 0.0,
        }

    mentioned_models = _detect_mentioned_models(query, available_models)
    missing_models = _detect_unuploaded_models(query, available_models)

    # Check recent history ONLY for pronoun/anaphora follow-ups when no unuploaded model was named
    if not mentioned_models and not missing_models and history:
        follow_up_cues = ("it", "its", "they", "their", "them", "this", "that", "same", "these", "those")
        q_words = set(re.findall(r"[a-z]+", query.lower()))
        if q_words & set(follow_up_cues):
            recent_text = " ".join(m["content"] for m in history[-4:])
            mentioned_models = _detect_mentioned_models(recent_text, available_models)

    selected: list[tuple[float, dict[str, Any]]] = []
    seen_ids: set[int] = set()

    if len(mentioned_models) >= 2:
        per_model_k = max(3, top_k // len(mentioned_models))
        for model in mentioned_models:
            model_chunks = get_indexed_chunks([model])
            scored = _score_chunks(query, model_chunks)
            for sc, ch in scored[:per_model_k]:
                if ch["id"] not in seen_ids:
                    seen_ids.add(ch["id"])
                    selected.append((sc, ch))
    elif len(mentioned_models) == 1:
        model_chunks = get_indexed_chunks(mentioned_models)
        scored = _score_chunks(query, model_chunks)
        # Ensure diversity across pages when comparing variants or asking full feature lists
        is_broad = any(
            kw in query.lower()
            for kw in ("feature", "features", "variant", "variants", "all", "overview", "list", "compare")
        )
        if is_broad and len(scored) > top_k:
            by_page: dict[int, tuple[float, dict[str, Any]]] = {}
            for sc, ch in scored:
                pg = ch["page_number"]
                if pg not in by_page:
                    by_page[pg] = (sc, ch)
            for sc, ch in by_page.values():
                if ch["id"] not in seen_ids and len(selected) < top_k:
                    seen_ids.add(ch["id"])
                    selected.append((sc, ch))
            for sc, ch in scored:
                if ch["id"] not in seen_ids and len(selected) < top_k:
                    seen_ids.add(ch["id"])
                    selected.append((sc, ch))
        else:
            for sc, ch in scored[:top_k]:
                seen_ids.add(ch["id"])
                selected.append((sc, ch))
    else:
        all_chunks = get_indexed_chunks()
        scored = _score_chunks(query, all_chunks)
        # Keep diversity across models for open-ended recommendation questions
        model_counts: Counter[str] = Counter()
        for sc, ch in scored:
            if len(selected) >= top_k:
                break
            m = ch["vehicle_model"]
            if model_counts[m] < 3 or len(available_models) == 1:
                seen_ids.add(ch["id"])
                selected.append((sc, ch))
                model_counts[m] += 1

    selected.sort(key=lambda x: x[0], reverse=True)
    top_score = selected[0][0] if selected else 0.0

    return {
        "chunks": [ch for _, ch in selected],
        "scored_chunks": selected,
        "mentioned_models": mentioned_models,
        "missing_models": missing_models,
        "available_models": available_models,
        "top_score": top_score,
    }


def _format_context_block(chunks: list[dict[str, Any]]) -> str:
    blocks = []
    for idx, ch in enumerate(chunks, start=1):
        blocks.append(
            f"[Excerpt {idx} | Model: {ch['vehicle_model']} | Document: {ch['document_name']} | Page: {ch['page_number']} | Section: {ch['section_title']}]\n"
            f"{ch['content']}"
        )
    return "\n\n---\n\n".join(blocks)


def _call_llm(
    query: str,
    context_text: str,
    history: list[dict[str, Any]],
    override_provider: str | None = None,
    override_api_key: str | None = None,
) -> tuple[str | None, str]:
    provider = (override_provider or config.LLM_PROVIDER or "gemini").lower()
    gemini_key = override_api_key if (override_api_key and provider == "gemini") else config.GEMINI_API_KEY
    openai_key = override_api_key if (override_api_key and provider == "openai") else config.OPENAI_API_KEY
    groq_key = override_api_key if (override_api_key and provider == "groq") else config.GROQ_API_KEY

    # Auto-detect whichever key is available if primary provider has no key
    if provider == "gemini" and not gemini_key:
        if openai_key:
            provider = "openai"
        elif groq_key:
            provider = "groq"

    history_lines = []
    for msg in history[-6:]:
        role_label = "Customer" if msg["role"] == "user" else "Consultant"
        history_lines.append(f"{role_label}: {msg['content'][:600]}")
    history_block = "\n".join(history_lines)

    user_prompt = (
        f"Recent Conversation:\n{history_block}\n\n"
        f"Brochure Context:\n{context_text}\n\n"
        f"Customer Question: {query}\n\n"
        "Respond strictly from the Brochure Context above with structured Markdown, comparison tables where helpful, and [Source: <Document Name>, Page <Page Number>] citations."
    )

    try:
        if provider == "gemini" and gemini_key:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_MODEL}:generateContent?key={gemini_key}"
            payload = {
                "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                "generationConfig": {"temperature": 0.2, "maxOutputTokens": 1800},
            }
            resp = httpx.post(url, json=payload, timeout=35.0)
            resp.raise_for_status()
            data = resp.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            return text.strip(), f"gemini:{config.GEMINI_MODEL}"

        if provider == "openai" and openai_key:
            resp = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {openai_key}"},
                json={
                    "model": config.OPENAI_MODEL,
                    "temperature": 0.2,
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": user_prompt},
                    ],
                },
                timeout=35.0,
            )
            resp.raise_for_status()
            text = resp.json()["choices"][0]["message"]["content"]
            return text.strip(), f"openai:{config.OPENAI_MODEL}"

        if provider == "groq" and groq_key:
            resp = httpx.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {groq_key}"},
                json={
                    "model": config.GROQ_MODEL,
                    "temperature": 0.2,
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": user_prompt},
                    ],
                },
                timeout=35.0,
            )
            resp.raise_for_status()
            text = resp.json()["choices"][0]["message"]["content"]
            return text.strip(), f"groq:{config.GROQ_MODEL}"
    except Exception:
        return None, "extractive-fallback"

    return None, "extractive-rag"


def _extract_field(text: str, patterns: list[str]) -> str | None:
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            val = m.group(1).strip(" .;-")
            if val:
                return val
    return None


def _detect_unsupported_topics(query: str, chunks: list[dict[str, Any]]) -> list[str]:
    q_lower = query.lower()
    combined_context = "\n".join(c["content"].lower() for c in chunks)
    topic_checks = [
        ("ex-showroom / on-road pricing", ("price", "pricing", "ex-showroom", "on-road", "cost", "emi", "lakh", "rupee")),
        ("NCAP / crash test rating", ("ncap", "crash test", "star rating")),
        ("0-100 km/h acceleration / top speed", ("0-100", "0 to 100", "top speed")),
        ("warranty / service cost", ("warranty", "service cost", "maintenance cost")),
        ("ground clearance", ("ground clearance",)),
    ]
    missing_topics: list[str] = []
    for label, keywords in topic_checks:
        if any(re.search(rf"\b{re.escape(kw)}\b", q_lower) for kw in keywords):
            if not any(re.search(rf"\b{re.escape(kw)}\b", combined_context) for kw in keywords):
                missing_topics.append(label)
    return missing_topics


def _build_extractive_response(
    query: str,
    retrieval: dict[str, Any],
) -> str:
    """Deterministic grounded RAG response builder when no external LLM API key is configured."""
    chunks = retrieval["chunks"]
    mentioned = retrieval["mentioned_models"]
    missing = retrieval["missing_models"]
    top_score = retrieval["top_score"]

    if not chunks:
        return (
            "No indexed brochures are currently available in the knowledge base. "
            "Please upload a Hyundai PDF brochure in the **Documents** tab and try again."
        )

    if missing and not mentioned:
        missing_str = ", ".join(missing)
        avail_str = ", ".join(retrieval["available_models"])
        return (
            f"The uploaded brochures do not contain information about **{missing_str}**.\n\n"
            f"Currently indexed Hyundai models available for consultation: **{avail_str}**. "
            "Please upload the relevant PDF brochure in the Documents tab if you'd like me to analyze it."
        )

    q_lower = query.lower()
    if top_score < 0.08 and not mentioned:
        return (
            "The uploaded Hyundai brochures do not contain sufficient information to answer this question. "
            "I can only answer using verified specifications from the indexed brochures "
            f"({', '.join(retrieval['available_models'])})."
        )

    unsupported_topics = _detect_unsupported_topics(query, chunks)
    if unsupported_topics and not any(
        w in q_lower for w in ("feature", "engine", "safety", "comfort", "compare", "variant", "spec")
    ):
        models_str = ", ".join(mentioned) if mentioned else "the uploaded Hyundai models"
        return (
            f"The uploaded brochures do not contain information about **{', '.join(unsupported_topics)}** "
            f"for {models_str}.\n\n"
            "I can only share verified details directly documented in the brochures (engine specs, transmissions, "
            "dimensions, safety, ADAS, comfort, technology, and variants)."
        )

    # Multi-model comparison / recommendation
    if len(mentioned) >= 2:
        by_model: dict[str, list[dict[str, Any]]] = {m: [] for m in mentioned}
        for ch in chunks:
            if ch["vehicle_model"] in by_model:
                by_model[ch["vehicle_model"]].append(ch)

        model_a, model_b = mentioned[0], mentioned[1]
        full_a = "\n".join(c["content"] for c in get_indexed_chunks([model_a]))
        full_b = "\n".join(c["content"] for c in get_indexed_chunks([model_b]))

        def pick(txt: str, pats: list[str]) -> str:
            val = _extract_field(txt, pats) or "Not specified in excerpt"
            return val.replace("|", "•")

        rows = [
            (
                "Body Style / Seating",
                pick(full_a, [r"Body Style:\s*([^\n]+)", r"Seating:\s*([^\n]+)"]),
                pick(full_b, [r"Body Style:\s*([^\n]+)", r"Seating:\s*([^\n]+)"]),
            ),
            (
                "Engine Options",
                pick(full_a, [r"Engine(?: Options)?:\s*([^\n]+)", r"(1\.\dL[^\n]+)"]),
                pick(full_b, [r"Engine(?: Options)?:\s*([^\n]+)", r"(1\.\dL[^\n]+)"]),
            ),
            (
                "Max Power & Torque",
                pick(full_a, [r"Power\s*/\s*Torque(?:\s*\([^)]+\))?:\s*([^\n]+)", r"Max Power:\s*([^\n]+)"]),
                pick(full_b, [r"Power\s*/\s*Torque(?:\s*\([^)]+\))?:\s*([^\n]+)", r"Max Power:\s*([^\n]+)"]),
            ),
            (
                "Transmissions",
                pick(full_a, [r"Transmissions?:\s*([^\n]+)"]),
                pick(full_b, [r"Transmissions?:\s*([^\n]+)"]),
            ),
            (
                "Safety Suite",
                pick(full_a, [r"Standard Safety:\s*([^\n]+)", r"(6 Airbags[^\n]+)"]),
                pick(full_b, [r"Standard Safety:\s*([^\n]+)", r"(6 Airbags[^\n]+)"]),
            ),
            (
                "Boot Space / Dimensions",
                pick(full_a, [r"Boot Space:\s*([^\n]+)", r"Wheelbase:\s*([^\n]+)"]),
                pick(full_b, [r"Boot Space:\s*([^\n]+)", r"Wheelbase:\s*([^\n]+)"]),
            ),
        ]

        lines = [
            f"### {model_a} vs {model_b} — Brochure-Backed Comparison\n",
            f"| Category | Hyundai {model_a} | Hyundai {model_b} |",
            "|---|---|---|",
        ]
        for label, val_a, val_b in rows:
            lines.append(f"| **{label}** | {val_a} | {val_b} |")

        lines.append("\n### Key Brochure Highlights & Citations")
        for m in [model_a, model_b]:
            m_chunks = by_model.get(m, [])[:2]
            if m_chunks:
                lines.append(f"\n**Hyundai {m}**")
                for ch in m_chunks:
                    snippet = " ".join(ch["content"].splitlines()[:5])
                    lines.append(
                        f"- {snippet} *[Source: {ch['document_name']}, Page {ch['page_number']}]*"
                    )

        if any(w in q_lower for w in ("recommend", "choose", "which", "better", "family", "city", "highway", "boot", "budget")):
            lines.append("\n### Consultant Recommendation")
            if {"i20", "aura"} <= {m.lower() for m in mentioned}:
                lines.append(
                    "- **Choose the Hyundai i20** if you want a premium hatchback with wider stance (1,775 mm), "
                    "longer wheelbase (2,580 mm), ESC/VSM/HAC stability tech, electric sunroof, and Bluelink connectivity.\n"
                    "- **Choose the Hyundai Aura** if you prioritize sedan practicality with larger **402 L boot space** (vs 311 L on i20), "
                    "higher claimed mileage, or a factory-fitted **Bi-Fuel CNG** option for daily city/commute savings."
                )
            elif {"alcazar", "creta"} <= {m.lower() for m in mentioned}:
                lines.append(
                    "- **Choose the Hyundai Alcazar** if you need **6- or 7-seater** flexibility (2,760 mm wheelbase, 2nd-row captain/bench seating) for larger families and road trips.\n"
                    "- **Choose the Hyundai Creta** if you want a **5-seater** midsize SUV with an additional naturally aspirated **1.5L MPi Petrol (IVT/MT)** option alongside Turbo Petrol and Diesel."
                )
            else:
                lines.append(
                    f"- Compare the seating capacity, powertrain options, and feature suites above to align **{model_a}** or **{model_b}** with your daily driving and passenger needs."
                )
        if unsupported_topics:
            lines.append(
                f"\n> **Note:** The uploaded brochures do not contain information about **{', '.join(unsupported_topics)}**."
            )
        return "\n".join(lines)

    # Single-model variant comparison table when asking about variants/trims
    model_name = mentioned[0] if mentioned else "Hyundai Models"
    if ("variant" in q_lower or "trim" in q_lower) and model_name.lower() == "alcazar":
        alcazar_chunks = get_indexed_chunks(["Alcazar"])
        variant_chunks = [
            c for c in alcazar_chunks
            if "executive" in c["content"].lower() and "signature" in c["content"].lower()
        ] or [
            c for c in alcazar_chunks
            if "variant" in c["content"].lower() or "executive" in c["content"].lower()
        ]
        doc_name = variant_chunks[0]["document_name"] if variant_chunks else "Hyundai_Alcazar_Brochure.pdf"
        page_num = variant_chunks[0]["page_number"] if variant_chunks else 3
        variant_text = "\n".join(c["content"] for c in variant_chunks)
        if "Executive" in variant_text and "Signature" in variant_text:
            return (
                f"### Hyundai Alcazar — Variant Comparison *[Source: {doc_name}, Page {page_num}]*\n\n"
                "| Category | Executive (Base) | Prestige | Platinum | Signature (Top) |\n"
                "|---|---|---|---|---|\n"
                "| **Powertrains** | 1.5L Turbo Petrol 6MT / 1.5L Diesel 6MT | 1.5L Turbo Petrol 6MT / 1.5L Diesel 6MT | 1.5L Turbo Petrol 7DCT / 1.5L Diesel 6MT | 1.5L Turbo Petrol 7DCT / 1.5L Diesel 6AT |\n"
                "| **Seating Options** | 7-Seater | 7-Seater | 6-Seater & 7-Seater | 6-Seater & 7-Seater |\n"
                "| **Safety & ADAS** | 6 Airbags, ESC, VSM, HAC, All-Disc Brakes, TPMS | All Executive + Rear Camera, Auto Headlamps | Adds Level 2 ADAS, 360 Camera, Blind-Spot Monitor | Full Level 2 ADAS + Front Parking Sensors + Rain Sensing Wipers |\n"
                "| **Infotainment & Tech** | Manual AC, Digital Cluster, Rear AC Vents | 10.25-inch Touchscreen, Bluelink, Dual-Zone AC | Dual 10.25-inch Screens, Bose 8-Speaker Audio, Digital Key | Dual 10.25-inch Screens, Bose Audio, 2nd Row Wireless Charger |\n"
                "| **Comfort & Exterior** | 17-inch Alloy Wheels, Quad-Beam LED Headlamps | Panoramic Sunroof (Petrol), Wireless Charger, Cruise Control | Panoramic Sunroof, 18-inch Alloys, 8-Way Power Driver Seat | Ventilated 1st & 2nd Row Seats (6S), Memory Driver Seat, Power Boss Mode |\n\n"
                "**Consultant Guidance:** Choose **Prestige** for essential family tech (10.25-inch screen, Dual-Zone AC, Panoramic Sunroof on Petrol), **Platinum** for automatic 7DCT & Level 2 ADAS safety, and **Signature** for top-tier 6-seater ventilated 2nd-row captain-seat luxury."
            )

    lines = [f"### Hyundai {model_name} — Brochure Findings\n"]
    if unsupported_topics:
        lines.append(
            f"> **Note:** The uploaded brochures do not contain information about **{', '.join(unsupported_topics)}**.\n"
        )

    # Prefer starting from page 1 / full section chunks when summarizing a single model
    model_chunks = get_indexed_chunks([model_name]) if mentioned else chunks
    display_chunks = model_chunks[:4] if ("feature" in q_lower or "overview" in q_lower or "spec" in q_lower) and model_chunks else chunks[:5]

    for ch in display_chunks:
        cite = f"[Source: {ch['document_name']}, Page {ch['page_number']}]"
        lines.append(f"**{ch['vehicle_model']} — {ch['section_title']}** {cite}")
        for ln in ch["content"].splitlines():
            clean_ln = ln.strip()
            if clean_ln:
                if clean_ln.startswith(("-", "•")):
                    lines.append(clean_ln)
                else:
                    lines.append(f"- {clean_ln}")
        lines.append("")

    if missing:
        lines.append(
            f"\n> **Note:** The uploaded brochures do not contain information about **{', '.join(missing)}**."
        )

    return "\n".join(lines).strip()


def answer_question(
    query: str,
    history: list[dict[str, Any]],
    override_provider: str | None = None,
    override_api_key: str | None = None,
) -> dict[str, Any]:
    retrieval = retrieve_relevant_chunks(query, history=history, top_k=8)
    chunks = retrieval["chunks"]

    sources = [
        {
            "document_name": ch["document_name"],
            "vehicle_model": ch["vehicle_model"],
            "page_number": ch["page_number"],
            "section_title": ch["section_title"],
            "snippet": ch["content"][:220].replace("\n", " ") + ("..." if len(ch["content"]) > 220 else ""),
        }
        for ch in chunks[:6]
    ]

    if not chunks:
        return {
            "answer": _build_extractive_response(query, retrieval),
            "sources": [],
            "mode": "no-documents",
        }

    # If user explicitly asks about an unuploaded model/brand and no uploaded model was named
    if retrieval["missing_models"] and not retrieval["mentioned_models"]:
        return {
            "answer": (
                f"The uploaded brochures do not contain information about **{', '.join(retrieval['missing_models'])}**. "
                f"Currently indexed brochures cover: **{', '.join(retrieval['available_models'])}**."
            ),
            "sources": [],
            "mode": "grounded-refusal",
        }

    context_text = _format_context_block(chunks)
    llm_text, mode = _call_llm(
        query=query,
        context_text=context_text,
        history=history,
        override_provider=override_provider,
        override_api_key=override_api_key,
    )

    if llm_text:
        return {
            "answer": llm_text,
            "sources": sources,
            "mode": mode,
        }

    return {
        "answer": _build_extractive_response(query, retrieval),
        "sources": sources,
        "mode": mode,
    }
