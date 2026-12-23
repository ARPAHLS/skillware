# SPDX-License-Identifier: MIT
# Copyright (c) 2026 ARPA Hellenic Logical Systems

"""Explorer / CSV export → canonical EVM transaction rows (#518)."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_DOWN
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

import requests

from skillware.core.base_skill import BaseSkill

HttpGetter = Callable[[str, Dict[str, Any], float], Mapping[str, Any]]

_DEFAULT_MAX_PAGES = 10
_HARD_MAX_PAGES = 10
_DEFAULT_PAGE_OFFSET = 1000
_HARD_PAGE_OFFSET = 1000
_DEFAULT_TIMEOUT_S = 15.0
_MIN_PAGE_INTERVAL_S = 0.2
_MAX_TOKEN_DECIMALS = 77

_MODE_TO_ACTION = {
    "txlist": "txlist",
    "tokentx": "tokentx",
    "internal": "txlistinternal",
}


class EvmExplorerExporterSkill(BaseSkill):
    """Normalize explorer API pages or CSV exports into canonical tx rows."""

    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        credential_fn: Optional[Callable[[str], Optional[str]]] = None,
        *,
        http_get: Optional[HttpGetter] = None,
        page_interval_s: float = _MIN_PAGE_INTERVAL_S,
    ):
        super().__init__(config=config, credential_fn=credential_fn)
        self._session = requests.Session()
        self._http_get = http_get or self._default_http_get
        self._page_interval_s = max(0.0, float(page_interval_s))
        self._bundle_dir = Path(os.path.dirname(__file__))

    @property
    def manifest(self) -> Dict[str, Any]:
        return self.load_manifest_from_dir(os.path.dirname(__file__))

    def execute(
        self,
        params: Optional[Dict[str, Any]] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        if params is not None and not isinstance(params, dict):
            return {"status": "error", "error": "params must be an object."}
        payload = dict(params or {})
        payload.update(kwargs)
        try:
            self.validate_params(payload)
        except Exception as exc:
            return {"status": "error", "error": str(exc)}

        action = str(payload.get("action") or "").strip().lower()
        if action == "fetch_address_txs":
            return self._fetch_address_txs(payload)
        if action == "parse_csv":
            return self._parse_csv(payload)
        return {
            "status": "error",
            "error": (
                f"Unsupported action {action!r}; " "use fetch_address_txs or parse_csv."
            ),
        }

    # --- fetch_address_txs -------------------------------------------------

    def _fetch_address_txs(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        chain = str(payload.get("chain") or "ethereum").strip().lower()
        address_raw = str(payload.get("address") or "").strip()
        mode = str(payload.get("mode") or "txlist").strip().lower()

        address = self._normalize_address(address_raw)
        if address is None:
            return {
                "status": "error",
                "error": f"Invalid EVM address: {address_raw!r}.",
            }

        if mode not in _MODE_TO_ACTION:
            return {
                "status": "error",
                "error": (f"Unknown mode {mode!r}. Use txlist, tokentx, or internal."),
            }

        explorers = self._load_explorers()
        chain_cfg = explorers.get(chain)
        if not isinstance(chain_cfg, Mapping):
            return {
                "status": "error",
                "error": (
                    f"Unsupported chain {chain!r} in v0.1 "
                    "(ethereum only; Base reserved for v0.2)."
                ),
                "chain": chain,
            }

        api_key_env = str(chain_cfg.get("api_key_env") or "ETHERSCAN_API_KEY")
        api_key = self.credential(api_key_env)
        if not api_key:
            return {
                "status": "missing_config",
                "error": f"{api_key_env} is required for fetch_address_txs.",
                "chain": chain,
            }

        max_pages = self._clamp_int(
            payload.get("max_pages"),
            default=_DEFAULT_MAX_PAGES,
            lo=1,
            hi=_HARD_MAX_PAGES,
        )
        page_offset = self._clamp_int(
            payload.get("page_offset"),
            default=_DEFAULT_PAGE_OFFSET,
            lo=1,
            hi=_HARD_PAGE_OFFSET,
        )

        api_url = str(chain_cfg.get("api_url") or "")
        native_symbol = str(chain_cfg.get("native_symbol") or "ETH")
        explorer_action = _MODE_TO_ACTION[mode]

        rows: List[Dict[str, Any]] = []
        truncated = False
        pages_fetched = 0
        page = 1

        while page <= max_pages:
            if pages_fetched > 0 and self._page_interval_s > 0:
                time.sleep(self._page_interval_s)

            params = {
                "module": "account",
                "action": explorer_action,
                "address": address,
                "startblock": 0,
                "endblock": 99999999,
                "page": page,
                "offset": page_offset,
                "sort": "asc",
                "apikey": api_key,
            }
            try:
                data = self._http_get(api_url, params, _DEFAULT_TIMEOUT_S)
            except Exception as exc:
                return {
                    "status": "error",
                    "error": self._safe_request_error(exc),
                    "chain": chain,
                    "pages_fetched": pages_fetched,
                    "truncated": truncated,
                }

            pages_fetched += 1
            status = str(data.get("status") or "")
            message = str(data.get("message") or "").lower()
            result = data.get("result")

            if status != "1":
                if "no transactions found" in message:
                    break
                # Etherscan sometimes returns result as a string error detail.
                detail = result if isinstance(result, str) else message
                detail = self._scrub_secrets(str(detail), api_key, address)
                return {
                    "status": "error",
                    "error": f"Explorer returned status={status!r}: {detail}",
                    "chain": chain,
                    "pages_fetched": pages_fetched,
                    "truncated": truncated,
                }

            if not isinstance(result, list):
                return {
                    "status": "error",
                    "error": "Explorer result was not a list.",
                    "chain": chain,
                    "pages_fetched": pages_fetched,
                    "truncated": truncated,
                }

            for raw in result:
                if not isinstance(raw, Mapping):
                    continue
                row = self._canonicalize_explorer_row(
                    raw,
                    wallet=address,
                    mode=mode,
                    native_symbol=native_symbol,
                )
                if row is not None:
                    rows.append(row)

            if len(result) < page_offset:
                break
            if page >= max_pages:
                truncated = True
                break
            page += 1

        return self._ok_export(
            rows=rows,
            truncated=truncated,
            pages_fetched=pages_fetched,
            chain=chain,
            address=address,
            mode=mode,
            source="explorer",
        )

    # --- parse_csv ---------------------------------------------------------

    def _parse_csv(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        path_raw = str(payload.get("path") or "").strip()
        if not path_raw:
            return {"status": "error", "error": "path is required for parse_csv."}

        path = Path(path_raw).expanduser()
        if not path.is_file():
            return {
                "status": "error",
                "error": f"CSV file not found: {path}",
            }

        address_raw = str(payload.get("address") or "").strip()
        wallet: Optional[str] = None
        if address_raw:
            wallet = self._normalize_address(address_raw)
            if wallet is None:
                return {
                    "status": "error",
                    "error": f"Invalid EVM address: {address_raw!r}.",
                }

        profile_name = (
            str(payload.get("mapping_profile") or "etherscan_csv").strip()
            or "etherscan_csv"
        )
        try:
            column_map = self._load_csv_profile(profile_name)
        except Exception as exc:
            return {"status": "error", "error": str(exc)}

        try:
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                if not reader.fieldnames:
                    return {
                        "status": "error",
                        "error": "CSV has no header row.",
                    }
                field_lookup = {
                    (name or "").strip().lower(): name for name in reader.fieldnames
                }
                rows: List[Dict[str, Any]] = []
                for record in reader:
                    if not isinstance(record, Mapping):
                        continue
                    row = self._canonicalize_csv_row(
                        record,
                        field_lookup=field_lookup,
                        column_map=column_map,
                        wallet=wallet,
                    )
                    if row is not None:
                        rows.append(row)
        except Exception as exc:
            return {"status": "error", "error": f"Failed to parse CSV: {exc}"}

        return self._ok_export(
            rows=rows,
            truncated=False,
            pages_fetched=0,
            chain=str(payload.get("chain") or "").strip().lower() or None,
            address=wallet,
            mode=None,
            source="csv",
            extra={"path": str(path.resolve()), "mapping_profile": profile_name},
        )

    # --- canonicalization --------------------------------------------------

    def _canonicalize_explorer_row(
        self,
        raw: Mapping[str, Any],
        *,
        wallet: str,
        mode: str,
        native_symbol: str,
    ) -> Optional[Dict[str, Any]]:
        tx_hash = str(raw.get("hash") or "").strip()
        if not tx_hash:
            return None
        from_addr = self._normalize_address(str(raw.get("from") or "")) or ""
        to_addr = self._normalize_address(str(raw.get("to") or "")) or ""

        if mode == "tokentx":
            decimals = self._safe_int(raw.get("tokenDecimal"), default=18)
            value = self._amount_from_raw(raw.get("value"), decimals=decimals)
            token = self._normalize_address(str(raw.get("contractAddress") or ""))
            if token is None:
                token = str(raw.get("tokenSymbol") or "").strip() or None
        else:
            value = self._amount_from_raw(raw.get("value"), decimals=18)
            token = native_symbol

        timestamp = self._timestamp_iso(raw.get("timeStamp") or raw.get("timestamp"))
        direction = self._direction(wallet, from_addr, to_addr)

        return {
            "hash": tx_hash,
            "from": from_addr,
            "to": to_addr,
            "value": value,
            "token": token,
            "timestamp": timestamp,
            "direction": direction,
        }

    def _canonicalize_csv_row(
        self,
        record: Mapping[str, Any],
        *,
        field_lookup: Mapping[str, str],
        column_map: Mapping[str, Sequence[str]],
        wallet: Optional[str],
    ) -> Optional[Dict[str, Any]]:
        tx_hash = self._csv_pick(record, field_lookup, column_map.get("hash", ()))
        if not tx_hash:
            return None

        from_raw = self._csv_pick(record, field_lookup, column_map.get("from", ()))
        to_raw = self._csv_pick(record, field_lookup, column_map.get("to", ()))
        from_addr = self._normalize_address(from_raw or "") or (from_raw or "")
        to_addr = self._normalize_address(to_raw or "") or (to_raw or "")

        value_in = self._csv_pick(record, field_lookup, column_map.get("value_in", ()))
        value_out = self._csv_pick(
            record, field_lookup, column_map.get("value_out", ())
        )
        value_raw = self._csv_pick(record, field_lookup, column_map.get("value", ()))

        if value_in and self._decimal_or_none(value_in) not in (None, Decimal("0")):
            value = self._format_decimal(
                self._decimal_or_none(value_in) or Decimal("0")
            )
        elif value_out and self._decimal_or_none(value_out) not in (
            None,
            Decimal("0"),
        ):
            value = self._format_decimal(
                self._decimal_or_none(value_out) or Decimal("0")
            )
        elif value_raw is not None and value_raw != "":
            # Token CSV may be already human-decimal; raw wei if huge int-like.
            as_dec = self._decimal_or_none(value_raw)
            if (
                as_dec is not None
                and as_dec == as_dec.to_integral_value()
                and as_dec >= (Decimal(10) ** 15)
            ):
                decimals = self._safe_int(
                    self._csv_pick(
                        record, field_lookup, column_map.get("token_decimal", ())
                    ),
                    default=18,
                )
                value = self._amount_from_raw(str(int(as_dec)), decimals=decimals)
            else:
                value = self._format_decimal(as_dec) if as_dec is not None else "0"
        else:
            value = "0"

        token = self._csv_pick(record, field_lookup, column_map.get("token", ()))
        if token:
            normalized_token = self._normalize_address(token)
            token = normalized_token if normalized_token else token.strip()
        else:
            token = None

        timestamp = self._timestamp_iso(
            self._csv_pick(record, field_lookup, column_map.get("timestamp", ()))
        )

        direction_hint = self._csv_pick(
            record, field_lookup, column_map.get("direction_hint", ())
        )
        if direction_hint:
            direction = str(direction_hint).strip().lower()
            if direction not in {"in", "out", "self", "unknown"}:
                direction = "unknown"
        elif wallet:
            direction = self._direction(wallet, from_addr, to_addr)
        else:
            # Infer from Value_IN / Value_OUT when wallet omitted.
            if value_in and self._decimal_or_none(value_in) not in (
                None,
                Decimal("0"),
            ):
                direction = "in"
            elif value_out and self._decimal_or_none(value_out) not in (
                None,
                Decimal("0"),
            ):
                direction = "out"
            else:
                direction = "unknown"

        return {
            "hash": tx_hash.strip(),
            "from": from_addr,
            "to": to_addr,
            "value": value,
            "token": token,
            "timestamp": timestamp,
            "direction": direction,
        }

    # --- helpers -----------------------------------------------------------

    def _ok_export(
        self,
        *,
        rows: List[Dict[str, Any]],
        truncated: bool,
        pages_fetched: int,
        chain: Optional[str],
        address: Optional[str],
        mode: Optional[str],
        source: str,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        report: Dict[str, Any] = {
            "status": "ok",
            "rows": rows,
            "row_count": len(rows),
            "truncated": bool(truncated),
            "pages_fetched": int(pages_fetched),
            "source": source,
        }
        if chain:
            report["chain"] = chain
        if address:
            report["address"] = address
        if mode:
            report["mode"] = mode
        if extra:
            report.update(extra)
        return self._attach_provenance(report)

    def _load_explorers(self) -> Dict[str, Any]:
        path = self._bundle_dir / "kb" / "explorers" / "etherscan.json"
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict):
            raise ValueError("Invalid explorers kb file.")
        return data

    def _load_csv_profile(self, profile_name: str) -> Dict[str, Sequence[str]]:
        path = self._bundle_dir / "kb" / "explorers" / "etherscan_csv.json"
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        profiles = data.get("profiles") if isinstance(data, dict) else None
        if not isinstance(profiles, dict) or profile_name not in profiles:
            raise ValueError(f"Unknown mapping_profile {profile_name!r}.")
        profile = profiles[profile_name]
        if not isinstance(profile, dict):
            raise ValueError(f"Invalid mapping_profile {profile_name!r}.")
        return {
            key: tuple(value)
            for key, value in profile.items()
            if isinstance(value, list)
        }

    def _default_http_get(
        self, url: str, params: Dict[str, Any], timeout_s: float
    ) -> Mapping[str, Any]:
        response = self._session.get(url, params=params, timeout=timeout_s)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError("Explorer response was not a JSON object.")
        return payload

    @staticmethod
    def _safe_request_error(exc: Exception) -> str:
        """Describe a transport failure without the request URL (it carries apikey)."""
        if isinstance(exc, requests.HTTPError) and exc.response is not None:
            reason = exc.response.reason or ""
            return f"Explorer request failed: HTTP {exc.response.status_code} {reason}".rstrip()
        if isinstance(exc, requests.Timeout):
            return "Explorer request failed: timeout"
        if isinstance(exc, requests.ConnectionError):
            return "Explorer request failed: connection error"
        if isinstance(exc, requests.RequestException):
            return f"Explorer request failed: {type(exc).__name__}"
        return f"Explorer request failed: {type(exc).__name__}"

    @staticmethod
    def _scrub_secrets(text: str, *secrets: str) -> str:
        for secret in secrets:
            if secret:
                text = text.replace(secret, "[redacted]")
                text = text.replace(secret.lower(), "[redacted]")
        return text

    def _skill_version(self) -> str:
        try:
            return str(self.manifest.get("version") or "0.0.0")
        except Exception:
            return "0.0.0"

    @staticmethod
    def _canonical_report_json(report: Dict[str, Any]) -> str:
        return json.dumps(
            report, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )

    def _attach_provenance(self, report: Dict[str, Any]) -> Dict[str, Any]:
        body = {key: value for key, value in report.items() if key != "provenance"}
        digest = hashlib.sha256(
            self._canonical_report_json(body).encode("utf-8")
        ).hexdigest()
        report["provenance"] = {
            "report_hash": digest,
            "generator": (
                f"skillware/data_engineering/evm_explorer_exporter "
                f"v{self._skill_version()}"
            ),
        }
        return report

    @classmethod
    def verify_report_hash(cls, report: Dict[str, Any]) -> bool:
        provenance = report.get("provenance") or {}
        expected = provenance.get("report_hash")
        if not expected:
            return False
        body = {key: value for key, value in report.items() if key != "provenance"}
        actual = hashlib.sha256(
            cls._canonical_report_json(body).encode("utf-8")
        ).hexdigest()
        return actual == expected

    @staticmethod
    def _normalize_address(raw: str) -> Optional[str]:
        text = (raw or "").strip()
        if not text:
            return None
        if not text.startswith(("0x", "0X")) or len(text) != 42:
            return None
        try:
            int(text[2:], 16)
        except ValueError:
            return None
        return text.lower()

    @staticmethod
    def _direction(wallet: str, from_addr: str, to_addr: str) -> str:
        wallet_l = wallet.lower()
        from_l = (from_addr or "").lower()
        to_l = (to_addr or "").lower()
        if from_l == wallet_l and to_l == wallet_l:
            return "self"
        if from_l == wallet_l:
            return "out"
        if to_l == wallet_l:
            return "in"
        return "unknown"

    @staticmethod
    def _safe_int(raw: Any, *, default: int) -> int:
        try:
            if raw is None or raw == "":
                return default
            return int(raw)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _clamp_int(raw: Any, *, default: int, lo: int, hi: int) -> int:
        try:
            if raw is None or raw == "":
                value = default
            else:
                value = int(raw)
        except (TypeError, ValueError):
            value = default
        return max(lo, min(hi, value))

    @staticmethod
    def _decimal_or_none(raw: Any) -> Optional[Decimal]:
        if raw is None or raw == "":
            return None
        try:
            value = Decimal(str(raw).replace(",", "").strip())
        except (InvalidOperation, ValueError):
            return None
        return value if value.is_finite() else None

    @staticmethod
    def _format_decimal(value: Decimal) -> str:
        if not value.is_finite():
            return "0"
        try:
            quantized = value.quantize(
                Decimal("0.000000000000000001"), rounding=ROUND_DOWN
            )
        except InvalidOperation:
            return "0"
        text = format(quantized, "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return text or "0"

    def _amount_from_raw(self, raw: Any, *, decimals: int) -> str:
        try:
            amount = Decimal(str(raw or "0"))
        except (InvalidOperation, ValueError):
            return "0"
        if not amount.is_finite():
            return "0"
        decimals = max(0, min(_MAX_TOKEN_DECIMALS, decimals))
        scale = Decimal(10) ** decimals
        try:
            return self._format_decimal(amount / scale)
        except (InvalidOperation, ZeroDivisionError):
            return "0"

    @staticmethod
    def _timestamp_iso(raw: Any) -> Optional[str]:
        if raw is None or raw == "":
            return None
        text = str(raw).strip()
        # Unix seconds
        if text.isdigit():
            try:
                ts = int(text)
                return (
                    datetime.fromtimestamp(ts, tz=timezone.utc)
                    .replace(microsecond=0)
                    .isoformat()
                    .replace("+00:00", "Z")
                )
            except (OSError, OverflowError, ValueError):
                return None
        # Already ISO-ish
        try:
            cleaned = text.replace("Z", "+00:00")
            dt = datetime.fromisoformat(cleaned)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return (
                dt.astimezone(timezone.utc)
                .replace(microsecond=0)
                .isoformat()
                .replace("+00:00", "Z")
            )
        except ValueError:
            return text

    @staticmethod
    def _csv_pick(
        record: Mapping[str, Any],
        field_lookup: Mapping[str, str],
        aliases: Sequence[str],
    ) -> Optional[str]:
        for alias in aliases:
            key = field_lookup.get(alias.lower())
            if key is None:
                continue
            value = record.get(key)
            if value is None:
                continue
            text = str(value).strip()
            if text != "":
                return text
        return None
