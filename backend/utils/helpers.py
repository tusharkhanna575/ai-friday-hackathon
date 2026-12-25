import pandas as pd
from datetime import datetime

# -------------------------------

# LOAD DATA

# -------------------------------

def load_csv(path: str) -> pd.DataFrame:
    try:
        return pd.read_csv(path)
    except Exception as e:
        raise Exception(f"Error loading CSV: {str(e)}")

# -------------------------------

# RISK SCORE CALCULATION

# -------------------------------

def calculate_risk_score(row):
    try:
        return (
            0.25 * row.get("process_temp", 0) / 315 +
            0.25 * row.get("rpm", 0) / 3000 +
            0.25 * row.get("torque", 0) / 80 +
            0.25 * row.get("Tool wear [min]", 0) / 250
        )
    except Exception:
        return 0.5  # fallback

# -------------------------------

# TIMESTAMP UTILS

# -------------------------------

def get_current_timestamp():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

# -------------------------------

# VALIDATE MACHINE DATA

# -------------------------------

def validate_machine_data(df: pd.DataFrame):
    required_cols = [
        "machine_id",
        "process_temp",
        "rpm",
        "torque",
        "Tool wear [min]"
    ]

    missing = [col for col in required_cols if col not in df.columns]

    if missing:
        raise Exception(f"Missing required columns: {missing}")

    return True
