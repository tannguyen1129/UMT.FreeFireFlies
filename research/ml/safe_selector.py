"""Pure, explainable safe-hybrid forecast selector."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any


EXPLANATIONS_VI = {
    "unavailable_invalid_horizon": "Không thể dự báo vì horizon không thuộc 1, 2 hoặc 3 giờ.",
    "unavailable_origin_pm25": "Không thể dự báo vì PM2.5 tại thời điểm gốc bị thiếu hoặc không hợp lệ.",
    "unavailable_persistence": "Không thể dự báo vì baseline persistence không hợp lệ.",
    "baseline_required_h1": "Chọn persistence vì M5.3 chưa chứng minh lợi ích ổn định ở horizon 1 giờ.",
    "baseline_dynamic_unavailable": "Chọn persistence vì mô hình dynamic hoặc đầu vào của nó không khả dụng.",
    "unavailable_selector_manifest": "Không thể dự báo vì manifest selector hoặc ngưỡng Q95 không hợp lệ.",
    "baseline_high_origin_pm25": "Chọn persistence vì PM2.5 hiện tại ở vùng guardrail từ 35 µg/m³.",
    "baseline_correction_out_of_range": "Chọn persistence vì correction của dynamic vượt phạm vi lịch sử Q95.",
    "dynamic_within_guardrails": "Chọn residual dynamic ST-GNN vì mọi guardrail đều đạt.",
}


def valid_number(value: float | None, *, nonnegative: bool = False) -> bool:
    return (
        value is not None
        and math.isfinite(value)
        and (not nonnegative or value >= 0)
    )


def select_forecast(
    *,
    horizon_hours: int,
    origin_timestamp: datetime,
    origin_observed_at: datetime | None,
    origin_pm25: float | None,
    persistence_prediction: float | None,
    dynamic_prediction: float | None,
    dynamic_available: bool,
    selector_manifest_valid: bool,
    correction_q95: float | None,
    provenance: dict[str, Any],
) -> dict[str, Any]:
    secondary_flags: list[str] = []
    if valid_number(origin_pm25) and origin_pm25 >= 35:
        secondary_flags.append("high_origin_pm25")
    if not dynamic_available or not valid_number(dynamic_prediction, nonnegative=True):
        secondary_flags.append("dynamic_unavailable")

    if horizon_hours not in (1, 2, 3):
        reason, model, prediction = "unavailable_invalid_horizon", None, None
    elif (
        not valid_number(origin_pm25, nonnegative=True)
        or origin_observed_at is None
        or origin_observed_at != origin_timestamp
    ):
        reason, model, prediction = "unavailable_origin_pm25", None, None
    elif not valid_number(persistence_prediction, nonnegative=True):
        reason, model, prediction = "unavailable_persistence", None, None
    elif horizon_hours == 1:
        reason, model, prediction = (
            "baseline_required_h1",
            "persistence",
            persistence_prediction,
        )
    elif "dynamic_unavailable" in secondary_flags:
        reason, model, prediction = (
            "baseline_dynamic_unavailable",
            "persistence",
            persistence_prediction,
        )
    elif (
        not selector_manifest_valid
        or not valid_number(correction_q95, nonnegative=True)
    ):
        reason, model, prediction = "unavailable_selector_manifest", None, None
    elif origin_pm25 >= 35:
        reason, model, prediction = (
            "baseline_high_origin_pm25",
            "persistence",
            persistence_prediction,
        )
    elif abs(dynamic_prediction - persistence_prediction) > correction_q95:
        reason, model, prediction = (
            "baseline_correction_out_of_range",
            "persistence",
            persistence_prediction,
        )
        secondary_flags.append("correction_out_of_range")
    else:
        reason, model, prediction = (
            "dynamic_within_guardrails",
            "residual-dynamic-stgnn",
            dynamic_prediction,
        )

    correction = (
        abs(dynamic_prediction - persistence_prediction)
        if valid_number(dynamic_prediction) and valid_number(persistence_prediction)
        else None
    )
    primary_flag = reason.removeprefix("baseline_").removeprefix("unavailable_")
    secondary_flags = [flag for flag in secondary_flags if flag != primary_flag]
    return {
        "prediction": prediction,
        "selected_model": model,
        "primary_reason": reason,
        "explanation_vi": EXPLANATIONS_VI[reason],
        "secondary_flags": sorted(set(secondary_flags)),
        "decision_values": {
            "horizon_hours": horizon_hours,
            "origin_pm25": origin_pm25,
            "persistence_prediction": persistence_prediction,
            "dynamic_prediction": dynamic_prediction,
            "absolute_correction": correction,
            "correction_q95": correction_q95,
        },
        "forecast_origin": origin_timestamp.isoformat(),
        "provenance": provenance,
    }
