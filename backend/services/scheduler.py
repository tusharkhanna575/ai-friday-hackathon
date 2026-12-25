"""Turn failure predictions into a ranked maintenance schedule."""

from datetime import date, timedelta

import pandas as pd


def generate_schedule(df: pd.DataFrame, limit: int) -> list[dict]:
    """One slot a day for the `limit` highest-priority machines, starting tomorrow."""
    latest = df.drop_duplicates(subset=["machine_id"], keep="last").copy()
    latest["priority"] = (
        0.5 * latest["failure_prob"]
        + 0.3 * latest["process_temp"] / 315
        + 0.2 * latest["torque"] / 80
    )
    top = latest.sort_values("priority", ascending=False).head(limit)
    return [
        {
            "machine_id": int(row.machine_id),
            "title": f"Machine {int(row.machine_id)} Maintenance",
            "priority": round(float(row.priority), 3),
            "failure_prob": round(float(row.failure_prob), 3),
            "scheduled_date": (date.today() + timedelta(days=offset)).isoformat(),
            "status": "scheduled",
        }
        for offset, row in enumerate(top.itertuples(), start=1)
    ]
