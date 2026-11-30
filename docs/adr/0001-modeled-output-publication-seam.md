# Modeled-output publication seam

## Status

Accepted, 2026-11-11.

## Decision

A modeled candidate is constructed outside persistence as a complete
`ModeledLayerPublication`: a deterministic `ModelRunAudit`, an ordinary
`layers` row, optional `layer_tiles`, and the ordinary `data_sources` row.
`pipeline/modeled_output.py` validates the complete package before issuing any
write, then writes every artifact in the database transaction supplied by
`open_database`.

`model_runs` is the canonical audit table. Its deterministic run identifier
and fingerprint derive from the model version, county, inputs, and parameters;
validation and publication outcome are stored separately, as canonical JSON.

## Consequences

The app keeps using its existing layer and tile delivery contracts. A future
candidate builder can add a model without adding a bespoke persistence or API
path. An invalid candidate cannot replace an already published modeled layer
because all validation is complete before the transaction writes anything.
