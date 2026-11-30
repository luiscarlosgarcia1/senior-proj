"""Audit-only evidence taxonomy for Hidalgo susceptibility v1.

This module defines what evidence a candidate may record and the safeguards
that must be present before a future supervised model is proposed.  It has no
role in geometry classification: callers compose its records into an audit
after the TWDB-based candidate has been built.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


SUPERVISED_UPGRADE_PREREQUISITES = (
    "authoritative terrain and flow inputs",
    "current land-cover or imperviousness inputs",
    "relevant authoritative asset data",
    "documented input semantics and licensing",
    "independent spatially explicit holdouts",
)

LEARNED_COMPONENT_EVALUATION_REQUIREMENT = "Report spatially blocked and event-held-out results."

UPGRADE_GUARDRAILS = (
    "Do not train v1 from contextual drainage, infrastructure, historic flood, report, or FIRM evidence.",
    "A future learned model requires " + "; ".join(SUPERVISED_UPGRADE_PREREQUISITES) + ".",
    "Any learned-component evaluation must " + LEARNED_COMPONENT_EVALUATION_REQUIREMENT.lower(),
)


def evidence_boundaries(contextual_evidence: Mapping[str, Any]) -> dict[str, Any]:
    """Describe audit evidence without granting it classification authority.

    Historic FIRM and mapped-event material may be compared only after a run
    as historic diagnostics; neither can become a label, training target, or
    predictive-accuracy claim.
    """
    evidence = dict(contextual_evidence)
    return {
        "twdb_classification_inputs": {
            "records": ("TWDB 1% annual-chance extent", "TWDB 0.2% annual-chance extent"),
            "role": "classification input",
            "permitted_use": "assign v1 High, Moderate, and Low classes",
            "prohibited_use": ("predictive training truth", "predictive accuracy claim"),
        },
        "contextual_drainage": {
            "records": evidence.get("drainage", ()),
            "role": "audit context only",
            "prohibited_use": ("classification input", "predictive training truth"),
        },
        "contextual_infrastructure": {
            "records": evidence.get("infrastructure", ()),
            "role": "audit context only",
            "prohibited_use": ("classification input", "predictive training truth"),
        },
        "historic_firm": {
            "records": evidence.get("historic_firm", ()),
            "role": "historic-concordance diagnostic only",
            "prohibited_use": ("classification input", "predictive training truth", "predictive accuracy"),
        },
        "contextual_historical_flood": {
            "records": evidence.get("historical_flood", ()),
            "role": "audit context only",
            "prohibited_use": ("classification input", "predictive training truth", "predictive accuracy"),
        },
        "mapped_events": {
            "records": evidence.get("mapped_events", ()),
            "role": "historical-agreement diagnostic only",
            "prohibited_use": ("classification input", "predictive training truth", "predictive accuracy"),
        },
        "reports": {
            "records": evidence.get("reports", ()),
            "role": "audit context only",
            "prohibited_use": ("classification input", "predictive training truth"),
        },
    }
