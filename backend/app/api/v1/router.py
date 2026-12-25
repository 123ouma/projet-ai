from fastapi import APIRouter

from app.api.v1 import admissions, assistant, auth, conversations, formations, visitor_sessions

api_router = APIRouter()
# Ordre important : admissions contient /formations/compare, à déclarer avant /formations/{id}
api_router.include_router(admissions.router)
api_router.include_router(formations.router)
api_router.include_router(auth.router)  # SA-28 (FK)
api_router.include_router(conversations.router)
api_router.include_router(assistant.router)  # SA-36/SA-37 (SD)
api_router.include_router(visitor_sessions.router)  # SA-25/SA-29 (FK)
