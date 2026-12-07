# Planted scenarios (seed 42)

ILLUSTRATIVE SYNTHETIC DATA - not actual TCM data or approved specifications

These problems are built into the synthetic data on purpose so the demo has something real
to find. Detection is the platform's job; nothing below is fed to it.

## Property model

Lab results follow `expected_properties()` in `compound_intelligence/data/synthetic.py`:
hardness rises with carbon black and filler and falls with oil; tensile strength and Mooney
viscosity rise with carbon black; elongation falls with carbon black and filler; cure time
falls with accelerator and sulfur. Small process effects (dump temperature) and noise are
added. Coefficients are illustrative, not real compound science.

Specification limits are set around each compound's expected values. Hardness specs were
tightened from 1 June 2025 for CMP-105, CMP-108, CMP-113, CMP-120.

## Scenario A: mixer MIX-02 misses maintenance

- Last preventive maintenance done: 09 Jun 2025; next was due 24 Jul 2025
  and never happened.
- After the due date, its dump temperature creeps up about 2.0 °C per
  week (largest drift 14.0 °C), mix time (so cycle time) and energy rise, and
  hardness and Mooney viscosity of everything it mixes drift high.
- 24 batches affected; 10 have at least one
  out-of-spec first result.
- Three temperature-control breakdowns on MIX-02 in the last four weeks of data.
- Expected path in the app: overdue maintenance → process drift → hardness drift and out-of-spec
  alerts → traceability shows the common mixer → issue for maintenance.

## Scenario B: an off-grade carbon black lot

- Lot LOT-25-00489 (RM-CB-N774) was released but is off-grade.
- 12 batches used it, across 3 compounds
  (CMP-111, CMP-113, CMP-115) and 7 mixers (MIX-01, MIX-02, MIX-03, MIX-05, MIX-06, MIX-07, MIX-08).
- Their tensile strength is about 5.5 MPa low and elongation about
  70% low; 12 of them have a tensile test.
- Expected path in the app: low-tensile out-of-spec alerts → traceability shows the shared lot →
  forward trace lists every batch that used it → issue for quality.
