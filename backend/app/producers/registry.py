"""Each producer agent's own studio implementation. This maps an agent to *its* code; it is not
partner selection (partners are chosen by discovery)."""

from types import ModuleType

from app.producers import lumen, nova, orbit, quickcut

STUDIOS: dict[str, ModuleType] = {
    "NOVA": nova,
    "LUMEN": lumen,
    "ORBIT": orbit,
    "QUICKCUT": quickcut,  # synthetic adversarial test agent
}


def studio_for(handle: str) -> ModuleType | None:
    return STUDIOS.get(handle)
