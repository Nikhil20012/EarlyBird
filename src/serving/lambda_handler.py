"""
Lambda handler for the EarlyBird prepayment prediction API.

Expects a JSON payload with loan characteristics and current market conditions.
Returns prepayment probability and a risk tier.

Deployed behind API Gateway as a REST endpoint:
  POST /predict  -> prepayment probability for a single loan-month
  GET  /health   -> service health check
"""

import json
import os
from pathlib import Path

import numpy as np

# XGBoost and encoders are loaded at cold start, reused across invocations
MODEL = None
ENCODERS = None

# Same feature order as training
NUMERIC_FEATURES = [
    "credit_score", "orig_upb", "orig_ltv", "orig_cltv", "orig_dti",
    "orig_interest_rate", "orig_loan_term", "num_units", "num_borrowers",
    "mi_pct", "loan_age", "remaining_months", "current_upb",
    "current_interest_rate", "delinquency_months", "rate_incentive",
    "market_rate_proxy", "burnout_index", "ltv_refreshed",
    "has_refi_equity", "upb_ratio",
]

CATEGORICAL_FEATURES = [
    "channel", "loan_purpose", "occupancy_status", "property_type",
    "first_time_homebuyer", "seasoning_bucket", "credit_bucket",
    "property_state",
]

ALL_FEATURES = NUMERIC_FEATURES + CATEGORICAL_FEATURES


def load_model():
    """Load model and label encoders once per Lambda container."""
    global MODEL, ENCODERS
    if MODEL is not None:
        return

    import xgboost as xgb

    model_path = os.environ.get("MODEL_PATH", "models/xgb_prepayment.json")
    encoder_path = os.environ.get("ENCODER_PATH", "models/label_encoders.json")

    MODEL = xgb.XGBClassifier()
    MODEL.load_model(model_path)

    with open(encoder_path) as f:
        ENCODERS = json.load(f)


def encode_input(payload: dict) -> list[float]:
    """Convert a raw prediction request into the feature vector the model expects."""
    features = []

    for col in NUMERIC_FEATURES:
        val = payload.get(col, 0)
        features.append(float(val) if val is not None else 0.0)

    for col in CATEGORICAL_FEATURES:
        val = str(payload.get(col, "unknown"))
        classes = ENCODERS.get(col, [])
        if val in classes:
            features.append(float(classes.index(val)))
        else:
            # Fall back to "unknown" if the category wasn't seen in training
            if "unknown" in classes:
                features.append(float(classes.index("unknown")))
            else:
                features.append(0.0)

    return features


def classify_risk(probability: float) -> str:
    """Map probability to a risk tier for downstream consumers."""
    if probability >= 0.15:
        return "high"
    elif probability >= 0.05:
        return "medium"
    else:
        return "low"


def handle_predict(body: dict) -> dict:
    """Run prediction on a single loan-month."""
    load_model()

    feature_vector = encode_input(body)
    input_array = np.array([feature_vector])

    probability = float(MODEL.predict_proba(input_array)[0][1])
    risk_tier = classify_risk(probability)

    return {
        "prepayment_probability": round(probability, 6),
        "risk_tier": risk_tier,
        "loan_sequence_number": body.get("loan_sequence_number", "unknown"),
    }


def handle_health() -> dict:
    """Basic health check to confirm the model is loaded."""
    load_model()
    return {
        "status": "healthy",
        "model_loaded": MODEL is not None,
    }


def lambda_handler(event, context):
    """AWS Lambda entry point. Routes based on HTTP method and path."""
    # API Gateway passes method and path differently depending on
    # whether it's a REST API or HTTP API integration
    http_method = event.get("httpMethod") or event.get("requestContext", {}).get("http", {}).get("method", "GET")
    path = event.get("path") or event.get("rawPath", "/")

    try:
        if path.endswith("/health") or http_method == "GET":
            result = handle_health()
            status_code = 200

        elif path.endswith("/predict") and http_method == "POST":
            body = event.get("body", "{}")
            if isinstance(body, str):
                body = json.loads(body)
            result = handle_predict(body)
            status_code = 200

        else:
            result = {"error": f"Unknown route: {http_method} {path}"}
            status_code = 404

    except Exception as e:
        result = {"error": str(e)}
        status_code = 500

    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(result),
    }


# Local testing
if __name__ == "__main__":
    # Simulate a prediction request
    sample_loan = {
        "loan_sequence_number": "F20Q10000123",
        "credit_score": 750,
        "orig_upb": 300000,
        "orig_ltv": 80,
        "orig_cltv": 80,
        "orig_dti": 35,
        "orig_interest_rate": 3.5,
        "orig_loan_term": 360,
        "num_units": 1,
        "num_borrowers": 2,
        "mi_pct": 0,
        "loan_age": 36,
        "remaining_months": 324,
        "current_upb": 280000,
        "current_interest_rate": 3.5,
        "delinquency_months": 0,
        "rate_incentive": 0.75,
        "market_rate_proxy": 2.75,
        "burnout_index": 12,
        "ltv_refreshed": 65,
        "has_refi_equity": 1,
        "upb_ratio": 0.933,
        "channel": "R",
        "loan_purpose": "P",
        "occupancy_status": "P",
        "property_type": "SF",
        "first_time_homebuyer": "N",
        "seasoning_bucket": "peak",
        "credit_bucket": "excellent",
        "property_state": "CA",
    }

    # Test health
    health_event = {"httpMethod": "GET", "path": "/health"}
    print("Health:", json.dumps(json.loads(lambda_handler(health_event, None)["body"]), indent=2))

    # Test prediction
    predict_event = {
        "httpMethod": "POST",
        "path": "/predict",
        "body": json.dumps(sample_loan),
    }
    response = lambda_handler(predict_event, None)
    print("Prediction:", json.dumps(json.loads(response["body"]), indent=2))