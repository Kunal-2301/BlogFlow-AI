from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Header, Request, Response

from app.api.deps import DB, CurrentUser
from app.core.config import get_settings
from app.core.errors import Forbidden, Unauthorized
from app.schemas.auth import LoginIn, RefreshIn, RegisterIn, TokenPair, UserOut
from app.security.ratelimit import limiter
from app.services import auth as svc

router = APIRouter(prefix="/auth", tags=["auth"])
COOKIE = "blogflow_rt"
CSRF_HEADER = "X-BlogFlow-CSRF"


def _set_cookie(resp: Response, token: str) -> None:
    """Refresh token lives in an httpOnly cookie scoped to the auth routes: page scripts (XSS) cannot read it."""
    s = get_settings()
    resp.set_cookie(COOKIE, token, max_age=s.refresh_token_days * 86400, httponly=True, secure=s.env == "production",
                    samesite="strict", path="/api/v1/auth")


def _pair(resp: Response, user, access: str, refresh: str) -> TokenPair:
    _set_cookie(resp, refresh)
    return TokenPair(access_token=access, refresh_token=refresh, user=UserOut.model_validate(user))


def _token(body: RefreshIn, cookie: str | None, csrf: str | None) -> str:
    """Body token (API clients) wins. A cookie token additionally requires the custom header: a cross-site form
    or <img> cannot set it, and setting it from another origin triggers a CORS preflight we do not allow."""
    if body.refresh_token:
        return body.refresh_token
    if cookie:
        if csrf != "1":
            raise Forbidden("Missing CSRF header", code="csrf")
        return cookie
    raise Unauthorized("No refresh token")


@router.post("/register", response_model=TokenPair, status_code=201, dependencies=[Depends(limiter("register", 10))])
async def register(body: RegisterIn, db: DB, response: Response):
    user = await svc.register(db, body.email, body.password, body.display_name)
    _, access, refresh = await svc.login(db, body.email, body.password)
    return _pair(response, user, access, refresh)


@router.post("/login", response_model=TokenPair, dependencies=[Depends(limiter("login", 10))])
async def login(body: LoginIn, db: DB, response: Response):
    user, access, refresh = await svc.login(db, body.email, body.password)
    return _pair(response, user, access, refresh)


@router.post("/refresh", response_model=TokenPair)
async def refresh(body: RefreshIn, db: DB, response: Response, request: Request,
                  rt: Annotated[str | None, Cookie(alias=COOKIE)] = None,
                  csrf: Annotated[str | None, Header(alias=CSRF_HEADER)] = None):
    user, access, new_refresh = await svc.refresh(db, _token(body, rt, csrf))
    return _pair(response, user, access, new_refresh)


@router.post("/logout", status_code=204)
async def logout(body: RefreshIn, db: DB, response: Response, rt: Annotated[str | None, Cookie(alias=COOKIE)] = None):
    raw = body.refresh_token or rt
    if raw:
        await svc.logout(db, raw)
    response.delete_cookie(COOKIE, path="/api/v1/auth")
    response.status_code = 204
    return response


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser):
    return user
