from fastapi import APIRouter

from app.api.v1 import admissions, agent, agent_config, assistant, conversations, formations, rag

api_router = APIRouter()
# Ordre important : admissions contient /formations/compare, à déclarer avant /formations/{id}
api_router.include_router(admissions.router)
api_router.include_router(formations.router)
api_router.include_router(conversations.router)
api_router.include_router(assistant.router)  # SA-36/SA-37 (SD) : /assistant
api_router.include_router(rag.router)  # SA-54/SA-55 (SD) : /rag/answer
api_router.include_router(agent.router)  # SA-65 (SD) : /agent/tools
api_router.include_router(agent_config.router)  # SA-67 (OB) : /agent/config
