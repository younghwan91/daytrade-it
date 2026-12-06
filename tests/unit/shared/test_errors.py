"""Exception hierarchy and error codes in `shared.errors`."""

from datetime import datetime

import pytest

from daytrade_it.shared.errors import (
    BrokerError,
    CacheError,
    ConfigurationError,
    DatabaseError,
    DomainError,
    ExternalAPIError,
    GptQuantError,
    InfrastructureError,
    InsufficientFundsError,
    InsufficientMarginError,
    InvalidSignalError,
    OpenAIAPIError,
    OrderRejectedError,
    PolygonAPIError,
    PreOrderReadError,
    RiskLimitExceededError,
    TiingoAPIError,
    ValidationError,
    error_codes,
)
from daytrade_it.shared.errors.exceptions import DartAPIError, TossNewsAPIError


@pytest.mark.parametrize(
    ("exc", "code", "parents"),
    [
        (ConfigurationError("x"), "GPTQ-100", ()),
        (ValidationError("x"), "GPTQ-200", ()),
        (InsufficientFundsError(), "GPTQ-301", (DomainError,)),
        (InvalidSignalError(), "GPTQ-302", (DomainError,)),
        (RiskLimitExceededError(), "GPTQ-303", (DomainError,)),
        (DatabaseError(), "GPTQ-401", (InfrastructureError,)),
        (CacheError(), "GPTQ-410", (InfrastructureError,)),
        (PolygonAPIError(), "GPTQ-501", (ExternalAPIError,)),
        (OpenAIAPIError(), "GPTQ-510", (ExternalAPIError,)),
        (TiingoAPIError(), "GPTQ-520", (ExternalAPIError,)),
        (TossNewsAPIError(), "GPTQ-530", (ExternalAPIError,)),
        (DartAPIError(), "GPTQ-540", (ExternalAPIError,)),
        (OrderRejectedError(), "GPTQ-601", (BrokerError,)),
        (InsufficientMarginError(), "GPTQ-602", (BrokerError,)),
        (PreOrderReadError(), "GPTQ-608", (BrokerError,)),
    ],
)
def test_error_codes_and_hierarchy(
    exc: GptQuantError, code: str, parents: tuple[type[Exception], ...]
) -> None:
    assert exc.error_code == code
    assert isinstance(exc, GptQuantError)
    assert isinstance(exc, Exception)
    for parent in parents:
        assert isinstance(exc, parent)


def test_base_error_defaults() -> None:
    exc = GptQuantError("boom")
    assert exc.error_code == "GPTQ-000"
    assert exc.message == "boom"
    assert exc.details == {}
    assert exc.correlation_id is None
    assert exc.timestamp.tzinfo is not None
    assert str(exc) == "[GPTQ-000] boom"


def test_str_includes_correlation_id_and_details() -> None:
    exc = GptQuantError("boom", details={"a": 1}, correlation_id="req-1")
    assert str(exc) == "[GPTQ-000] boom (correlation_id: req-1) | Details: a=1"


def test_explicit_error_code_overrides_instance_but_not_class() -> None:
    exc = ConfigurationError("missing env", error_code=error_codes.CONFIG_ENV_VAR_MISSING)
    assert exc.error_code == "GPTQ-105"
    assert ConfigurationError.error_code == "GPTQ-100"
    assert ConfigurationError("other").error_code == "GPTQ-100"


def test_details_default_is_not_shared_between_instances() -> None:
    a, b = DomainError("a"), DomainError("b")
    a.details["k"] = 1
    assert b.details == {}


def test_to_dict_round_trips_fields() -> None:
    exc = DatabaseError("db down", correlation_id="c-9")
    d = exc.to_dict()
    assert d["error_code"] == "GPTQ-401"
    assert d["message"] == "db down"
    assert d["correlation_id"] == "c-9"
    assert d["type"] == "DatabaseError"
    assert datetime.fromisoformat(d["timestamp"]) == exc.timestamp


def test_repr_names_the_class_and_fields() -> None:
    text = repr(CacheError("miss", key="k1"))
    assert text.startswith("CacheError(")
    assert "error_code='GPTQ-410'" in text
    assert "'key': 'k1'" in text


def test_database_error_truncates_query_and_records_cause() -> None:
    cause = TimeoutError("statement timeout")
    exc = DatabaseError(query="x" * 300, cause=cause)
    assert exc.message == "Database operation failed"
    assert len(exc.details["query"]) == 200
    assert exc.details["cause"] == "statement timeout"
    assert exc.details["cause_type"] == "TimeoutError"
    assert exc.__cause__ is cause


def test_infrastructure_error_without_cause_has_no_cause_details() -> None:
    exc = InfrastructureError("x")
    assert "cause" not in exc.details
    assert exc.__cause__ is None


def test_external_api_error_status_and_body() -> None:
    exc = ExternalAPIError("x", status_code=0, response_body="b" * 600)
    assert exc.details["status_code"] == 0
    assert len(exc.details["response_body"]) == 500
    empty = ExternalAPIError("x", response_body="")
    assert "response_body" not in empty.details
    assert "status_code" not in empty.details


def test_validation_error_field_and_falsy_value() -> None:
    exc = ValidationError("bad", field="price", value=0)
    assert exc.details == {"field": "price", "value": 0}
    assert ValidationError("bad", field="", value=None).details == {}


def test_domain_errors_record_numeric_zero_amounts() -> None:
    funds = InsufficientFundsError(required_amount=0.0, available_amount=0.0)
    assert funds.details == {"required_amount": 0.0, "available_amount": 0.0}
    risk = RiskLimitExceededError(limit_type="daily_loss", current_value=0.0, limit_value=1.0)
    assert risk.details == {"limit_type": "daily_loss", "current_value": 0.0, "limit_value": 1.0}


def test_order_rejected_error_details() -> None:
    exc = OrderRejectedError(
        broker_name="kiwoom", order_id="o-1", rejection_reason="limit", symbol="005930"
    )
    assert exc.details == {
        "order_id": "o-1",
        "rejection_reason": "limit",
        "symbol": "005930",
        "broker_name": "kiwoom",
    }


def test_errors_can_be_raised_and_caught_by_base_class() -> None:
    with pytest.raises(GptQuantError) as info:
        raise DatabaseError(message="canceling statement due to statement timeout")
    assert "statement timeout" in str(info.value)
    assert isinstance(info.value, InfrastructureError)


# --- error_codes ------------------------------------------------------------


def _code_constants() -> dict[str, str]:
    return {
        name: value
        for name, value in vars(error_codes).items()
        if name.isupper() and isinstance(value, str) and value.startswith("GPTQ-")
    }


def test_error_code_values_are_unique() -> None:
    codes = _code_constants()
    assert codes
    assert len(set(codes.values())) == len(codes)


def test_every_error_code_has_a_description() -> None:
    missing = [n for n, v in _code_constants().items() if v not in error_codes.ERROR_DESCRIPTIONS]
    assert missing == []


def test_get_error_description_known_and_unknown() -> None:
    assert error_codes.get_error_description("GPTQ-401") == "General database error"
    assert error_codes.get_error_description("GPTQ-999") == "Unknown error code: GPTQ-999"
    assert error_codes.get_error_description("") == "Unknown error code: "
