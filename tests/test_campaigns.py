import pytest
from sqlalchemy import select

from app.campaigns.demo import DEMO_BRIEF
from app.campaigns.service import FactsLockedError
from app.models import Campaign, Event


def brief(**changes):
    data = dict(DEMO_BRIEF)
    data.update(changes)
    return {k: v for k, v in data.items() if v is not ...}


def test_demo_campaign_is_created_and_locked(client):
    resp = client.post("/api/campaigns", json=brief())
    assert resp.status_code == 201, resp.text
    c = resp.json()
    assert c["status"] == "submitted" and c["locked"] is True and c["version"] == 1
    f = c["facts"]
    assert f["canonical"]["original_price"] == "50"
    assert f["canonical"]["sale_price"] == "35"
    assert f["formatted"]["discount"] == "30%" and f["formatted"]["sale_price"] == "$35"
    assert f["formatted"]["dates"] == "8–10 January 2027"
    assert "30% off Summer dresses" in f["approved_claims"]
    assert f["integrity_ok"] is True and len(f["sha256"]) == 64
    assert c["video_format"] == "9:16" and c["duration_seconds"] == 15
    assert client.get(f"/api/campaigns/{c['id']}").json()["id"] == c["id"]
    assert any(x["id"] == c["id"] for x in client.get("/api/campaigns").json())


def test_sale_price_is_computed_when_omitted(client):
    c = client.post("/api/campaigns", json=brief(sale_price=...)).json()
    assert c["facts"]["canonical"]["sale_price"] == "35.00"
    assert c["facts"]["formatted"]["sale_price"] == "$35"


def test_cent_precision_pricing(client):
    ok = client.post("/api/campaigns", json=brief(original_price="19.99", discount_percent="15",
                                                  sale_price="16.99"))  # fmt: skip
    assert ok.status_code == 201
    bad = client.post("/api/campaigns", json=brief(original_price="19.99", discount_percent="15",
                                                   sale_price="17.00"))  # fmt: skip
    assert bad.status_code == 422 and "expected 16.99" in bad.text


@pytest.mark.parametrize(
    ("changes", "needle"),
    [
        ({"sale_price": "30"}, "inconsistent"),
        ({"discount_percent": "100"}, "less than 100"),
        ({"discount_percent": "0"}, "greater than 0"),
        ({"discount_percent": "-5"}, "greater than 0"),
        ({"discount_percent": "30.123"}, "decimal places"),
        ({"original_price": "50.001"}, "decimal places"),
        ({"discount_percent": ..., "original_price": "50", "sale_price": "35"}, "requires"),
        ({"end_date": "2027-01-07"}, "end_date"),
        ({"end_date": "2027-06-30"}, "at most 90 days"),
        ({"video_format": "1:1"}, "video_format"),
        ({"duration_seconds": 25}, "duration_seconds"),
        ({"creative_style": "anime"}, "creative_style"),
        ({"currency": "BTC"}, "currency"),
        ({"website": "macnyfashion.com"}, "synthetic domain"),
        ({"call_to_action": "Free delivery this Friday"}, "free_offer"),
        ({"call_to_action": "Hurry, last chance"}, "false_urgency"),
        ({"call_to_action": "Shop this Monday"}, "weekday_outside_campaign_dates"),
        ({"call_to_action": "Everything 30% off"}, "unsupported claims"),
        ({"additional_claims": ["Guaranteed perfect fit"]}, "guarantee"),
        ({"brand_colors": ["red"]}, "brand_colors"),
        ({"unexpected": "field"}, "unexpected"),
    ],
)
def test_invalid_campaigns_are_rejected(client, changes, needle):
    resp = client.post("/api/campaigns", json=brief(**changes))
    assert resp.status_code == 422, resp.text
    assert needle in resp.text


def test_start_date_in_past_rejected(client):
    resp = client.post("/api/campaigns", json=brief(start_date="2026-12-01"))
    assert resp.status_code == 422 and resp.json()["type"] == "start_in_past"


def test_locked_facts_cannot_be_modified_in_code(session):
    from datetime import date

    from app.campaigns.schemas import CampaignCreate
    from app.campaigns.service import create_campaign

    c = create_campaign(session, CampaignCreate.model_validate(brief()), today=date(2026, 12, 27))
    c.discount_percent = "50"
    with pytest.raises(FactsLockedError):
        session.flush()
    session.rollback()
    c = session.get(Campaign, c.id)
    c.locked = False
    with pytest.raises(FactsLockedError):
        session.flush()
    session.rollback()
    c = session.get(Campaign, c.id)
    c.status = "planning"  # status is not a fact; allowed
    session.commit()
    assert session.get(Campaign, c.id).discount_percent == "30"


def test_edit_via_api_is_refused_and_refusal_is_recorded(client):
    cid = client.post("/api/campaigns", json=brief()).json()["id"]
    resp = client.patch(f"/api/campaigns/{cid}", json={"discount_percent": "50"})
    assert resp.status_code == 409 and resp.json()["type"] == "facts_locked"
    assert (
        client.get(f"/api/campaigns/{cid}").json()["facts"]["canonical"]["discount_percent"] == "30"
    )
    events = client.get("/api/events", params={"campaign_id": cid}).json()["items"]
    assert events[-1]["action"] == "campaign.edit_refused" and events[-1]["outcome"] == "rejected"
    assert client.get("/api/events/verify").json()["ok"]


def test_new_version_preserves_parent(client):
    parent = client.post("/api/campaigns", json=brief()).json()
    resp = client.post(f"/api/campaigns/{parent['id']}/versions",
                       json={"changes": {"discount_percent": "40"}})  # fmt: skip
    assert resp.status_code == 201, resp.text
    child = resp.json()
    assert child["version"] == 2 and child["parent_campaign_id"] == parent["id"]
    assert child["facts"]["formatted"]["sale_price"] == "$30"
    assert child["facts"]["sha256"] != parent["facts"]["sha256"]
    again = client.get(f"/api/campaigns/{parent['id']}").json()
    assert again["facts"] == parent["facts"]


def test_new_version_is_validated(client):
    parent = client.post("/api/campaigns", json=brief()).json()
    resp = client.post(f"/api/campaigns/{parent['id']}/versions",
                       json={"changes": {"call_to_action": "Free gift inside"}})  # fmt: skip
    assert resp.status_code == 422


def test_campaign_creation_is_logged(client, settings):
    cid = client.post("/api/campaigns", json=brief()).json()["id"]
    from app.db import make_engine, make_session_factory

    factory = make_session_factory(make_engine(settings.resolved_database_url))
    with factory() as s:
        ev = s.execute(select(Event).where(Event.campaign_id == cid)).scalars().all()
    assert [e.action for e in ev] == ["campaign.created"]
    assert "facts locked" in ev[0].explanation
