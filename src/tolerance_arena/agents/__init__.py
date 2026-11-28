# SPDX-License-Identifier: EUPL-1.2
"""The bounded AI analyst (issue 4).

Only ``factory`` and ``provider`` import the optional Strands runtime. Everything else here
(budget, schemas, gateway) is plain Python so the verifier, replay and search never need a model,
a provider key or the agent packages.
"""
