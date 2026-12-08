"""A deck grade from S to F: how well a Commander deck covers the basics, from the checks the deck page shows.

It scores structure, not power or synergy: land count and colors, each job against its usual range,
answers, curve and tapped lands. A deck that breaks the rules gets F whatever its score.
"""

WEIGHTS = {
    "lands": 15, "colors": 15, "ramp": 10, "draw": 10, "removal": 10, "wipes": 5,
    "protection": 5, "answers": 10, "curve": 10, "tapped": 5, "bracket": 5,
}
LETTERS = [(93, "S"), (85, "A"), (75, "B"), (65, "C"), (50, "D"), (0, "F")]


def _range_score(n, low, high):
    if low is None:
        return 1.0
    if n < low:
        return max(0.0, n / low) ** 1.5
    if high and n > high + 3:
        return 0.8
    return 1.0


def grade(deck, check, jobs, answers, mana):
    if not (deck.format.has_commander and deck.format.deck_size >= 100):
        return None
    parts = []

    def add(key, label, fraction, note):
        points = round(WEIGHTS[key] * max(0.0, min(1.0, fraction)), 1)
        parts.append({"key": key, "label": label, "points": points, "max": WEIGHTS[key], "note": note,
                      "status": "ok" if fraction >= 0.95 else "low" if fraction < 0.6 else "close"})

    off = abs(mana["lands"] - mana["target"])
    add("lands", "Land count", 1.0 if off <= 1 else 1 - (off - 1) * 0.12, f"{mana['lands']} of about {mana['target']}")
    if mana["colors"]:
        fractions = [min(1.0, (r["lands"] + r["others"] * 0.5) / r["need"]) if r["need"] else 1.0 for r in mana["colors"]]
        worst = min(mana["colors"], key=lambda r: (r["lands"] / r["need"]) if r["need"] else 9)
        add("colors", "Colored sources", sum(fractions) / len(fractions),
            f"weakest: {worst['color']} with {worst['lands']} land sources of {worst['need']}" if worst["need"] else "fine")
    else:
        add("colors", "Colored sources", 1.0, "colorless")
    by_key = {j["key"]: j for j in jobs}
    for key in ("ramp", "draw", "removal", "wipes", "protection"):
        j = by_key[key]
        add(key, j["label"], _range_score(j["count"], j["low"], j["high"]), f"{j['count']}, usual {j['low']}–{j['high']}")
    answer_scores = [_range_score(a["count"], a["low"], None) for a in answers]
    add("answers", "Answers to permanents", sum(answer_scores) / len(answer_scores) if answer_scores else 1.0,
        ", ".join(f"{a['label'].lower()}s {a['count']}" for a in answers))
    avg = mana["avg"]
    add("curve", "Curve", 1.0 if avg <= 3.2 else 1 - (avg - 3.2) * 0.5, f"average mana value {avg}")
    tapped = len(mana["tapped"])
    add("tapped", "Tapped lands", 1.0 if tapped <= 5 else 1 - (tapped - 5) * 0.12, f"{tapped} enter tapped")
    target = deck.target_bracket
    fits = not any(p.key in ("bracket",) for p in check.problems)
    add("bracket", "Bracket fit", 1.0 if (target and fits) else 0.5 if not target else 0.0,
        "fits its bracket" if target and fits else "no target bracket set" if not target else "over its bracket")

    score = round(sum(p["points"] for p in parts))
    letter = next(letter for floor, letter in LETTERS if score >= floor)
    if not check.legal:
        letter = "F"
    weakest = sorted((p for p in parts if p["points"] < p["max"]), key=lambda p: p["points"] - p["max"])[:3]
    return {"score": score, "letter": letter, "legal": check.legal, "parts": parts, "weakest": weakest}
