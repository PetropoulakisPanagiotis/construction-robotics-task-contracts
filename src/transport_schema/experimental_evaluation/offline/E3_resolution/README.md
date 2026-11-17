# E3 — Policy-bound information resolution and revalidation (50 cases)

**Research question:** How do registered resolution policies respond to incomplete
information without asserting unsupported critical values?

The baseline validates the input snapshot with no automatic resolution; the
proposed approach calls the existing `ResolutionEngine.resolve()` for STRICT,
ASSISTED or FLEXIBLE, then reads its actual candidate and post-resolution
snapshot assessment. The 50 cases include the original 18 robot-state mode
comparisons, 30 missing required properties across issue policies, feedback,
capabilities, semantic zones and tasks (10 scenarios x 3 modes), and 2 complete
controls. `expected.json` predeclares both decisions and inspected candidate
field states. No new resolution provider or default value is fabricated.

**Metrics:** candidate-and-snapshot agreement; correct abstentions on the 30
explicit no-source cases; and unsupported field assertions for those same cases.
Missing critical properties remain absent when no authorized source exists;
UNKNOWN does not mean observed or verified. The old robot-state registry note
example is an *optional* candidate fill, not a physical sensor measurement.

**Current limitation:** `ResolutionEngine(document_type='robot_profile')` fails
its packaged consistency audit for the supplied v3.23.0 configuration before
any case starts. This is deliberately excluded from the 50 runnable cases and
must be addressed in production configuration separately. Full L3/L4
post-resolution *task admission* is not established by this suite; the domain
resolver performs its registered validation, while E2 handles static compatibility.
