# SPDX-License-Identifier: EUPL-1.2
"""The pure, offline part of the replicate campaign of rung v7 (arm H, a second campaign).

The registration is "Amendment 2026-12-04: rung v7, replicate campaign" in
``docs/analyst-evaluation-protocol.md``. The replicate runs the identical design of rung v7 a second
time: the same tag, prompt, optimiser settings, boxes, model, effort and run counts. This module
holds what the runner and the report share about the second campaign: the folder names, the
registration heading, the campaign entry of a record, the registration time and the sentence that
says whether a rate of the replicate is within the margin of the same rate of the v7 campaign. The
two campaigns are never pooled. It imports no CAD kernel and no model and makes no network call.
"""

from __future__ import annotations

import importlib.util
import subprocess
from collections.abc import Mapping
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from typing import Any, NamedTuple

SCRIPTS = Path(__file__).resolve().parent


def _sibling(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


V7 = _sibling("analyst_eval_v7")
EV = V7.EV

REPLICATE_AMENDMENT_HEADING = "## Amendment 2026-12-04: rung v7, replicate campaign"
REPLICATE_LIVE_FOLDER = "h-rep"
REPLICATE_DRY_FOLDER = "h-rep-dry"
# The key of ``evaluation_cell`` that names the campaign of a replicate record. A v7 record has
# none.
CAMPAIGN_KEY = "campaign"
CAMPAIGN_V7 = "v7"
CAMPAIGN_REPLICATE = "replicate"
CAMPAIGNS = (CAMPAIGN_V7, CAMPAIGN_REPLICATE)
# The replicate alone may spend this much (USD, at the registered prices).
TOTAL_LIMIT_USD = 3.0
# The replicate is within the margin of the v7 campaign when the two rates differ by less than this
# (a share, so 0.10 is 10 percentage points), on either side.
MARGIN = 0.10
HEADLINE_STRATUM = "needle"

# What each reading is called, and the count it is made of.
READING_NAME = {
    "needle": "needle hit rate",
    "e1_positive": "E1 hit rate",
    "near_miss": "near-miss false alarm rate",
}
CAVEAT_BEYOND = "the interval does not exclude a difference of the margin or more"
CAVEAT_INSIDE = "the interval does not exclude a difference inside the margin"


class Campaign(NamedTuple):
    """What differs between the two campaigns of arm H: folders, heading, entry and log title."""

    name: str
    live_folder: str
    dry_folder: str
    heading: str
    mark: str | None
    log_label: str


_CAMPAIGNS = {
    CAMPAIGN_V7: Campaign(
        CAMPAIGN_V7, V7.LIVE_FOLDER, V7.DRY_FOLDER, V7.V7_AMENDMENT_HEADING, None, "v7"
    ),
    CAMPAIGN_REPLICATE: Campaign(
        CAMPAIGN_REPLICATE,
        REPLICATE_LIVE_FOLDER,
        REPLICATE_DRY_FOLDER,
        REPLICATE_AMENDMENT_HEADING,
        CAMPAIGN_REPLICATE,
        "v7 replicate",
    ),
}


def campaign(name: str) -> Campaign:
    """The campaign called ``name``: ``v7`` or ``replicate``."""
    try:
        return _CAMPAIGNS[name]
    except KeyError:
        raise ValueError(f"unknown campaign {name!r}: use one of {', '.join(CAMPAIGNS)}") from None


def campaign_problem(record: Mapping[str, Any], chosen: Campaign) -> str | None:
    """Why the record does not belong to the folder of ``chosen``, or ``None``.

    A replicate record carries ``"campaign": "replicate"`` in its ``evaluation_cell`` and a v7
    record carries no ``campaign`` entry. A record of one campaign in the folder of the other is a
    mix that the pooling rule forbids. A record with no cell has no entry, which a v7 folder allows
    and a replicate folder refuses.
    """
    cell = record.get("evaluation_cell")
    has_entry = isinstance(cell, Mapping) and CAMPAIGN_KEY in cell
    entry = cell.get(CAMPAIGN_KEY) if isinstance(cell, Mapping) else None
    if chosen.mark is None:
        if has_entry:
            return (
                f"the record carries the campaign entry {entry!r}: it belongs to another campaign "
                "than the v7 campaign, and the campaigns never share a folder"
            )
        return None
    if entry != chosen.mark or not isinstance(entry, str):
        return (
            f"the record is not a {chosen.mark} record (campaign entry {entry!r}): the campaigns "
            "never share a folder"
        )
    return None


def amendment_commit_time(repo: Path) -> datetime:
    """The committer time of the first commit that adds the replicate heading to the protocol."""
    try:
        return EV.amendment_commit_time(repo, REPLICATE_AMENDMENT_HEADING)
    except (ValueError, subprocess.CalledProcessError, OSError) as exc:
        raise ValueError(
            f"the v7 replicate amendment {REPLICATE_AMENDMENT_HEADING!r} has no commit in "
            f"{EV.PROTOCOL_PATH}: commit it before any replicate record"
        ) from exc


# --- the readings -------------------------------------------------------------------------------


def _check_stratum(stratum: str) -> None:
    if stratum not in READING_NAME:
        raise ValueError(
            f"unknown stratum {stratum!r} for a reading: use one of {', '.join(READING_NAME)}"
        )


def is_headline(stratum: str) -> bool:
    """True for the needle hit rate, the headline reading. The other readings are secondary."""
    _check_stratum(stratum)
    return stratum == HEADLINE_STRATUM


def reading_counts(stratum: str, tallied: Mapping[str, Any]) -> tuple[int, int]:
    """The successes and the scored runs of a reading: hits, or false alarms on near-miss boxes."""
    _check_stratum(stratum)
    key = "false_alarms" if stratum == "near_miss" else "k"
    return int(tallied[key]), int(tallied["n"])


def replicates_phrase(stratum: str) -> str:
    """The phrase of the registration for a rate that is within the margin of the v7 campaign."""
    _check_stratum(stratum)
    name = READING_NAME[stratum]
    return f"the {name} replicates: the replicate is within the margin of the v7 campaign"


def does_not_replicate_phrase(stratum: str) -> str:
    """The phrase of the registration for a rate that is outside the margin of the v7 campaign."""
    _check_stratum(stratum)
    name = READING_NAME[stratum]
    return (
        f"the {name} does not replicate: the replicate differs from the v7 campaign by the margin "
        "or more"
    )


def _rounded(value: float) -> float:
    """Three decimals, with no negative zero, so a tiny negative number prints as 0.000."""
    return round(value, 3) + 0.0


def _where() -> str:
    """The words that tie a sentence to its model, effort and date."""
    return f"model {EV.MODEL_ID}, effort {V7.V7_EFFORT}, registered {V7.REGISTERED_DATE}"


def _proportion(k: int, n: int) -> None:
    if n < 0 or not 0 <= k <= n:
        raise ValueError(f"{k} successes in {n} trials is not a proportion")


def _counts(stratum: str, k_rep: int, n_rep: int, k_v7: int, n_v7: int) -> str:
    if stratum == "near_miss":
        return (
            f"the replicate had {k_rep} false alarms in {n_rep} scored runs and the v7 campaign "
            f"had {k_v7} false alarms in {n_v7}"
        )
    return (
        f"the replicate hit {k_rep} of {n_rep} scored runs and the v7 campaign hit {k_v7} of {n_v7}"
    )


def replication_sentence(stratum: str, k_rep: int, n_rep: int, k_v7: int, n_v7: int) -> str:
    """The sentence the registration allows for one rate of the replicate against the v7 campaign.

    The replicate has ``k_rep`` successes in ``n_rep`` scored runs and the v7 campaign ``k_v7`` in
    ``n_v7``. With ``d`` the rate of the replicate minus the rate of the v7 campaign, an absolute
    ``d`` below 0.10 says that the rate replicates and an absolute ``d`` of 0.10 or more says that
    it does not. The comparison runs on exact fractions, so a difference of exactly 0.10 counts as
    outside the margin. The Newcombe 95 percent interval of ``d`` is read to three decimals. A
    replicated reading whose interval leaves the margin says so, and so does a reading that does not
    replicate whose interval reaches inside the margin. A side with no scored run leaves the reading
    not evaluated.
    """
    _check_stratum(stratum)
    _proportion(k_rep, n_rep)
    _proportion(k_v7, n_v7)
    name = READING_NAME[stratum]
    boxes = V7.BOXES_OF_STRATUM[stratum]
    scope = _where()
    counts = _counts(stratum, k_rep, n_rep, k_v7, n_v7)
    if n_rep == 0 or n_v7 == 0:
        return (
            f"The reading of the {name} on {boxes} is not evaluated ({scope}): {counts}, and the "
            "comparison needs a scored run on both sides."
        )
    margin = Fraction(str(MARGIN))
    outside = abs(Fraction(k_rep, n_rep) - Fraction(k_v7, n_v7)) >= margin
    difference, lower, upper = V7.newcombe_difference(k_v7, n_v7, k_rep, n_rep)
    low, high = _rounded(lower), _rounded(upper)
    phrase = does_not_replicate_phrase(stratum) if outside else replicates_phrase(stratum)
    text = (
        f"On {boxes} ({scope}) {counts}. The difference replicate minus v7 is "
        f"{_rounded(difference):+.3f} (Newcombe 95% [{low:.3f}, {high:.3f}]), "
        f"{'outside' if outside else 'within'} the margin of {MARGIN:.2f}: {phrase}."
    )
    interval = f"The interval [{low:.3f}, {high:.3f}]"
    if not outside and (low < -MARGIN or high > MARGIN):
        text += f" {interval} leaves the margin of {MARGIN:.2f}: {CAVEAT_BEYOND}."
    if outside and low < MARGIN and high > -MARGIN:
        text += f" {interval} reaches inside the margin of {MARGIN:.2f}: {CAVEAT_INSIDE}."
    return text
