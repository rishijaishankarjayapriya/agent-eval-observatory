"""Deterministic demo seed data (synthetic, labelled as such everywhere).

Two dataset versions of a small support-QA golden set, candidate outputs for
a 'good' and a 'regressed' model, and traces with spans for two apps — enough
to exercise every feature offline with reproducible numbers.
"""
from __future__ import annotations

from .models import GoldenCase, Span
from .services import ObservatoryService

CASES_V1 = [
    GoldenCase("What is the capital of France?",
               "Paris is the capital of France.",
               must_contain=["Paris"], tags=["geography"]),
    GoldenCase("How do I reset my password?",
               "Open Settings, choose Security, then Reset password.",
               must_contain=["Settings", "Reset password"], tags=["support"],
               context="Password resets live under Settings > Security."),
    GoldenCase("What is 15% of 200?",
               "15% of 200 is 30.",
               must_contain=["30"], tags=["math"]),
    GoldenCase("Summarize: the cat sat on the mat all afternoon.",
               "A cat sat on a mat all afternoon.",
               tags=["summarization"]),
    GoldenCase("Which planet is known as the Red Planet?",
               "Mars is known as the Red Planet.",
               must_contain=["Mars"], tags=["science"]),
    GoldenCase("Translate 'thank you' to Spanish.",
               "Thank you in Spanish is gracias.",
               must_contain=["gracias"], tags=["translation"]),
]

# v2: one case reworded, one added, one removed — for diff demos.
CASES_V2 = [
    c for c in CASES_V1 if not c.input.startswith("Summarize")
] + [
    GoldenCase("What is the capital of Japan?",
               "Tokyo is the capital of Japan.",
               must_contain=["Tokyo"], tags=["geography"]),
]

GOOD_OUTPUTS: dict[str, dict] = {
    "What is the capital of France?":
        {"output": "Paris is the capital of France.", "latency_ms": 420, "cost_usd": 0.0011},
    "How do I reset my password?":
        {"output": "Open Settings, choose Security, then Reset password.",
         "latency_ms": 610, "cost_usd": 0.0016},
    "What is 15% of 200?":
        {"output": "15% of 200 is 30.", "latency_ms": 380, "cost_usd": 0.0009},
    "Summarize: the cat sat on the mat all afternoon.":
        {"output": "A cat sat on a mat all afternoon.", "latency_ms": 520, "cost_usd": 0.0013},
    "Which planet is known as the Red Planet?":
        {"output": "Mars is known as the Red Planet.", "latency_ms": 450, "cost_usd": 0.0010},
    "Translate 'thank you' to Spanish.":
        {"output": "Thank you in Spanish is gracias.", "latency_ms": 390, "cost_usd": 0.0008},
    "What is the capital of Japan?":
        {"output": "Tokyo is the capital of Japan.", "latency_ms": 430, "cost_usd": 0.0011},
}

# A regressed candidate: wrong facts, an invented number, slower and pricier.
REGRESSED_OUTPUTS: dict[str, dict] = {
    "What is the capital of France?":
        {"output": "London is the capital of France, founded in 1842.",
         "latency_ms": 2400, "cost_usd": 0.009},
    "How do I reset my password?":
        {"output": "Email support and wait 7 days.", "latency_ms": 2600, "cost_usd": 0.011},
    "What is 15% of 200?":
        {"output": "15% of 200 is 45.", "latency_ms": 2100, "cost_usd": 0.008},
    "Summarize: the cat sat on the mat all afternoon.":
        {"output": "A dog ran across the park.", "latency_ms": 2300, "cost_usd": 0.009},
    "Which planet is known as the Red Planet?":
        {"output": "Venus is known as the Red Planet.", "latency_ms": 2500, "cost_usd": 0.010},
    "Translate 'thank you' to Spanish.":
        {"output": "Thank you in Spanish is merci.", "latency_ms": 2200, "cost_usd": 0.008},
}

ALL_SCORER_NAMES = ["exact", "contains", "similarity", "hallucination", "latency", "cost"]


def seed_demo(service: ObservatoryService) -> dict:
    """Populate datasets + traces. Safe to call once per fresh repository."""
    v1 = service.create_dataset("support-qa", CASES_V1, version="v1",
                                description="Synthetic demo golden set")
    v2 = service.create_dataset("support-qa", CASES_V2, version="v2",
                                description="Adds Tokyo, drops summarization case")
    traces = []
    specs = [
        ("support-bot", "What is the capital of France?",
         "Paris is the capital of France.", 420, 0.0011, None, 64),
        ("support-bot", "How do I reset my password?",
         "Open Settings, choose Security, then Reset password.", 610, 0.0016, None, 88),
        ("support-bot", "What is 15% of 200?", "15% of 200 is 30.", 380, 0.0009, None, 41),
        ("support-bot", "Which planet is known as the Red Planet?",
         "Mars is known as the Red Planet.", 450, 0.0010, None, 52),
        ("support-bot", "Translate 'thank you' to Spanish.",
         "Thank you in Spanish is gracias.", 390, 0.0008, None, 47),
        ("support-bot", "Summarize the report", "", 3000, 0.0040, "upstream timeout", 0),
        ("docs-agent", "Find the refund policy",
         "Refunds are issued within 30 days.", 980, 0.0027, None, 210),
        ("docs-agent", "Find the shipping policy",
         "Orders ship within 2 business days.", 870, 0.0024, None, 186),
    ]
    for app, inp, out, latency, cost, error, tokens_ in specs:
        spans = [
            Span("retrieve", 0, latency * 0.25),
            Span("llm_call", latency * 0.25, latency * 0.65,
                 status="error" if error else "ok",
                 attributes={"model": "demo-model"}),
            Span("postprocess", latency * 0.90, latency * 0.10),
        ]
        traces.append(service.ingest(
            app, inp, out, latency, cost_usd=cost, error=error, tokens=tokens_,
            model="demo-model", app_version="1.4.0", spans=spans,
            metadata={"seed": True}))
    return {"datasets": [f"{v1.name}@{v1.version}", f"{v2.name}@{v2.version}"],
            "traces": len(traces), "trace_ids": [t.trace_id for t in traces]}
