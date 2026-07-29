"""
Tests for the Lambda prediction handler.

Run: pytest tests/test_lambda_handler.py -v
"""

import json
import pytest

from src.serving.lambda_handler import (
    encode_input,
    classify_risk,
    lambda_handler,
)


SAMPLE_LOAN = {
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


class TestClassifyRisk:
    def test_high_risk(self):
        assert classify_risk(0.20) == "high"

    def test_medium_risk(self):
        assert classify_risk(0.10) == "medium"

    def test_low_risk(self):
        assert classify_risk(0.02) == "low"

    def test_boundary_high(self):
        assert classify_risk(0.15) == "high"

    def test_boundary_medium(self):
        assert classify_risk(0.05) == "medium"


class TestEncodeInput:
    @pytest.fixture(autouse=True)
    def _load(self):
        """Ensure model and encoders are loaded before encode tests."""
        from src.serving.lambda_handler import load_model
        load_model()

    def test_returns_correct_length(self):
        """Feature vector should have 21 numeric + 8 categorical = 29 elements."""
        features = encode_input(SAMPLE_LOAN)
        assert len(features) == 29

    def test_handles_missing_fields(self):
        """Missing fields should default to 0 or 'unknown'."""
        sparse_loan = {"credit_score": 700, "loan_age": 24}
        features = encode_input(sparse_loan)
        assert len(features) == 29
        assert features[0] == 700.0  # credit_score is first numeric

    def test_all_values_are_float(self):
        features = encode_input(SAMPLE_LOAN)
        assert all(isinstance(v, float) for v in features)


class TestLambdaHandler:
    def test_health_check(self):
        event = {"httpMethod": "GET", "path": "/health"}
        response = lambda_handler(event, None)
        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        assert body["status"] == "healthy"

    def test_predict_returns_probability(self):
        event = {
            "httpMethod": "POST",
            "path": "/predict",
            "body": json.dumps(SAMPLE_LOAN),
        }
        response = lambda_handler(event, None)
        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        assert "prepayment_probability" in body
        assert 0.0 <= body["prepayment_probability"] <= 1.0
        assert body["risk_tier"] in ("low", "medium", "high")
        assert body["loan_sequence_number"] == "F20Q10000123"

    def test_predict_with_string_body(self):
        """API Gateway sends body as a string, not a dict."""
        event = {
            "httpMethod": "POST",
            "path": "/predict",
            "body": json.dumps(SAMPLE_LOAN),
        }
        response = lambda_handler(event, None)
        assert response["statusCode"] == 200

    def test_unknown_route_returns_404(self):
        event = {"httpMethod": "DELETE", "path": "/unknown"}
        response = lambda_handler(event, None)
        assert response["statusCode"] == 404

    def test_malformed_body_returns_500(self):
        event = {
            "httpMethod": "POST",
            "path": "/predict",
            "body": "not valid json{{{",
        }
        response = lambda_handler(event, None)
        assert response["statusCode"] == 500