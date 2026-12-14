from fastapi import APIRouter, Depends, HTTPException

from app.core.security import require_responsable
from app.services.agent.agent_config import (
    AgentConfig,
    ConfigStore,
    get_config_store,
)


router = APIRouter(
    prefix="/agent/config",
    tags=["Agent Configuration - SA-67"],
    dependencies=[Depends(require_responsable)],
)


@router.get("", response_model=AgentConfig)
def get_config(
    store: ConfigStore = Depends(get_config_store),
):
    try:
        return store.load()
    except (OSError, ValueError):
        raise HTTPException(
            status_code=503,
            detail="Agent configuration unavailable",
        )


@router.put("", response_model=AgentConfig)
def update_config(
    config: AgentConfig,
    store: ConfigStore = Depends(get_config_store),
):
    try:
        return store.save(config)
    except OSError:
        raise HTTPException(
            status_code=503,
            detail="Cannot save agent configuration",
        )
