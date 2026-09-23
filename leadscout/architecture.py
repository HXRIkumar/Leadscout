"""Small, dependency-free architecture summary for onboarding and interviews."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ArchitectureStage:
    name: str
    responsibility: str
    boundary: str


STAGES = (
    ArchitectureStage(
        "Discover",
        "Accept a domain from discovery adapters or a manual add.",
        "External sources are optional; the core workflow can run from cached pages.",
    ),
    ArchitectureStage(
        "Research",
        "Fetch a small set of public pages and store source text with crawl metadata.",
        "Offline mode replaces network access with an explicit cache-only contract.",
    ),
    ArchitectureStage(
        "Verify",
        "Extract candidate signals and keep only claims backed by an exact source quote.",
        "Unverified or paraphrased claims fail closed and never reach the brief.",
    ),
    ArchitectureStage(
        "Diagnose",
        "Calculate an explainable opportunity score and a labelled cost estimate.",
        "Deterministic rules remain available when no LLM key is configured.",
    ),
    ArchitectureStage(
        "Present",
        "Write a Markdown or self-contained HTML brief and track the lead in SQLite.",
        "Nothing sends email automatically; a human reviews every external action.",
    ),
)


def format_architecture() -> str:
    """Return a stable text walkthrough suitable for terminals and tests."""
    lines = ["LeadScout request lifecycle", ""]
    for index, stage in enumerate(STAGES, start=1):
        lines.extend(
            (
                f"{index}. {stage.name}",
                f"   Does: {stage.responsibility}",
                f"   Boundary: {stage.boundary}",
            )
        )
    return "\n".join(lines)
