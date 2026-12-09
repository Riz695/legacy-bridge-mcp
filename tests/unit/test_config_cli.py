import pytest

from legacy_bridge.__main__ import main
from legacy_bridge.config import Settings
from legacy_bridge.protocol.session import Principal
from legacy_bridge.security.auth import hash_key


def test_settings_from_env_and_yaml(tmp_path):
    cfg = tmp_path / "c.yaml"
    cfg.write_text(
        f"api_keys:\n  - name: ann\n    role: analyst\n    sha256: {hash_key('k')}\n"
        "roles:\n  ops:\n    tools: [erp_low_stock]\n    tables: [item_mst]\n"
    )
    s = Settings.load(
        {
            "LB_CONFIG": str(cfg),
            "LB_ROLE": "finance",
            "LB_USER": "fred",
            "LB_MAX_ROWS": "10",
            "LB_ALLOWED_ORIGINS": "http://a, http://b",
            "LB_SHIPTRACK_URL": "http://x/svc",
        }
    )
    assert s.api_keys == {hash_key("k"): Principal("ann", "analyst")}
    assert s.policy.tables_for(Principal("o", "ops")) == {"ITEM_MST"}
    assert s.stdio_principal == Principal("fred", "finance")
    assert s.max_rows == 10
    assert s.allowed_origins == {"http://a", "http://b"}
    assert s.shiptrack_url == "http://x/svc"


def test_bad_hash_in_yaml_is_rejected(tmp_path):
    cfg = tmp_path / "c.yaml"
    cfg.write_text("api_keys:\n  - name: x\n    role: admin\n    sha256: abc\n")
    with pytest.raises(ValueError, match="SHA-256"):
        Settings.load({"LB_CONFIG": str(cfg)})


def test_cli_hash_key(capsys):
    main(["hash-key", "secret"])
    assert capsys.readouterr().out.strip() == hash_key("secret")


def test_cli_new_key_prints_key_and_matching_hash(capsys):
    main(["new-key"])
    lines = dict(line.split(":", 1) for line in capsys.readouterr().out.strip().splitlines())
    assert hash_key(lines["key"].strip()) == lines["sha256"].strip()


def test_cli_seed(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LB_PAYROLL_DIR", str(tmp_path / "mf"))
    monkeypatch.setenv("LB_SHIPMENTS_PATH", str(tmp_path / "ship.json"))
    main(["seed", "--erp-url", f"sqlite:///{tmp_path / 'e.db'}"])
    assert (tmp_path / "mf" / "PAYROLL.DAT").exists()
    assert (tmp_path / "ship.json").exists()
    assert "Seeded" in capsys.readouterr().out


def test_cli_http_without_keys_exits(tmp_path, monkeypatch, sqlite_url, legacy_dir):
    monkeypatch.setenv("LB_ERP_URL", sqlite_url)
    monkeypatch.setenv("LB_PAYROLL_DIR", str(legacy_dir / "mainframe"))
    monkeypatch.setenv("LB_SHIPMENTS_PATH", str(legacy_dir / "soap_mock" / "shipments.json"))
    monkeypatch.delenv("LB_CONFIG", raising=False)
    with pytest.raises(SystemExit, match="API keys"):
        main(["serve", "--transport", "http"])
