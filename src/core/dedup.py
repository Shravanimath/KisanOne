"""Pure-Python alert de-duplication logic (NO AWS imports).

Rule:
- Do NOT alert when risk label is 'Low' (below min_alert_label='Watch').
- For the same (farmerId, date), do NOT re-alert unless the risk label gets WORSE
  (e.g., Watch -> High or High -> Severe).
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from core.config import RISK_RANK


def should_send_alert(
    new_label: str,
    existing_alert: Optional[Dict[str, Any]],
    min_alert_label: str = "Watch",
) -> Tuple[bool, str]:
    """Decide whether to publish an alert for (farmerId, date).

    Returns (should_send, reason_code).
    """
    if new_label not in RISK_RANK:
        return False, "invalid_label"

    min_rank = RISK_RANK.get(min_alert_label, 1)
    new_rank = RISK_RANK[new_label]

    if new_rank < min_rank:
        return False, "below_threshold"

    if not existing_alert:
        return True, "new_alert"

    existing_label = str(existing_alert.get("riskLabel", ""))
    existing_rank = RISK_RANK.get(existing_label, -1)

    if new_rank > existing_rank:
        return True, "escalated"

    return False, "duplicate_or_not_worse"
