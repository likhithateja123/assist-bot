from fastapi import APIRouter

from app.api.v1 import chat, knowledge, learning, platforms

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(platforms.router)
api_router.include_router(knowledge.router)
api_router.include_router(learning.router)
api_router.include_router(chat.router)
