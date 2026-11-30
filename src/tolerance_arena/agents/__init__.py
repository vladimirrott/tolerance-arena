# SPDX-License-Identifier: EUPL-1.2
"""The bounded AI analyst (issue 4).

Only factory, tools, provider, analyst and record import the optional agent runtime (Strands, the
OpenAI client, httpx2). budget, schemas and gateway are plain Python so the verifier, replay and
search never need a model, a provider key or the agent packages.
"""
