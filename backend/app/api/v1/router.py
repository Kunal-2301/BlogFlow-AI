from fastapi import APIRouter

from app.api.v1 import (
    admin,
    analytics,
    auth,
    blogs,
    content,
    outline,
    publishing,
    research,
    seo_images,
    settings,
    trends,
)

api_router = APIRouter(prefix="/api/v1")
for r in (auth.router, blogs.router, research.router, outline.router, content.router, seo_images.router,
          publishing.router, analytics.router, settings.router, trends.router, admin.router):
    api_router.include_router(r)
