"""The judge UI's "Load Macny Fashion demo" button must submit exactly the backend demo brief."""

import json
from pathlib import Path

from app.campaigns.demo import DEMO_BRIEF
from app.campaigns.schemas import CampaignCreate

ROOT = Path(__file__).resolve().parents[1]
FRONTEND_BRIEF = ROOT / "frontend" / "src" / "data" / "demoBrief.json"


def test_frontend_demo_brief_is_the_backend_demo_brief():
    assert json.loads(FRONTEND_BRIEF.read_text()) == DEMO_BRIEF


def test_frontend_demo_brief_validates_against_the_api_schema():
    CampaignCreate.model_validate(json.loads(FRONTEND_BRIEF.read_text()))
