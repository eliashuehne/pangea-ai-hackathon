# Valencia system evidence repair

**Goal** Publish toolkit-backed siting evidence for Valencia's energy and transit plans and correct the satellite finds count.

**Architecture** Log PangeAI reads through the existing call-log hook. Rebuild the checked-in system layers and number register, then refresh the current Valencia revision through a data migration.

**Spec** Issue #231, the official Smart and Sustainable rubric, and the receipt workflow in `backend/twin_api/systems/receipts.py`.

- [x] Read the prepared energy, transit and crossing batches and paginate every partial answer.
- [x] Recheck individual demand points from groups that did not pass. Preserve crossing discrepancies in the ledger.
- [x] Remove ground solar rejected by the toolkit from proposed supply and carry the rejection receipt into derived totals.
- [x] Read only the submitted satellite evidence points in complete batches and source the count from both calls.
- [x] Refresh the measured values, sites and call metadata in the hosted data source. Exercise the migration on an isolated PostGIS database.
- [x] Verify the final energy and transit outputs, receipt coverage, register and build before requesting review.
