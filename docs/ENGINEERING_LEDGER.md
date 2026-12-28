# Engineering ledger | EOS v1.0

## DW-M001.1 | APPROVED (93c3bde)

- Origin is https://github.com/mahitss/DW-M0-Drift-Watch-.git
- Empty main baseline is 661da69a9316a29772d548a2d796e019adfb3676.
- Work branch is feat/dw-m001-1-foundation.
- Scope covers repository scaffolding, packaging, frozen configuration,
  pure validation functions, synthetic tests and the initial PRD.
- Real dataset ingestion and empirical evaluation remain outside this milestone.

## DW-M001.2 | Implemented

- Branch `feat/dw-m001-2-dataset` starts at 93c3bde.
- Acquired UCI 275 from the official ZIP. See the [dataset report](DATASET_REPORT.md)
  for the checksum, validated schema, missing hours and inclusive split boundaries.
- Freeze chronological 70/15/15 by observed rows. Round train and validation down
  separately and assign the remainder to test. Preserve missing hours as gaps.
- All 28 tests passed. No training or feature engineering performed.
