# Fixture sources and licenses

Every fixture is synthetic: a shape written for this project, with no employer, client or customer
data.

| Path | What it is | Source | License |
|---|---|---|---|
| `fixtures/assembly/pin.step`, `fixtures/assembly/block.step` | a 3 mm radius, 20 mm tall cylinder and a 12 x 12 x 20 mm box, in millimetres | written by `scripts/make_assembly_samples.py` with build123d (issue 50) | EUPL-1.2 |
| `fixtures/assembly/hinge.assembly.yaml` | the sidecar that pins the two STEP files and declares a revolute joint, a deviation and a 1.5 mm requirement | written by the same script | EUPL-1.2 |
