# Hidalgo modeled susceptibility fills historic FIRM coverage gaps

## Status

Accepted, 2026-11-30.

## Requirement

The modeled Hidalgo layer must fill only the white, unclassified areas within
Hidalgo County left by the “Hidalgo historic flood zones (1981 FIRM)” layer. It
must not cover or replace existing historic zones.

## Decision

Keep the stable `hidalgo-modeled-susceptibility` identity and v2 TWDB
classification rules, but intersect all three modeled classes with the county
boundary minus the union of the displayed historic FIRM polygons. This includes
holes within historic polygons and county areas outside their coverage.

Use the same category dissolve and 0.0003-degree topology-preserving display
simplification for both the historic map and its exclusion mask. Do not snap or
simplify the historic mask onto the coarser TWDB grid. Shared preparation keeps
modeled boundaries aligned with the historic polygons the user sees.

Every historic polygon counts as existing coverage, including low-hazard Zone C
and X. The checked-in source has no unknown categories. If an approved future
source includes an uncategorized polygon, that polygon remains excluded too:
it renders gray, rather than being a white gap. The historic layer is unchanged.

TWDB alone assigns High, Moderate, and Low. The historic FIRM determines only
where modeled output is published; it supplies no class labels or training
truth. Contextual evidence remains audit-only. Pin the historic source digest,
include the mask and display tolerance in run identity, and record its role and
gap area in the audit. This changes the deterministic run ID while retaining
the map-facing layer ID and v2 title.

Validate complete gap coverage, no historic overlap, no class overlap, valid
polygons, and the final coordinate budget. Existing source-area and footprint
drift limits still describe TWDB generalization before masking; removing
historic coverage is intentional and is recorded separately as publication
scope.

## Verification

Regression tests exercise actual displayed historic coverage against the real
frozen modeled output, and a miniature approved input set with independently
known High, Moderate, Low, and excluded historic locations. Publication keeps
its existing atomic database boundary and API delivery contracts.
