# backend/services/ml_model.py

import threading

import pandas as pd

from sklearn.ensemble import RandomForestClassifier
from sklearn.utils import resample

_lock = threading.Lock()
_model = None

SEED = 42

# -------------------------------

# FEATURE ENGINEERING

# -------------------------------

def prepare_features(df: pd.DataFrame):
    df = df.copy()

    # Standardize column names
    df.columns = [str(col).strip() for col in df.columns]
    df.rename(columns={
        "Air temperature [K]": "air_temp",
        "Process temperature [K]": "process_temp",
        "Rotational speed [rpm]": "rpm",
        "Torque [Nm]": "torque",
        "Tool wear [min]": "tool_wear",
        "Target": "failure",
        "Machine failure": "failure"
    }, inplace=True)

    # Derived features
    df["temp_diff"] = df["process_temp"] - df["air_temp"]
    df["high_stress"] = (df["torque"] > 60).astype(int)

    features = [
        "air_temp",
        "process_temp",
        "rpm",
        "torque",
        "tool_wear",
        "temp_diff",
        "high_stress"
    ]

    missing_features = [col for col in features if col not in df.columns]
    if missing_features:
        raise ValueError(f"Missing required feature columns: {missing_features}")

    if "failure" not in df.columns:
        raise ValueError(
            "Missing target column. Expected one of: 'Target', 'Machine failure', or 'failure'."
        )

    # Fill missing values (safe fallback)
    df[features] = df[features].fillna(df[features].mean())

    return df[features], df["failure"]

# -------------------------------

# HANDLE CLASS IMBALANCE

# -------------------------------

def balance_data(X, y):
    df = X.copy()
    df["failure"] = y

    majority = df[df.failure == 0]
    minority = df[df.failure == 1]

    # If no failures exist, skip balancing
    if len(minority) == 0:
        return X, y

    minority_upsampled = resample(
        minority,
        replace=True,
        n_samples=len(majority),
        random_state=SEED
    )

    balanced_df = pd.concat([majority, minority_upsampled])

    return balanced_df.drop("failure", axis=1), balanced_df["failure"]

# -------------------------------

# TRAIN MODEL

# -------------------------------

def train_model(df: pd.DataFrame):
    X, y = prepare_features(df)

    # Balance dataset
    X_balanced, y_balanced = balance_data(X, y)

    model = RandomForestClassifier(
        n_estimators=100,
        max_depth=10,
        random_state=SEED
    )

    model.fit(X_balanced, y_balanced)

    return model

# -------------------------------

# PREDICT FAILURE PROBABILITY

# -------------------------------

def predict_failure(df: pd.DataFrame, training_data: pd.DataFrame):
    """Failure probability per row. Trains once per process, in a few seconds."""
    global _model
    with _lock:
        if _model is None:
            _model = train_model(training_data)

    X, _ = prepare_features(df)
    return _model.predict_proba(X)[:, 1]
