"""Persistence layer supporting both Amazon DynamoDB and local JSON sample mode.

Domain model (no new paid DynamoDB tables required):
  Account (person) -> multiple Fields -> multiple Crop Plantings -> multiple Alerts

Key layout in AWS mode (USE_SAMPLE_DATA=false):
- FarmersTable (PK farmerId):
  - Legacy flat farmer records: farmerId = "<id>" (no recordType)
  - Account records:            farmerId = "acct_<accountId>" (recordType="account")
  - Email uniqueness index:     farmerId = "email_<sha256_32>" (recordType="email_index")
  - Field records:              farmerId = "fld_<accountId>__<fieldId>" (recordType="field")
  - Crop planting records:      farmerId = "plt_<accountId>__<plantingId>" (recordType="planting")
- FeedbackTokensTable (PK token, TTL expiresAt):
  - One-time feedback tokens:   token = "<random>"
  - Auth session records:       token = "sess_<sha256_40>" (recordType="session")
- AlertsTable (PK farmerId, SK date):
  - Alert history records:      farmerId = "<accountId or legacyFarmerId>", date = "<date>[#<plantingId>][#SIM]"
  - System flags:               farmerId = "__SYSTEM__", date = "SIMULATION_FLAG" | "LAST_CHECK"
  - Isolated demo flag:         farmerId = "__DEMO__",   date = "DEMO_SIMULATION"

In local mode (USE_SAMPLE_DATA=true):
- Persists to LOCAL_STATE_PATH or /tmp/kisanone_local_state.json
- Cleanly migrates any pre-existing legacy state file on read.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.auth import email_lookup_key, hash_session_token, normalize_email


SYSTEM_PK = "__SYSTEM__"
SIMULATION_SK = "SIMULATION_FLAG"
LAST_CHECK_SK = "LAST_CHECK"
DEMO_PK = "__DEMO__"
DEMO_SIM_SK = "DEMO_SIMULATION"

INTERNAL_PREFIXES = ("acct_", "email_", "fld_", "plt_")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _to_decimal(val: Any) -> Any:
    if isinstance(val, bool) or val is None:
        return val
    if isinstance(val, float):
        return Decimal(str(round(val, 6)))
    if isinstance(val, dict):
        return {k: _to_decimal(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_to_decimal(v) for v in val]
    return val


def _normalize_item(obj: Any) -> Any:
    """Recursively convert DynamoDB Decimal values to int/float for JSON serialization."""
    if isinstance(obj, Decimal):
        return int(obj) if obj == obj.to_integral_value() else float(obj)
    if isinstance(obj, dict):
        return {k: _normalize_item(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_normalize_item(v) for v in obj]
    return obj


def _is_legacy_farmer_item(item: Dict[str, Any]) -> bool:
    fid = str(item.get("farmerId", ""))
    rtype = item.get("recordType")
    if rtype in ("account", "email_index", "field", "planting"):
        return False
    return not fid.startswith(INTERNAL_PREFIXES)


def _strip_sensitive_account(account: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not account:
        return None
    copy = dict(account)
    copy.pop("passwordHash", None)
    copy.pop("farmerId", None)
    copy.pop("recordType", None)
    return copy


def default_seed_feedback() -> List[Dict[str, Any]]:
    """Clearly labelled sample farmer feedback reports for local demo mode."""
    return [
        {
            "farmerId": "demo-ramesh",
            "date": "2026-12-18",
            "village": "Phulpur, Prayagraj",
            "crop": "potato",
            "riskLabel": "Severe",
            "answer": "yes",
            "submittedAt": "2026-12-19T02:30:00+00:00",
            "isDemo": True,
        },
        {
            "farmerId": "demo-sunita",
            "date": "2026-12-18",
            "village": "Soraon, Prayagraj",
            "crop": "mustard",
            "riskLabel": "Watch",
            "answer": "no",
            "submittedAt": "2026-12-19T03:00:00+00:00",
            "isDemo": True,
        },
    ]


def default_seed_farmers() -> List[Dict[str, Any]]:
    """Pre-seeded legacy demo farmers around Prayagraj for backward compatibility."""
    now = _utc_now_iso()
    return [
        {
            "farmerId": "demo-ramesh",
            "farmerName": "Ramesh Kumar",
            "farmerNameHi": "रमेश कुमार",
            "farmSize": "2 bigha",
            "farmSizeHi": "2 बीघा",
            "isDemo": True,
            "village": "Phulpur, Prayagraj",
            "lat": 25.55,
            "lng": 82.09,
            "crop": "potato",
            "stage": "seedling",
            "email": "ramesh.demo@example.com",
            "language": "hi",
            "createdAt": now,
            "demo_fixture": "frost_night",
        },
        {
            "farmerId": "demo-sunita",
            "farmerName": "Sunita Devi",
            "farmerNameHi": "सुनीता देवी",
            "farmSize": "1.5 bigha",
            "farmSizeHi": "1.5 बीघा",
            "isDemo": True,
            "village": "Soraon, Prayagraj",
            "lat": 25.60,
            "lng": 81.86,
            "crop": "mustard",
            "stage": "flowering",
            "email": "sunita.demo@example.com",
            "language": "hi",
            "createdAt": now,
            "demo_fixture": "cloudy_windy_cold",
        },
        {
            "farmerId": "demo-mahesh",
            "farmerName": "Mahesh Yadav",
            "farmerNameHi": "महेश यादव",
            "farmSize": "3 bigha",
            "farmSizeHi": "3 बीघा",
            "isDemo": True,
            "village": "Karchhana, Prayagraj",
            "lat": 25.29,
            "lng": 81.91,
            "crop": "vegetables",
            "stage": "seedling",
            "email": "mahesh.demo@example.com",
            "language": "en",
            "createdAt": now,
            "demo_fixture": "mild_night",
        },
    ]


class LocalJsonStore:
    """File-backed store for local runs (no AWS credentials required).

    Starts completely empty by default — no synthetic/demo farmers or fake feedback.
    """

    def __init__(self, path: Optional[str] = None, seed: bool = False) -> None:
        if path:
            self.path = Path(path)
        else:
            env_path = os.environ.get("LOCAL_STATE_PATH")
            if env_path:
                self.path = Path(env_path)
            else:
                self.path = Path(tempfile.gettempdir()) / "kisanone_local_state.json"
        self.seed = seed
        self._ensure_initialized()

    def _ensure_initialized(self) -> None:
        if self.path.exists():
            return
        initial = {
            "farmers": default_seed_farmers() if self.seed else [],
            "accounts": [],
            "fields": [],
            "plantings": [],
            "sessions": {},
            "alerts": [],
            "feedback": default_seed_feedback() if self.seed else [],
            "feedbackTokens": {},
            "simulation": {"active": False, "updatedAt": _utc_now_iso()},
            "demoSimulation": {"active": False, "updatedAt": _utc_now_iso()},
            "lastCheckedAt": None,
        }
        self._write(initial)

    def _read(self) -> Dict[str, Any]:
        with self.path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        seed_by_id = {f["farmerId"]: f for f in default_seed_farmers()}
        for f in data.get("farmers", []):
            seed_item = seed_by_id.get(f.get("farmerId"))
            if seed_item and not f.get("farmerName"):
                for key in ("farmerName", "farmerNameHi", "farmSize", "farmSizeHi", "isDemo"):
                    f.setdefault(key, seed_item[key])
        if "feedback" not in data:
            data["feedback"] = default_seed_feedback() if self.seed else []
        data.setdefault("accounts", [])
        data.setdefault("fields", [])
        data.setdefault("plantings", [])
        data.setdefault("sessions", {})
        data.setdefault("feedbackTokens", {})
        data.setdefault("demoSimulation", {"active": False, "updatedAt": _utc_now_iso()})
        data.setdefault("lastCheckedAt", None)
        return data

    def _write(self, data: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)

    # ------------------------------------------------------------------
    # Legacy farmers CRUD (preserved for backward compatibility)
    # ------------------------------------------------------------------
    def list_farmers(self) -> List[Dict[str, Any]]:
        return [f for f in self._read().get("farmers", []) if _is_legacy_farmer_item(f)]

    def create_farmer(self, farmer: Dict[str, Any]) -> Dict[str, Any]:
        data = self._read()
        item = dict(farmer)
        item.setdefault("farmerId", str(uuid.uuid4())[:8])
        item.setdefault("createdAt", _utc_now_iso())
        data.setdefault("farmers", []).append(item)
        self._write(data)
        return item

    def delete_farmer(self, farmer_id: str) -> Optional[Dict[str, Any]]:
        data = self._read()
        farmers = data.get("farmers", [])
        removed = None
        remaining = []
        for f in farmers:
            if f.get("farmerId") == farmer_id:
                removed = f
            else:
                remaining.append(f)
        if removed is None:
            return None
        data["farmers"] = remaining
        self._write(data)
        return removed

    # ------------------------------------------------------------------
    # Accounts (Farmer = person)
    # ------------------------------------------------------------------
    def get_account_by_email(self, email: str, include_secret: bool = False) -> Optional[Dict[str, Any]]:
        norm = normalize_email(email)
        for acc in self._read().get("accounts", []):
            if normalize_email(acc.get("email", "")) == norm:
                return dict(acc) if include_secret else _strip_sensitive_account(acc)
        return None

    def get_account_by_id(self, account_id: str, include_secret: bool = False) -> Optional[Dict[str, Any]]:
        for acc in self._read().get("accounts", []):
            if acc.get("accountId") == account_id:
                return dict(acc) if include_secret else _strip_sensitive_account(acc)
        return None

    def create_account(self, account: Dict[str, Any]) -> Dict[str, Any]:
        data = self._read()
        norm_email = normalize_email(account.get("email", ""))
        for existing in data.get("accounts", []):
            if normalize_email(existing.get("email", "")) == norm_email:
                raise ValueError("An account with this email already exists.")
        item = dict(account)
        item.setdefault("accountId", uuid.uuid4().hex[:12])
        item["email"] = norm_email
        item["createdAt"] = _utc_now_iso()
        item["updatedAt"] = item["createdAt"]
        data.setdefault("accounts", []).append(item)
        self._write(data)
        return _strip_sensitive_account(item) or {}

    def update_account(self, account_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        data = self._read()
        for idx, acc in enumerate(data.get("accounts", [])):
            if acc.get("accountId") == account_id:
                updated = dict(acc)
                for key in ("fullName", "state", "city", "village", "preferredLanguage", "alertPreferences", "subscriptionArn"):
                    if key in updates:
                        updated[key] = updates[key]
                updated["updatedAt"] = _utc_now_iso()
                data["accounts"][idx] = updated
                self._write(data)
                return _strip_sensitive_account(updated)
        return None

    def delete_account(self, account_id: str) -> bool:
        data = self._read()
        before = len(data.get("accounts", []))
        data["accounts"] = [a for a in data.get("accounts", []) if a.get("accountId") != account_id]
        if len(data["accounts"]) == before:
            return False
        data["fields"] = [f for f in data.get("fields", []) if f.get("accountId") != account_id]
        data["plantings"] = [p for p in data.get("plantings", []) if p.get("accountId") != account_id]
        data["alerts"] = [a for a in data.get("alerts", []) if a.get("accountId") != account_id and a.get("farmerId") != account_id]
        data["sessions"] = {k: v for k, v in data.get("sessions", {}).items() if v.get("accountId") != account_id}
        self._write(data)
        return True

    # ------------------------------------------------------------------
    # Sessions (opaque hashed tokens)
    # ------------------------------------------------------------------
    def create_session(self, raw_token: str, account_id: str, expires_at: int) -> None:
        data = self._read()
        sess_key = hash_session_token(raw_token)
        data.setdefault("sessions", {})[sess_key] = {
            "token": sess_key,
            "accountId": account_id,
            "expiresAt": int(expires_at),
            "createdAt": _utc_now_iso(),
        }
        self._write(data)

    def get_session(self, raw_token: str) -> Optional[Dict[str, Any]]:
        if not raw_token:
            return None
        sess_key = hash_session_token(raw_token)
        rec = self._read().get("sessions", {}).get(sess_key)
        if not rec:
            return None
        if int(rec.get("expiresAt", 0)) < int(time.time()):
            self.delete_session(raw_token)
            return None
        return dict(rec)

    def delete_session(self, raw_token: str) -> None:
        if not raw_token:
            return
        data = self._read()
        sess_key = hash_session_token(raw_token)
        if sess_key in data.get("sessions", {}):
            del data["sessions"][sess_key]
            self._write(data)

    # ------------------------------------------------------------------
    # Fields (owned by one account)
    # ------------------------------------------------------------------
    def list_fields_for_account(self, account_id: str) -> List[Dict[str, Any]]:
        items = [f for f in self._read().get("fields", []) if f.get("accountId") == account_id]
        items.sort(key=lambda x: x.get("createdAt", ""))
        return items

    def get_field(self, account_id: str, field_id: str) -> Optional[Dict[str, Any]]:
        for f in self._read().get("fields", []):
            if f.get("accountId") == account_id and f.get("fieldId") == field_id:
                return dict(f)
        return None

    def create_field(self, field: Dict[str, Any]) -> Dict[str, Any]:
        data = self._read()
        item = dict(field)
        item.setdefault("fieldId", uuid.uuid4().hex[:10])
        item.setdefault("createdAt", _utc_now_iso())
        item["updatedAt"] = item["createdAt"]
        data.setdefault("fields", []).append(item)
        self._write(data)
        return item

    def update_field(self, account_id: str, field_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        data = self._read()
        for idx, f in enumerate(data.get("fields", [])):
            if f.get("accountId") == account_id and f.get("fieldId") == field_id:
                updated = dict(f)
                for key in (
                    "name", "state", "district", "village", "locality",
                    "lat", "lng", "boundary", "areaSqm", "areaAcres",
                    "areaHectares", "manualAreaAcres", "areaSource", "boundaryIsEstimate",
                ):
                    if key in updates:
                        updated[key] = updates[key]
                updated["updatedAt"] = _utc_now_iso()
                data["fields"][idx] = updated
                self._write(data)
                return updated
        return None

    def delete_field(self, account_id: str, field_id: str) -> Optional[Dict[str, Any]]:
        data = self._read()
        removed = None
        remaining = []
        for f in data.get("fields", []):
            if f.get("accountId") == account_id and f.get("fieldId") == field_id:
                removed = f
            else:
                remaining.append(f)
        if removed is None:
            return None
        data["fields"] = remaining
        data["plantings"] = [
            p for p in data.get("plantings", [])
            if not (p.get("accountId") == account_id and p.get("fieldId") == field_id)
        ]
        self._write(data)
        return removed

    # ------------------------------------------------------------------
    # Crop Plantings (multiple per field, across seasons)
    # ------------------------------------------------------------------
    def list_plantings_for_account(self, account_id: str) -> List[Dict[str, Any]]:
        items = [p for p in self._read().get("plantings", []) if p.get("accountId") == account_id]
        items.sort(key=lambda x: x.get("createdAt", ""))
        return items

    def list_plantings_for_field(self, account_id: str, field_id: str) -> List[Dict[str, Any]]:
        items = [
            p for p in self._read().get("plantings", [])
            if p.get("accountId") == account_id and p.get("fieldId") == field_id
        ]
        items.sort(key=lambda x: x.get("createdAt", ""))
        return items

    def list_all_active_plantings(self) -> List[Dict[str, Any]]:
        return [p for p in self._read().get("plantings", []) if p.get("status", "active") == "active"]

    def get_planting(self, account_id: str, planting_id: str) -> Optional[Dict[str, Any]]:
        for p in self._read().get("plantings", []):
            if p.get("accountId") == account_id and p.get("plantingId") == planting_id:
                return dict(p)
        return None

    def create_planting(self, planting: Dict[str, Any]) -> Dict[str, Any]:
        data = self._read()
        item = dict(planting)
        item.setdefault("plantingId", uuid.uuid4().hex[:10])
        item.setdefault("status", "active")
        item.setdefault("createdAt", _utc_now_iso())
        item["updatedAt"] = item["createdAt"]
        data.setdefault("plantings", []).append(item)
        self._write(data)
        return item

    def update_planting(self, account_id: str, planting_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        data = self._read()
        for idx, p in enumerate(data.get("plantings", [])):
            if p.get("accountId") == account_id and p.get("plantingId") == planting_id:
                updated = dict(p)
                for key in ("crop", "customCropName", "isCustom", "stage", "stageDisplay", "season", "variety", "sowingDate", "expectedHarvestDate", "areaOccupied", "status", "harvestedAt", "notes"):
                    if key in updates:
                        updated[key] = updates[key]
                updated["updatedAt"] = _utc_now_iso()
                data["plantings"][idx] = updated
                self._write(data)
                return updated
        return None

    def delete_planting(self, account_id: str, planting_id: str) -> Optional[Dict[str, Any]]:
        data = self._read()
        removed = None
        remaining = []
        for p in data.get("plantings", []):
            if p.get("accountId") == account_id and p.get("plantingId") == planting_id:
                removed = p
            else:
                remaining.append(p)
        if removed is None:
            return None
        data["plantings"] = remaining
        self._write(data)
        return removed

    # ------------------------------------------------------------------
    # Alerts (with optional accountId, fieldId, plantingId, read state)
    # ------------------------------------------------------------------
    def get_alert(self, farmer_id: str, alert_date: str) -> Optional[Dict[str, Any]]:
        for a in self._read().get("alerts", []):
            if a.get("farmerId") == farmer_id and a.get("date") == alert_date:
                return a
        return None

    def put_alert(self, alert: Dict[str, Any]) -> Dict[str, Any]:
        data = self._read()
        alerts = [
            a for a in data.get("alerts", [])
            if not (a.get("farmerId") == alert["farmerId"] and a.get("date") == alert["date"])
        ]
        item = dict(alert)
        item.setdefault("sentAt", _utc_now_iso())
        item.setdefault("read", False)
        alerts.append(item)
        data["alerts"] = alerts
        self._write(data)
        return item

    def list_alerts(self) -> List[Dict[str, Any]]:
        alerts = [
            a for a in self._read().get("alerts", [])
            if a.get("farmerId") not in (SYSTEM_PK, DEMO_PK)
        ]
        alerts.sort(key=lambda a: a.get("sentAt", ""), reverse=True)
        return alerts

    def list_alerts_for_account(self, account_id: str) -> List[Dict[str, Any]]:
        alerts = [
            a for a in self._read().get("alerts", [])
            if a.get("accountId") == account_id or a.get("farmerId") == account_id
        ]
        alerts.sort(key=lambda a: a.get("sentAt", ""), reverse=True)
        return alerts

    def mark_alert_read(self, account_id: str, alert_date: str) -> bool:
        data = self._read()
        for a in data.get("alerts", []):
            if (a.get("accountId") == account_id or a.get("farmerId") == account_id) and a.get("date") == alert_date:
                a["read"] = True
                self._write(data)
                return True
        return False

    # ------------------------------------------------------------------
    # Simulation flags (legacy system + isolated demo mode)
    # ------------------------------------------------------------------
    def set_simulation_flag(self, active: bool) -> Dict[str, Any]:
        data = self._read()
        flag = {"active": bool(active), "updatedAt": _utc_now_iso()}
        data["simulation"] = flag
        self._write(data)
        return flag

    def get_simulation_flag(self) -> bool:
        return bool(self._read().get("simulation", {}).get("active", False))

    def set_demo_simulation(self, active: bool) -> Dict[str, Any]:
        data = self._read()
        flag = {"active": bool(active), "updatedAt": _utc_now_iso()}
        data["demoSimulation"] = flag
        self._write(data)
        return flag

    def get_demo_simulation(self) -> bool:
        return bool(self._read().get("demoSimulation", {}).get("active", False))

    def set_last_checked_at(self, iso_ts: Optional[str] = None) -> str:
        data = self._read()
        ts = iso_ts or _utc_now_iso()
        data["lastCheckedAt"] = ts
        self._write(data)
        return ts

    def get_last_checked_at(self) -> Optional[str]:
        return self._read().get("lastCheckedAt")

    # ------------------------------------------------------------------
    # Feedback tokens & reports
    # ------------------------------------------------------------------
    def put_feedback_token(self, token_record: Dict[str, Any]) -> Dict[str, Any]:
        data = self._read()
        tokens = data.setdefault("feedbackTokens", {})
        item = dict(token_record)
        tokens[item["token"]] = item
        self._write(data)
        return item

    def get_feedback_token(self, token: str) -> Optional[Dict[str, Any]]:
        return self._read().get("feedbackTokens", {}).get(token)

    def mark_feedback_token_used(self, token: str) -> None:
        data = self._read()
        rec = data.setdefault("feedbackTokens", {}).get(token)
        if rec:
            rec["used"] = True
            rec["usedAt"] = _utc_now_iso()
            self._write(data)

    def put_feedback(self, record: Dict[str, Any]) -> Dict[str, Any]:
        data = self._read()
        items = [
            x for x in data.get("feedback", [])
            if not (x.get("farmerId") == record["farmerId"] and x.get("date") == record["date"])
        ]
        item = dict(record)
        item.setdefault("submittedAt", _utc_now_iso())
        items.append(item)
        data["feedback"] = items
        self._write(data)
        return item

    def list_feedback(self) -> List[Dict[str, Any]]:
        items = list(self._read().get("feedback", []))
        items.sort(key=lambda x: x.get("submittedAt", ""), reverse=True)
        return items


class DynamoDBStore:
    """DynamoDB-backed store for AWS Lambda deployment (zero new tables)."""

    def __init__(
        self,
        farmers_table_name: Optional[str] = None,
        alerts_table_name: Optional[str] = None,
        feedback_table_name: Optional[str] = None,
        feedback_tokens_table_name: Optional[str] = None,
        dynamodb_resource: Any = None,
    ) -> None:
        if dynamodb_resource is None:
            import boto3
            dynamodb_resource = boto3.resource("dynamodb")

        f_name = farmers_table_name or os.environ["FARMERS_TABLE"]
        a_name = alerts_table_name or os.environ["ALERTS_TABLE"]
        fb_name = feedback_table_name or os.environ.get("FEEDBACK_TABLE", "")
        tok_name = feedback_tokens_table_name or os.environ.get("FEEDBACK_TOKENS_TABLE", "")
        self.farmers_table = dynamodb_resource.Table(f_name)
        self.alerts_table = dynamodb_resource.Table(a_name)
        self.feedback_table = dynamodb_resource.Table(fb_name) if fb_name else None
        self.feedback_tokens_table = dynamodb_resource.Table(tok_name) if tok_name else None

    # ------------------------------------------------------------------
    # Legacy farmers CRUD
    # ------------------------------------------------------------------
    def list_farmers(self) -> List[Dict[str, Any]]:
        resp = self.farmers_table.scan()
        items = [_normalize_item(item) for item in resp.get("Items", [])]
        return [item for item in items if _is_legacy_farmer_item(item)]

    def create_farmer(self, farmer: Dict[str, Any]) -> Dict[str, Any]:
        item = dict(farmer)
        item.setdefault("farmerId", str(uuid.uuid4())[:8])
        item.setdefault("createdAt", _utc_now_iso())
        ddb_item = dict(item)
        ddb_item["lat"] = _to_decimal(item["lat"])
        ddb_item["lng"] = _to_decimal(item["lng"])
        self.farmers_table.put_item(Item=ddb_item)
        return item

    def delete_farmer(self, farmer_id: str) -> Optional[Dict[str, Any]]:
        resp = self.farmers_table.delete_item(
            Key={"farmerId": farmer_id},
            ReturnValues="ALL_OLD",
        )
        old = resp.get("Attributes")
        return _normalize_item(old) if old else None

    # ------------------------------------------------------------------
    # Accounts (stored in FarmersTable under farmerId = "acct_<accountId>")
    # ------------------------------------------------------------------
    def get_account_by_email(self, email: str, include_secret: bool = False) -> Optional[Dict[str, Any]]:
        idx_key = email_lookup_key(email)
        resp = self.farmers_table.get_item(Key={"farmerId": idx_key})
        idx_item = resp.get("Item")
        if not idx_item:
            return None
        return self.get_account_by_id(idx_item["accountId"], include_secret=include_secret)

    def get_account_by_id(self, account_id: str, include_secret: bool = False) -> Optional[Dict[str, Any]]:
        resp = self.farmers_table.get_item(Key={"farmerId": f"acct_{account_id}"})
        item = _normalize_item(resp.get("Item")) if resp.get("Item") else None
        if not item:
            return None
        return item if include_secret else _strip_sensitive_account(item)

    def create_account(self, account: Dict[str, Any]) -> Dict[str, Any]:
        norm_email = normalize_email(account.get("email", ""))
        idx_key = email_lookup_key(norm_email)
        if self.get_account_by_email(norm_email):
            raise ValueError("An account with this email already exists.")
        account_id = account.get("accountId") or uuid.uuid4().hex[:12]
        now = _utc_now_iso()
        item = dict(account)
        item.update({
            "farmerId": f"acct_{account_id}",
            "recordType": "account",
            "accountId": account_id,
            "email": norm_email,
            "createdAt": now,
            "updatedAt": now,
        })
        self.farmers_table.put_item(
            Item={
                "farmerId": idx_key,
                "recordType": "email_index",
                "accountId": account_id,
            },
            ConditionExpression="attribute_not_exists(farmerId)",
        )
        self.farmers_table.put_item(Item=_to_decimal(item))
        return _strip_sensitive_account(item) or {}

    def update_account(self, account_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        existing = self.get_account_by_id(account_id, include_secret=True)
        if not existing:
            return None
        for key in ("fullName", "state", "city", "village", "preferredLanguage", "alertPreferences", "subscriptionArn"):
            if key in updates:
                existing[key] = updates[key]
        existing["updatedAt"] = _utc_now_iso()
        self.farmers_table.put_item(Item=_to_decimal(existing))
        return _strip_sensitive_account(existing)

    def delete_account(self, account_id: str) -> bool:
        existing = self.get_account_by_id(account_id, include_secret=True)
        if not existing:
            return False
        for p in self.list_plantings_for_account(account_id):
            self.farmers_table.delete_item(Key={"farmerId": f"plt_{account_id}__{p['plantingId']}"})
        for f in self.list_fields_for_account(account_id):
            self.farmers_table.delete_item(Key={"farmerId": f"fld_{account_id}__{f['fieldId']}"})
        if existing.get("email"):
            self.farmers_table.delete_item(Key={"farmerId": email_lookup_key(existing["email"])})
        self.farmers_table.delete_item(Key={"farmerId": f"acct_{account_id}"})
        return True

    # ------------------------------------------------------------------
    # Sessions (stored in TTL-enabled FeedbackTokensTable)
    # ------------------------------------------------------------------
    def create_session(self, raw_token: str, account_id: str, expires_at: int) -> None:
        if not self.feedback_tokens_table:
            return
        sess_key = hash_session_token(raw_token)
        self.feedback_tokens_table.put_item(Item={
            "token": sess_key,
            "recordType": "session",
            "accountId": account_id,
            "expiresAt": int(expires_at),
            "createdAt": _utc_now_iso(),
        })

    def get_session(self, raw_token: str) -> Optional[Dict[str, Any]]:
        if not raw_token or not self.feedback_tokens_table:
            return None
        sess_key = hash_session_token(raw_token)
        resp = self.feedback_tokens_table.get_item(Key={"token": sess_key})
        item = _normalize_item(resp.get("Item")) if resp.get("Item") else None
        if not item or item.get("recordType") != "session":
            return None
        if int(item.get("expiresAt", 0)) < int(time.time()):
            self.delete_session(raw_token)
            return None
        return item

    def delete_session(self, raw_token: str) -> None:
        if not raw_token or not self.feedback_tokens_table:
            return
        self.feedback_tokens_table.delete_item(Key={"token": hash_session_token(raw_token)})

    # ------------------------------------------------------------------
    # Fields (farmerId = "fld_<accountId>__<fieldId>")
    # ------------------------------------------------------------------
    def list_fields_for_account(self, account_id: str) -> List[Dict[str, Any]]:
        resp = self.farmers_table.scan()
        items = [
            _normalize_item(i) for i in resp.get("Items", [])
            if i.get("recordType") == "field" and i.get("accountId") == account_id
        ]
        items.sort(key=lambda x: x.get("createdAt", ""))
        return items

    def get_field(self, account_id: str, field_id: str) -> Optional[Dict[str, Any]]:
        resp = self.farmers_table.get_item(Key={"farmerId": f"fld_{account_id}__{field_id}"})
        item = _normalize_item(resp.get("Item")) if resp.get("Item") else None
        if not item or item.get("accountId") != account_id:
            return None
        return item

    def create_field(self, field: Dict[str, Any]) -> Dict[str, Any]:
        account_id = field["accountId"]
        field_id = field.get("fieldId") or uuid.uuid4().hex[:10]
        now = _utc_now_iso()
        item = dict(field)
        item.update({
            "farmerId": f"fld_{account_id}__{field_id}",
            "recordType": "field",
            "fieldId": field_id,
            "createdAt": now,
            "updatedAt": now,
        })
        self.farmers_table.put_item(Item=_to_decimal(item))
        return item

    def update_field(self, account_id: str, field_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        existing = self.get_field(account_id, field_id)
        if not existing:
            return None
        for key in (
            "name", "state", "district", "village", "locality",
            "lat", "lng", "boundary", "areaSqm", "areaAcres",
            "areaHectares", "manualAreaAcres", "areaSource", "boundaryIsEstimate",
        ):
            if key in updates:
                existing[key] = updates[key]
        existing["updatedAt"] = _utc_now_iso()
        self.farmers_table.put_item(Item=_to_decimal(existing))
        return existing

    def delete_field(self, account_id: str, field_id: str) -> Optional[Dict[str, Any]]:
        existing = self.get_field(account_id, field_id)
        if not existing:
            return None
        for p in self.list_plantings_for_field(account_id, field_id):
            self.farmers_table.delete_item(Key={"farmerId": f"plt_{account_id}__{p['plantingId']}"})
        self.farmers_table.delete_item(Key={"farmerId": f"fld_{account_id}__{field_id}"})
        return existing

    # ------------------------------------------------------------------
    # Crop Plantings (farmerId = "plt_<accountId>__<plantingId>")
    # ------------------------------------------------------------------
    def list_plantings_for_account(self, account_id: str) -> List[Dict[str, Any]]:
        resp = self.farmers_table.scan()
        items = [
            _normalize_item(i) for i in resp.get("Items", [])
            if i.get("recordType") == "planting" and i.get("accountId") == account_id
        ]
        items.sort(key=lambda x: x.get("createdAt", ""))
        return items

    def list_plantings_for_field(self, account_id: str, field_id: str) -> List[Dict[str, Any]]:
        return [p for p in self.list_plantings_for_account(account_id) if p.get("fieldId") == field_id]

    def list_all_active_plantings(self) -> List[Dict[str, Any]]:
        resp = self.farmers_table.scan()
        return [
            _normalize_item(i) for i in resp.get("Items", [])
            if i.get("recordType") == "planting" and i.get("status", "active") == "active"
        ]

    def get_planting(self, account_id: str, planting_id: str) -> Optional[Dict[str, Any]]:
        resp = self.farmers_table.get_item(Key={"farmerId": f"plt_{account_id}__{planting_id}"})
        item = _normalize_item(resp.get("Item")) if resp.get("Item") else None
        if not item or item.get("accountId") != account_id:
            return None
        return item

    def create_planting(self, planting: Dict[str, Any]) -> Dict[str, Any]:
        account_id = planting["accountId"]
        planting_id = planting.get("plantingId") or uuid.uuid4().hex[:10]
        now = _utc_now_iso()
        item = dict(planting)
        item.update({
            "farmerId": f"plt_{account_id}__{planting_id}",
            "recordType": "planting",
            "plantingId": planting_id,
            "status": item.get("status", "active"),
            "createdAt": now,
            "updatedAt": now,
        })
        self.farmers_table.put_item(Item=_to_decimal(item))
        return item

    def update_planting(self, account_id: str, planting_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        existing = self.get_planting(account_id, planting_id)
        if not existing:
            return None
        for key in ("crop", "customCropName", "isCustom", "stage", "stageDisplay", "season", "variety", "sowingDate", "expectedHarvestDate", "areaOccupied", "status", "harvestedAt", "notes"):
            if key in updates:
                existing[key] = updates[key]
        existing["updatedAt"] = _utc_now_iso()
        self.farmers_table.put_item(Item=_to_decimal(existing))
        return existing

    def delete_planting(self, account_id: str, planting_id: str) -> Optional[Dict[str, Any]]:
        existing = self.get_planting(account_id, planting_id)
        if not existing:
            return None
        self.farmers_table.delete_item(Key={"farmerId": f"plt_{account_id}__{planting_id}"})
        return existing

    # ------------------------------------------------------------------
    # Alerts
    # ------------------------------------------------------------------
    def get_alert(self, farmer_id: str, alert_date: str) -> Optional[Dict[str, Any]]:
        resp = self.alerts_table.get_item(
            Key={"farmerId": farmer_id, "date": alert_date},
        )
        item = resp.get("Item")
        return _normalize_item(item) if item else None

    def put_alert(self, alert: Dict[str, Any]) -> Dict[str, Any]:
        item = dict(alert)
        item.setdefault("sentAt", _utc_now_iso())
        item.setdefault("read", False)
        ddb_item = dict(item)
        if "score" in ddb_item and ddb_item["score"] is not None:
            ddb_item["score"] = int(ddb_item["score"])
        self.alerts_table.put_item(Item=ddb_item)
        return item

    def list_alerts(self) -> List[Dict[str, Any]]:
        resp = self.alerts_table.scan()
        items = [
            _normalize_item(i) for i in resp.get("Items", [])
            if i.get("farmerId") not in (SYSTEM_PK, DEMO_PK)
        ]
        items.sort(key=lambda a: a.get("sentAt", ""), reverse=True)
        return items

    def list_alerts_for_account(self, account_id: str) -> List[Dict[str, Any]]:
        resp = self.alerts_table.scan()
        items = [
            _normalize_item(i) for i in resp.get("Items", [])
            if i.get("accountId") == account_id or i.get("farmerId") == account_id
        ]
        items.sort(key=lambda a: a.get("sentAt", ""), reverse=True)
        return items

    def mark_alert_read(self, account_id: str, alert_date: str) -> bool:
        existing = self.get_alert(account_id, alert_date)
        if not existing:
            return False
        existing["read"] = True
        self.alerts_table.put_item(Item=existing)
        return True

    # ------------------------------------------------------------------
    # Simulation flags
    # ------------------------------------------------------------------
    def set_simulation_flag(self, active: bool) -> Dict[str, Any]:
        flag = {
            "farmerId": SYSTEM_PK,
            "date": SIMULATION_SK,
            "active": bool(active),
            "updatedAt": _utc_now_iso(),
        }
        self.alerts_table.put_item(Item=flag)
        return {"active": bool(active), "updatedAt": flag["updatedAt"]}

    def get_simulation_flag(self) -> bool:
        resp = self.alerts_table.get_item(
            Key={"farmerId": SYSTEM_PK, "date": SIMULATION_SK},
        )
        item = resp.get("Item")
        return bool(item.get("active", False)) if item else False

    def set_demo_simulation(self, active: bool) -> Dict[str, Any]:
        flag = {
            "farmerId": DEMO_PK,
            "date": DEMO_SIM_SK,
            "active": bool(active),
            "updatedAt": _utc_now_iso(),
        }
        self.alerts_table.put_item(Item=flag)
        return {"active": bool(active), "updatedAt": flag["updatedAt"]}

    def get_demo_simulation(self) -> bool:
        resp = self.alerts_table.get_item(
            Key={"farmerId": DEMO_PK, "date": DEMO_SIM_SK},
        )
        item = resp.get("Item")
        return bool(item.get("active", False)) if item else False

    def set_last_checked_at(self, iso_ts: Optional[str] = None) -> str:
        ts = iso_ts or _utc_now_iso()
        self.alerts_table.put_item(Item={
            "farmerId": SYSTEM_PK,
            "date": LAST_CHECK_SK,
            "lastCheckedAt": ts,
        })
        return ts

    def get_last_checked_at(self) -> Optional[str]:
        resp = self.alerts_table.get_item(
            Key={"farmerId": SYSTEM_PK, "date": LAST_CHECK_SK},
        )
        item = resp.get("Item")
        return item.get("lastCheckedAt") if item else None

    # ------------------------------------------------------------------
    # Feedback tokens & reports
    # ------------------------------------------------------------------
    def put_feedback_token(self, token_record: Dict[str, Any]) -> Dict[str, Any]:
        if not self.feedback_tokens_table:
            return token_record
        item = dict(token_record)
        self.feedback_tokens_table.put_item(Item=item)
        return item

    def get_feedback_token(self, token: str) -> Optional[Dict[str, Any]]:
        if not self.feedback_tokens_table:
            return None
        resp = self.feedback_tokens_table.get_item(Key={"token": token})
        item = _normalize_item(resp.get("Item")) if resp.get("Item") else None
        return item

    def mark_feedback_token_used(self, token: str) -> None:
        if not self.feedback_tokens_table:
            return
        self.feedback_tokens_table.update_item(
            Key={"token": token},
            UpdateExpression="SET #u = :t, usedAt = :ts",
            ExpressionAttributeNames={"#u": "used"},
            ExpressionAttributeValues={":t": True, ":ts": _utc_now_iso()},
        )

    def put_feedback(self, record: Dict[str, Any]) -> Dict[str, Any]:
        if not self.feedback_table:
            return record
        item = dict(record)
        item.setdefault("submittedAt", _utc_now_iso())
        self.feedback_table.put_item(Item=item)
        return item

    def list_feedback(self) -> List[Dict[str, Any]]:
        if not self.feedback_table:
            return []
        resp = self.feedback_table.scan()
        items = [_normalize_item(i) for i in resp.get("Items", [])]
        items.sort(key=lambda x: x.get("submittedAt", ""), reverse=True)
        return items


def is_sample_data_mode() -> bool:
    return os.environ.get("USE_SAMPLE_DATA", "false").strip().lower() in ("1", "true", "yes")


def is_local_store_mode() -> bool:
    flag = os.environ.get("USE_LOCAL_STORE", "").strip().lower()
    if flag in ("1", "true", "yes"):
        return True
    if flag in ("0", "false", "no"):
        return False
    return is_sample_data_mode() or not os.environ.get("FARMERS_TABLE", "").strip()


def get_store() -> Any:
    """Factory returning LocalJsonStore locally/sample mode, or DynamoDBStore on AWS.

    Storage selection is decoupled from live weather fetching so local runs can
    persist farmer accounts in LocalJsonStore while fetching real Open-Meteo forecasts.
    """
    if is_local_store_mode():
        return LocalJsonStore()
    return DynamoDBStore()
