# Planted scenarios (seed 42)

ILLUSTRATIVE SYNTHETIC DATA from an independent prototype - not affiliated with or connected to TCM; not actual TCM data or approved specifications

These problems are built into the synthetic data on purpose so the demo has something real
to find. Detection is the platform's job; nothing below is fed to it.

## Property model

Lab results follow `expected_properties()` in `compound_intelligence/data/synthetic.py`:
hardness rises with carbon black and filler and falls with oil; tensile strength and Mooney
viscosity rise with carbon black; elongation falls with carbon black and filler; cure time
falls with accelerator and sulfur. Small process effects (dump temperature) and noise are
added. Coefficients are illustrative, not real compound science.

Specification limits are set around each compound's expected values. Hardness specs were
tightened from 1 June 2025 for CMP-105, CMP-113, CMP-115, CMP-118.

## Scenario A: mixer MIX-02 misses maintenance

- Last preventive maintenance done: 09 Jun 2025; next was due 24 Jul 2025
  and never happened.
- After the due date, its dump temperature creeps up about 2.0 °C per
  week (largest drift 14.0 °C), mix time (so cycle time) and energy rise, and
  hardness and Mooney viscosity of everything it mixes drift high.
- 55 batches affected; 31 have at least one
  out-of-spec first result.
- Three temperature-control breakdowns on MIX-02 in the last four weeks of data.
- Expected path in the app: overdue maintenance → process drift → hardness drift and out-of-spec
  alerts → traceability shows the common mixer → issue for maintenance.

## Scenario B: an off-grade carbon black lot

- Lot LOT-25-00489 (RM-CB-N774) was released but is off-grade.
- 12 batches used it, across 4 compounds
  (CMP-111, CMP-113, CMP-115, CMP-118) and 4 mixers (MIX-01, MIX-02, MIX-03, MIX-04).
- Their tensile strength is about 5.5 MPa low and elongation about
  70% low; 12 of them have a tensile test.
- Expected path in the app: low-tensile out-of-spec alerts → traceability shows the shared lot →
  forward trace lists every batch that used it → issue for quality.

## Scenario C: polychloroprene is running short

- Deliveries of RM-CR-W (Polychloroprene W) in the last 30 days were short (just
  enough for what was used), and 0 of the lots due in that period have not arrived
  yet (received after the last production day). Its older unused lots are held in quarantine
  after a supplier quality complaint.
- On the last production day it has about 588 kg of released stock
  against about 41 kg used per day: roughly 14.3 days of
  cover, with a 40-day supplier lead time.
- Stock of every other material follows consumption: older lots are nearly used up and recent
  deliveries are still mostly full.
- Expected path in the app: shortage alert for RM-CR-W → open orders that need it →
  purchasing decides (the app does not order anything).
