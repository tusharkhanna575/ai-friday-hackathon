"""Demo equipment data. Replace with your asset system (CMMS, historian) before real use."""

EQUIPMENT_ITEMS = [
    "Lathe-01",
    "Pump-02",
    "Conveyor-04",
    "Compressor-03",
    "RobotArm-07",
]

EQUIPMENT_PROFILES = {
    "Lathe-01": {
        "status": "UPCOMING",
        "statusClass": "upcoming",
        "usage": [45, 62, 58, 74, 79, 67, 71],
        "healthMix": {"healthy": 64, "warning": 25, "critical": 11},
        "history": [
            "02 Mar - Coolant line inspection",
            "11 Mar - Bearing lubrication",
            "21 Mar - Alignment calibration",
        ],
        "probability": "Failure probability climbing to 41% over 5 days.",
    },
    "Pump-02": {
        "status": "CRITICAL",
        "statusClass": "critical",
        "usage": [62, 70, 76, 88, 90, 83, 95],
        "healthMix": {"healthy": 45, "warning": 33, "critical": 22},
        "history": [
            "26 Feb - Seal replacement",
            "10 Mar - Pressure valve check",
            "19 Mar - Flow correction",
        ],
        "probability": "Failure probability at 68% with anomaly spikes in pressure waveform.",
    },
    "Conveyor-04": {
        "status": "UPCOMING",
        "statusClass": "upcoming",
        "usage": [31, 35, 40, 38, 44, 48, 42],
        "healthMix": {"healthy": 79, "warning": 16, "critical": 5},
        "history": [
            "03 Mar - Belt tension adjustment",
            "13 Mar - Motor vibration check",
            "20 Mar - Sensor cleaning",
        ],
        "probability": "Failure probability stable at 18% with low variance.",
    },
    "Compressor-03": {
        "status": "SAFE",
        "statusClass": "safe",
        "usage": [52, 50, 57, 61, 59, 63, 60],
        "healthMix": {"healthy": 72, "warning": 20, "critical": 8},
        "history": [
            "01 Mar - Filter replacement",
            "09 Mar - Pressure calibration",
            "18 Mar - Leak audit",
        ],
        "probability": "Failure probability at 24% with normal operating envelope.",
    },
    "RobotArm-07": {
        "status": "CRITICAL",
        "statusClass": "critical",
        "usage": [58, 61, 64, 69, 71, 68, 73],
        "healthMix": {"healthy": 61, "warning": 28, "critical": 11},
        "history": [
            "28 Feb - Joint backlash correction",
            "12 Mar - Servo tuning",
            "22 Mar - End-effector alignment",
        ],
        "probability": "Failure probability rising to 39% due to joint torque drift.",
    },
}
