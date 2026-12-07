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
tightened from 1 June 2025 for CMP-102, CMP-107, CMP-113, CMP-116.

## Scenario A: mixer MIX-02 misses maintenance

- Last preventive maintenance done: 09 Jun 2025; next was due 24 Jul 2025
  and never happened.
- After the due date, its dump temperature creeps up about 2.0 °C per
  week (largest drift 14.0 °C), mix time and energy rise, and hardness and Mooney
  viscosity of everything it mixes drift high.
- 35 batches affected; 24 have at least one
  out-of-spec first result.
- Three temperature-control breakdowns on MIX-02 in September and October 2025.
- Expected path in the app: overdue maintenance → process drift → hardness drift and out-of-spec
  alerts → traceability shows the common mixer → issue for maintenance.

## Scenario B: an off-grade carbon black lot

- Lot LOT-25-00320 (RM-CB-N550) was released but is off-grade.
- 13 batches used it, across 3 compounds
  (CMP-103, CMP-104, CMP-105) and 7 mixers (MIX-01, MIX-02, MIX-03, MIX-04, MIX-05, MIX-06, MIX-07).
- Their tensile strength is about 5.5 MPa low and elongation about
  70% low; 13 of them have a tensile test.
- Expected path in the app: low-tensile out-of-spec alerts → traceability shows the shared lot →
  forward trace lists every batch that used it → issue for quality.
