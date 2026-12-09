"""The fake legacy data must be deterministic so demos and docs stay reproducible."""

from sqlalchemy import create_engine, text

from legacy_bridge.legacy_data import seed_erp


def counts(url):
    engine = create_engine(url)
    with engine.connect() as c:
        return {
            t: c.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar()
            for t in ("CUST_MST", "ITEM_MST", "ORD_HDR", "ORD_DTL", "AR_INV")
        }


def test_seed_is_deterministic(tmp_path):
    a, b = tmp_path / "a.db", tmp_path / "b.db"
    seed_erp(f"sqlite:///{a}")
    seed_erp(f"sqlite:///{b}")
    assert counts(f"sqlite:///{a}") == counts(f"sqlite:///{b}")
    assert a.read_bytes() == b.read_bytes()


def test_seed_has_realistic_volume_and_legacy_formats(tmp_path):
    url = f"sqlite:///{tmp_path / 'e.db'}"
    seed_erp(url)
    n = counts(url)
    assert n["CUST_MST"] == 60
    assert n["ITEM_MST"] == 40
    assert n["ORD_HDR"] >= 400
    assert n["AR_INV"] > 100
    with create_engine(url).connect() as c:
        dt = c.execute(text("SELECT MIN(ORD_DT), MAX(ORD_DT) FROM ORD_HDR")).one()
        assert 20250101 <= dt[0] and dt[1] <= 20261130  # integer YYYYMMDD dates
        overdue = c.execute(
            text("SELECT COUNT(*) FROM AR_INV WHERE INV_STAT = 'O' AND DUE_DT < 20261101")
        ).scalar()
        assert overdue > 0
        low = c.execute(text("SELECT COUNT(*) FROM ITEM_MST WHERE QTY_OH < RORD_PT")).scalar()
        assert low > 0


def test_reseed_replaces_existing_data(tmp_path):
    url = f"sqlite:///{tmp_path / 'e.db'}"
    seed_erp(url)
    seed_erp(url)
    assert counts(url)["CUST_MST"] == 60
