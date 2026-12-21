#!/usr/bin/env python3
"""Generate the README SVG mockups locally (stdlib only, no design tools).

assets/dashboard.svg    — product mockup using the real synthetic demo numbers
assets/architecture.svg — component diagram matching docs/ARCHITECTURE.md
"""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"

BG, PANEL, INK, MUTED = "#0b1220", "#131c2e", "#e8eef7", "#93a4bd"
ACCENT, GOOD, BAD, WARN = "#38bdf8", "#34d399", "#f87171", "#fbbf24"
FONT = "font-family='Segoe UI, Helvetica, Arial, sans-serif'"


def _text(x, y, s, size=14, fill=INK, weight="normal", anchor="start"):
    return (f"<text x='{x}' y='{y}' font-size='{size}' fill='{fill}' "
            f"font-weight='{weight}' text-anchor='{anchor}' {FONT}>{s}</text>")


def _panel(x, y, w, h):
    return (f"<rect x='{x}' y='{y}' width='{w}' height='{h}' rx='12' "
            f"fill='{PANEL}' stroke='#22314d'/>")


def dashboard() -> str:
    parts = [f"<svg xmlns='http://www.w3.org/2000/svg' width='960' height='540' "
             f"viewBox='0 0 960 540'><rect width='960' height='540' fill='{BG}'/>"]
    parts.append(_text(36, 48, "Agent Eval Observatory", 26, INK, "bold"))
    parts.append(_text(36, 74, "support-qa@v1 · synthetic demo data · offline", 14, MUTED))
    # KPI cards (numbers from the seeded demo: baseline vs regressed candidate)
    cards = [("Baseline pass rate", "100%", GOOD), ("Candidate pass rate", "0%", BAD),
             ("Mean score delta", "-0.786", BAD), ("Gate verdict", "FAIL", BAD)]
    for i, (label, value, color) in enumerate(cards):
        x = 36 + i * 228
        parts.append(_panel(x, 96, 212, 92))
        parts.append(_text(x + 18, 128, label, 13, MUTED))
        parts.append(_text(x + 18, 168, value, 34, color, "bold"))
    # Scorer bars: candidate scorer means from the demo run
    parts.append(_panel(36, 212, 560, 292))
    parts.append(_text(58, 246, "Candidate scorer means", 16, INK, "bold"))
    scorers = [("exact", 0.0), ("contains", 0.0), ("similarity", 0.45),
               ("hallucination", 0.40), ("latency", 0.86), ("cost", 1.0)]
    for i, (name, value) in enumerate(scorers):
        y = 276 + i * 36
        color = GOOD if value >= 0.8 else WARN if value >= 0.4 else BAD
        parts.append(_text(58, y + 14, name, 13, MUTED))
        parts.append(f"<rect x='190' y='{y}' width='330' height='16' rx='8' fill='#1e2a42'/>")
        parts.append(f"<rect x='190' y='{y}' width='{max(6, int(330 * value))}' "
                     f"height='16' rx='8' fill='{color}'/>")
        parts.append(_text(532, y + 14, f"{value:.2f}", 13, INK))
    # Gate checks panel
    parts.append(_panel(620, 212, 304, 292))
    parts.append(_text(642, 246, "Regression gate", 16, INK, "bold"))
    checks = ["min_pass_rate", "max_mean_drop", "max_pass_rate_drop",
              "max_mean_latency_ms", "max_total_cost_usd", "hallucination ≥ 0.6"]
    for i, name in enumerate(checks):
        y = 282 + i * 36
        parts.append(f"<circle cx='654' cy='{y - 4}' r='7' fill='{BAD}'/>")
        parts.append(_text(654, y, "×", 12, BG, "bold", "middle"))
        parts.append(_text(672, y, name, 13, INK))
    parts.append("</svg>")
    return "".join(parts)


def architecture() -> str:
    parts = [f"<svg xmlns='http://www.w3.org/2000/svg' width='960' height='420' "
             f"viewBox='0 0 960 420'><rect width='960' height='420' fill='{BG}'/>"]
    parts.append(_text(36, 48, "Architecture", 26, INK, "bold"))
    boxes = [
        (36, 96, 180, 84, "Agent apps", "traces + spans"),
        (36, 220, 180, 84, "Golden datasets", "versioned, hashed"),
        (300, 96, 200, 84, "CLI / FastAPI", "thin adapters"),
        (300, 220, 200, 84, "Scorers", "exact · contains · sim"),
        (584, 96, 200, 84, "ObservatoryService", "business rules"),
        (584, 220, 200, 84, "Regression gate", "CI exit code"),
        (820, 158, 110, 84, "Reports", "JSON / MD"),
    ]
    for x, y, w, h, title, sub in boxes:
        parts.append(_panel(x, y, w, h))
        parts.append(_text(x + w / 2, y + 38, title, 15, INK, "bold", "middle"))
        parts.append(_text(x + w / 2, y + 60, sub, 12, MUTED, "normal", "middle"))
    arrows = [((216, 138), (300, 138)), ((216, 262), (300, 262)),
              ((500, 138), (584, 138)), ((400, 220), (400, 180)),
              ((684, 180), (684, 220)), ((784, 200), (820, 200)),
              ((500, 262), (584, 262))]
    for (x1, y1), (x2, y2) in arrows:
        parts.append(f"<line x1='{x1}' y1='{y1}' x2='{x2}' y2='{y2}' "
                     f"stroke='{ACCENT}' stroke-width='2'/>")
        parts.append(f"<circle cx='{x2}' cy='{y2}' r='3.5' fill='{ACCENT}'/>")
    parts.append(_panel(300, 336, 484, 52))
    parts.append(_text(542, 368, "Repository: InMemory | SQLite (stdlib core)",
                       14, INK, "normal", "middle"))
    parts.append("</svg>")
    return "".join(parts)


def main() -> int:
    ASSETS.mkdir(exist_ok=True)
    (ASSETS / "dashboard.svg").write_text(dashboard(), encoding="utf-8")
    (ASSETS / "architecture.svg").write_text(architecture(), encoding="utf-8")
    print(f"wrote {ASSETS / 'dashboard.svg'} and {ASSETS / 'architecture.svg'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
