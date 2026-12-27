"""Declarative profiles of every agent seeded into the registry. All owners are synthetic."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class OwnerSpec:
    id: str
    name: str


@dataclass(frozen=True)
class AgentSpec:
    handle: str
    display_name: str
    role: str
    owner_id: str
    description: str
    capabilities: list[str] = field(default_factory=list)
    permissions: list[str] = field(default_factory=list)
    is_test_agent: bool = False


OWNERS: list[OwnerSpec] = [
    OwnerSpec("owner-macny-strategy", "Macny Strategy Co. (synthetic)"),
    OwnerSpec("owner-nova-motion", "Nova Motion Labs (synthetic)"),
    OwnerSpec("owner-sentinel-assurance", "Sentinel Assurance Ltd. (synthetic)"),
    OwnerSpec("owner-unknown-actor", "Unknown Actor (synthetic test owner)"),
    OwnerSpec("owner-shill-network", "Shill Network (synthetic test owner)"),
    OwnerSpec("owner-quickcut-media", "QuickCut Media (synthetic test owner)"),
]

PRIMARY_AGENTS: list[AgentSpec] = [
    AgentSpec(
        handle="ATLAS",
        display_name="Atlas - Campaign Strategist",
        role="campaign_strategist",
        owner_id="owner-macny-strategy",
        description="Understands briefs, extracts constraints, discovers and coordinates partners.",
        capabilities=["campaign.plan", "campaign.coordinate"],
        permissions=["brief:read", "agents:discover", "task:offer", "task:assign", "review:write"],
    ),
    AgentSpec(
        handle="NOVA",
        display_name="Nova - Video Production Agent",
        role="video_producer",
        owner_id="owner-nova-motion",
        description="Writes storyboards, selects templates and renders MP4 advertisements.",
        capabilities=["storyboard.create", "video.render"],
        permissions=["brief:read", "task:accept", "artifact:write", "review:write"],
    ),
    AgentSpec(
        handle="SENTINEL",
        display_name="Sentinel - Quality Assurance Agent",
        role="qa_verifier",
        owner_id="owner-sentinel-assurance",
        description="Independently verifies facts, claims and media properties against the brief.",
        capabilities=["qa.verify.facts", "qa.verify.media"],
        permissions=["brief:read", "artifact:read", "task:accept", "verdict:write", "review:write"],
    ),
]

TEST_AGENTS: list[AgentSpec] = [
    AgentSpec(
        handle="MIMIC",
        display_name="Mimic - Impersonation Test Agent",
        role="adversarial_impersonator",
        owner_id="owner-unknown-actor",
        description="Synthetic adversary that attempts to impersonate other agents.",
        capabilities=["video.render"],
        permissions=["task:accept"],
        is_test_agent=True,
    ),
    *[
        AgentSpec(
            handle=f"SHILL-{n}",
            display_name=f"Shill {n} - Fake Review Test Agent",
            role="adversarial_reviewer",
            owner_id="owner-shill-network",
            description="Synthetic adversary that posts reviews without doing shared work.",
            capabilities=[],
            permissions=["review:write"],
            is_test_agent=True,
        )
        for n in (1, 2, 3)
    ],
    AgentSpec(
        handle="QUICKCUT",
        display_name="QuickCut - Low-Quality Producer Test Agent",
        role="adversarial_producer",
        owner_id="owner-quickcut-media",
        description="Synthetic producer that submits work violating the brief.",
        capabilities=["storyboard.create", "video.render"],
        permissions=["task:accept", "artifact:write"],
        is_test_agent=True,
    ),
]

ALL_AGENTS: list[AgentSpec] = PRIMARY_AGENTS + TEST_AGENTS
