---
inclusion: always
---

# Security and license

## License

- First-party code, tests, specs and docs: `EUPL-1.2` only. `LICENSE` holds the unmodified official English text. A test pins its SHA-256.
- Add `# SPDX-License-Identifier: EUPL-1.2` to original source files.
- Third-party code keeps its own license and notices. Strands is Apache-2.0 and its NOTICE ships with any artifact that bundles it. OCCT is LGPL 2.1 with an exception. The OCP wrapper's Apache license does not change that.
- A source-only release needs the project license, notices and an ownership check. A binary or container release needs the full audit in spec section 10.4 first.

## Provenance and ownership

- Everything here is new work for the contest window or disclosed. Fixtures are synthetic.
- No employer, client or customer code, models, data or plans. No private product plan in this repo or its history.
- Record the source and license of every asset in `fixtures/LICENSES.md` when assets arrive.

## Secrets and data

- `GROQ_API_KEY` lives in the server-side environment. Never in Git, `.kiro/`, logs, evidence, prompts or the frontend.
- Never put a secret in argv or print it. Check presence with `[ -n "${VAR:-}" ]`.
- Model calls need an explicit user action. No CAD upload and no customer data by default.
- The local app binds to `127.0.0.1`, validates Host and Origin, and puts a token on every mutating route. Native CAD parsers are an untrusted-input boundary.
- Run a secret scan over the full history before the repo goes public. Deleting a file from the latest commit does not remove it from history.

## Publication

The repo stays private during development. Publishing needs the owner's explicit go-ahead and a clean history audit.
