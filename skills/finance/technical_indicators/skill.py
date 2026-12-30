# SPDX-License-Identifier: MIT

"""Effect for finance/technical_indicators."""

from __future__ import annotations

import importlib.util
import os
import sys
from typing import Any, Dict, List, Mapping, Optional

from skillware.core.base_skill import BaseSkill, SkillwareParamValidationError

_PKG_NAME = "skills_finance_technical_indicators"


def _load_local_submodule(name: str):
    if _PKG_NAME not in sys.modules:
        pkg_spec = importlib.util.spec_from_loader(
            _PKG_NAME, loader=None, is_package=True
        )
        if pkg_spec is None:
            raise ImportError(f"Cannot create package spec for {_PKG_NAME}")
        pkg_mod = importlib.util.module_from_spec(pkg_spec)
        pkg_mod.__path__ = [os.path.dirname(os.path.abspath(__file__))]
        sys.modules[_PKG_NAME] = pkg_mod

    mod_name = f"{_PKG_NAME}.{name}"
    if mod_name in sys.modules:
        return sys.modules[mod_name]

    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), f"{name}.py")
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load {name}.py from {path}")
    mod = importlib.util.module_from_spec(spec)
    mod.__package__ = _PKG_NAME
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


try:
    from . import analysis, indicators, normalizer, resample
except ImportError:  # pragma: no cover - loader executes skill.py without a package
    try:
        from skills.finance.technical_indicators import (
            analysis,
            indicators,
            normalizer,
            resample,
        )
    except ImportError:
        normalizer = _load_local_submodule("normalizer")
        indicators = _load_local_submodule("indicators")
        resample = _load_local_submodule("resample")
        analysis = _load_local_submodule("analysis")

_DEFAULT_ANALYZE_INDICATORS = (
    "rsi",
    "macd",
    "bollinger",
    "atr",
    "adx",
    "obv",
    "sma",
    "ema",
)


class TechnicalIndicatorsSkill(BaseSkill):
    """Deterministic, offline, asset-agnostic technical analysis skill."""

    @property
    def manifest(self) -> Dict[str, Any]:
        return self.load_manifest_from_dir(os.path.dirname(__file__))

    def execute(
        self,
        params: Optional[Dict[str, Any]] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        if params is not None and not isinstance(params, Mapping):
            return self._error(
                "invalid_params",
                f"Parameters must be a JSON object, got {type(params).__name__}.",
            )

        payload = dict(params or {})
        payload.update(kwargs)

        try:
            self.validate_params(payload)
        except SkillwareParamValidationError as exc:
            raw_sym = payload.get("symbol")
            return self._error(
                "invalid_params",
                str(exc),
                symbol=raw_sym if isinstance(raw_sym, str) else None,
            )

        action = str(payload.get("action") or "analyze").strip().lower()
        symbol = payload.get("symbol")
        price_field = str(payload.get("price_field") or "close").strip().lower()
        strict = bool(payload.get("strict", False))
        interval = payload.get("interval")
        max_candles = payload.get("max_candles", normalizer.MAX_CANDLES_LIMIT)
        precision = payload.get("precision", indicators.DEFAULT_PRECISION)
        series_tail = payload.get("series_tail", 0)

        if (
            isinstance(precision, bool)
            or not isinstance(precision, int)
            or not (1 <= precision <= 12)
        ):
            return self._error(
                "invalid_params",
                "precision must be an integer between 1 and 12.",
                symbol=symbol,
            )

        if (
            isinstance(series_tail, bool)
            or not isinstance(series_tail, int)
            or series_tail < 0
            or series_tail > indicators.MAX_SERIES_TAIL
        ):
            return self._error(
                "invalid_params",
                f"series_tail must be an integer between 0 and {indicators.MAX_SERIES_TAIL}.",
                symbol=symbol,
            )

        try:
            series = normalizer.normalize_candles(
                candles=payload.get("candles"),
                closes=payload.get("closes"),
                csv_text=payload.get("csv"),
                price_field=price_field,
                strict=strict,
                interval=interval,
                max_candles=max_candles,
            )
            resample_tf = payload.get("resample")
            if resample_tf:
                series = resample.resample_series(series, str(resample_tf))
        except normalizer.NormalizationError as exc:
            return self._error(exc.error_code, exc.message, symbol=symbol)

        if action == "validate_input":
            return {
                "status": "ok",
                "symbol": symbol,
                "interval": series.interval,
                "candles_used": len(series.candles),
                "input_report": series.input_report,
                "as_of": series.as_of,
                "last_close": str(series.last_close),
                "warnings": list(series.warnings),
                "disclaimer": normalizer.DISCLAIMER,
            }

        if action not in ("compute", "analyze"):
            return self._error(
                "unsupported_action",
                f"Unsupported action {action!r}. Supported: analyze, compute, validate_input.",
                symbol=symbol,
            )

        raw_indicators = payload.get("indicators")
        if not raw_indicators:
            requested: List[str] = (
                list(_DEFAULT_ANALYZE_INDICATORS)
                if action == "analyze"
                else list(indicators.ALL_INDICATORS)
            )
        elif raw_indicators == ["all"]:
            requested = list(indicators.ALL_INDICATORS)
        else:
            requested = [str(item).strip().lower() for item in raw_indicators]

        ind_params = payload.get("params") or {}
        if not isinstance(ind_params, dict):
            return self._error(
                "invalid_params",
                "params must be an object.",
                symbol=symbol,
            )

        try:
            computed, insufficient, ind_warnings = indicators.compute_indicators(
                series,
                requested,
                ind_params,
                precision=precision,
                series_tail=series_tail,
            )
        except ValueError as exc:
            return self._error("invalid_params", str(exc), symbol=symbol)

        all_warnings = list(series.warnings) + ind_warnings
        computed_usable = any(
            not (isinstance(v, dict) and v.get("status") == "not_available")
            for v in computed.values()
        )
        if not computed_usable and insufficient:
            return {
                "status": "error",
                "error_code": "insufficient_for_any_indicator",
                "error": (
                    f"Only {len(series.candles)} candle(s) available; insufficient "
                    "for any requested indicator."
                ),
                "symbol": symbol,
                "interval": series.interval,
                "candles_used": len(series.candles),
                "input_report": series.input_report,
                "as_of": series.as_of,
                "last_close": str(series.last_close),
                "indicators": computed,
                "insufficient_data": insufficient,
                "warnings": all_warnings,
                "disclaimer": normalizer.DISCLAIMER,
            }

        status = "partial" if insufficient else "ok"
        response: Dict[str, Any] = {
            "status": status,
            "symbol": symbol,
            "interval": series.interval,
            "candles_used": len(series.candles),
            "input_report": series.input_report,
            "as_of": series.as_of,
            "last_close": str(series.last_close),
            "indicators": computed,
            "insufficient_data": insufficient,
            "warnings": all_warnings,
            "disclaimer": normalizer.DISCLAIMER,
        }

        if action == "analyze":
            try:
                readings, summary_analysis = analysis.build_readings_and_analysis(
                    series, computed, ind_params
                )
            except ValueError as exc:
                return self._error("invalid_params", str(exc), symbol=symbol)
            response["readings"] = readings
            response["analysis"] = summary_analysis

        return response

    @staticmethod
    def _error(
        error_code: str,
        message: str,
        *,
        symbol: Optional[str] = None,
    ) -> Dict[str, Any]:
        return {
            "status": "error",
            "error_code": error_code,
            "error": message,
            "symbol": symbol,
            "disclaimer": normalizer.DISCLAIMER,
        }
