"""Settings, read from environment variables and an optional YAML file.

Environment variables (all optional):

=====================  =========================================================
LB_CONFIG              YAML file with ``api_keys`` and optional ``roles``
LB_ERP_URL             SQLAlchemy URL of the ERP (default: bundled SQLite file)
LB_PAYROLL_DIR         folder holding PAYROLL.DAT and PAYROLL.CPY
LB_SHIPTRACK_URL       SOAP endpoint; unset = start the simulator in-process
LB_SHIPTRACK_USER      SOAP AuthHeader user
LB_SHIPTRACK_PASSWORD  SOAP AuthHeader password
LB_ROLE / LB_USER      identity for stdio sessions (default analyst / local-user)
LB_MAX_ROWS            row cap for erp_query (default 200)
LB_QUERY_TIMEOUT       seconds before a SQL statement is cancelled (default 5)
LB_ALLOWED_ORIGINS     comma-separated browser origins allowed on HTTP
LB_LOG_FILE            also append one JSON line per request to this file
=====================  =========================================================
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from legacy_bridge.legacy_data import LEGACY_DIR
from legacy_bridge.protocol.session import Principal
from legacy_bridge.security.rbac import DEFAULT_POLICIES, Policy


@dataclass
class Settings:
    erp_url: str = f"sqlite:///{LEGACY_DIR / 'erp' / 'erp.db'}"
    payroll_dir: Path = LEGACY_DIR / "mainframe"
    shipments_path: Path = LEGACY_DIR / "soap_mock" / "shipments.json"
    shiptrack_url: str | None = None
    shiptrack_user: str = "MCPBRIDGE"
    shiptrack_password: str = "change-me-2003"
    stdio_principal: Principal = field(default_factory=lambda: Principal("local-user", "analyst"))
    api_keys: dict[str, Principal] = field(default_factory=dict)
    policy: Policy = field(default_factory=lambda: Policy(dict(DEFAULT_POLICIES)))
    max_rows: int = 200
    query_timeout_s: float = 5.0
    allowed_origins: set[str] = field(default_factory=set)
    log_file: Path | None = None

    @classmethod
    def load(cls, env: dict[str, str] | None = None) -> Settings:
        env = dict(os.environ if env is None else env)
        s = cls()
        s.erp_url = env.get("LB_ERP_URL", s.erp_url)
        if "LB_PAYROLL_DIR" in env:
            s.payroll_dir = Path(env["LB_PAYROLL_DIR"])
        if "LB_SHIPMENTS_PATH" in env:
            s.shipments_path = Path(env["LB_SHIPMENTS_PATH"])
        s.shiptrack_url = env.get("LB_SHIPTRACK_URL") or None
        s.shiptrack_user = env.get("LB_SHIPTRACK_USER", s.shiptrack_user)
        s.shiptrack_password = env.get("LB_SHIPTRACK_PASSWORD", s.shiptrack_password)
        s.stdio_principal = Principal(
            env.get("LB_USER", "local-user"), env.get("LB_ROLE", "analyst")
        )
        s.max_rows = int(env.get("LB_MAX_ROWS", s.max_rows))
        s.query_timeout_s = float(env.get("LB_QUERY_TIMEOUT", s.query_timeout_s))
        s.allowed_origins = {
            o.strip() for o in env.get("LB_ALLOWED_ORIGINS", "").split(",") if o.strip()
        }
        if env.get("LB_LOG_FILE"):
            s.log_file = Path(env["LB_LOG_FILE"])
        if env.get("LB_CONFIG"):
            s.apply_yaml(yaml.safe_load(Path(env["LB_CONFIG"]).read_text()) or {})
        return s

    def apply_yaml(self, raw: dict[str, Any]) -> None:
        if "roles" in raw:
            self.policy = Policy.from_config(raw["roles"])
        for entry in raw.get("api_keys", []):
            digest = entry["sha256"].lower()
            if len(digest) != 64:
                raise ValueError(
                    f"api_keys[{entry.get('name')}].sha256 must be a SHA-256 hex digest"
                )
            self.api_keys[digest] = Principal(entry["name"], entry["role"])
