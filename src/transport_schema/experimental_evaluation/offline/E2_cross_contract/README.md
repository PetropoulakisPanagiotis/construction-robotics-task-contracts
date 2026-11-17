# E2 — Cross-contract consistency and static screening (50 cases)

**Research question:** Can individually valid contracts form an inconsistent or statically
incompatible task specification?

- **L1+L2 baseline:** `SchemaValidator` plus existing model `check_local()` on each
  supplied document independently (task, profile, capabilities, zones, context).
- **L3 diagnostic projection:** L3-specific finding codes extracted from the one
  *full* `TaskContractValidator` report. **This is not a separate executable L3
  engine or an independent L3-only ablation.** Its status reflects only the
  selected reference/identity diagnostics and baseline local status.
- **Full proposed L1–L4:** `TaskContractValidator.check()` with the same supplied
  task and companions. No runtime admission or physical checks are performed.

The 50 fixed perturbations cover mismatched identity/revision and zone references,
undeclared transport capability and carrier, source/destination operation permissions,
map-frame and map-transition conflicts, unauthorized operating-context zones,
illustrative carrier mass exceedances, and unresolved mass/limits or missing companions.
The source profile's unknown mass limit is never replaced by a real Husky rating.

**Metrics:** incompatibility detection (`REJECTED` among independently annotated
incompatible cases), false acceptance (`VALID` for an incompatible case), and correct
unresolved decisions (`REVIEW_REQUIRED` for an annotated unresolved case). The L3
projection is reported separately and must not be described as independently
executing L3 checks. All synthetic inputs are fixture declarations, not verified
hardware facts. Identical root fixtures and similar mutations limit generalization.
