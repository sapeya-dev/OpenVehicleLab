# Structured planning inputs

These files make the plan easier to turn into implementation work. They are not runnable scanner configuration.

- [Feature matrix](feature-matrix.csv): desired capabilities, evidence class, priority and validation requirement.
- [Candidate queries](candidate-queries.csv): bounded research leads with live use disabled. Addresses are source-specific candidates, not a target-car command list.
- [Vehicle profile draft](vehicle-profile-draft.json): expected target identity/topology and unresolved protocol fields.
- [Telemetry example](telemetry-example.json): invented values demonstrating source, time, quality and sweep metadata. No health thresholds are implied.
- [Source revisions](source-revisions.json): inspected upstream commits and file hashes.

The implementation should replace the draft profile with a validated schema and reviewed definitions. Never make `runtime_eligible` true merely because a JSON file parses. Copying a candidate into a live profile requires the qualification and release gates in the plan.
