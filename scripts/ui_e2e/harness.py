"""UI test harness (NOT part of the product): real API + real worker, scripted LLM/search/web via the test fixtures."""
import asyncio, os, sys, struct, zlib, tempfile
from pathlib import Path
BACK = Path(__file__).resolve().parents[2] / "backend"
sys.path.insert(0, str(BACK))
D = Path(os.environ["HARNESS_DIR"]); D.mkdir(parents=True, exist_ok=True)
os.environ["BLOGFLOW_ENV_FILE"] = ""  # never load a developer .env (real keys) into the harness
for _k in [k for k in os.environ if k.startswith("BLOGFLOW_") and k.endswith("_API_KEY")]:
    del os.environ[_k]
os.environ.update(BLOGFLOW_ENV="development", BLOGFLOW_DATABASE_URL=f"sqlite+aiosqlite:///{D}/app.db", BLOGFLOW_MEDIA_DIR=str(D / "media"),
                  BLOGFLOW_FETCH_PER_HOST_DELAY_S="0", BLOGFLOW_CORS_ORIGINS='["http://localhost:3100"]')

import httpx, respx, uvicorn
from app.database.base import Base
from app.database import session as sess
import app.models  # noqa
from app.main import create_app
from app.worker import worker_loop
from tests.e2e_fixtures import StubSearch, make_deps_factory, mount_web, responders
from tests.fakes import ScriptedBackend
from app.providers.image import GeneratedImageBytes


def png(w=96, h=54):
    raw = b"".join(b"\x00" + bytes([30, 95, 74]) * w for _ in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


class Img:
    name = "fake"
    async def generate(self, prompt): return GeneratedImageBytes(png(), "image/png", "fake")


async def main():
    eng = sess.init_engine(f"sqlite+aiosqlite:///{D}/app.db")
    async with eng.begin() as c: await c.run_sync(Base.metadata.create_all)
    sm = sess.session_factory()
    backend = ScriptedBackend(responders())
    backend.responders["text"] = lambda s, u: "A clearer, tighter rewrite of the selected passage [S1]."
    from app.agents.schemas import EditorialIssue, EditorialOut
    backend.responders["EditorialOut"] = lambda s, u: EditorialOut(verdict="pass", assessment="Grounded; one minor issue.", issues=[
        EditorialIssue(severity="minor", category="readability", description="The introduction repeats itself", suggestion="Tighten the opening")])
    write = backend.responders["ArticleOut"]
    def article(s, u):  # revision passes (incl. "Fix with AI") return a visibly tightened opening
        a = write(s, u)
        if "revision pass" in s:
            a.body_markdown = a.body_markdown.replace("Engineering leaders keep asking", "Leaders now ask", 1)
        return a
    backend.responders["ArticleOut"] = article
    with respx.mock(assert_all_called=False) as router:
        mount_web(router); router.route(host="localhost").pass_through(); router.route(host="127.0.0.1").pass_through()
        async with httpx.AsyncClient() as http:
            factory = make_deps_factory(sm, D, backend, StubSearch(), http, image=Img())
            app = create_app(); app.state.deps_factory = factory
            app.add_api_route("/api/v1/__harness", lambda: {"harness": True})  # run.mjs refuses to run against anything else
            stop = asyncio.Event()
            w = asyncio.create_task(worker_loop(stop, poll_s=0.3, deps_factory=factory, checkpoint_target=str(D / "cp.db")))
            srv = uvicorn.Server(uvicorn.Config(app, port=int(os.environ.get("HARNESS_PORT", "8100")), log_level="warning", timeout_keep_alive=75))
            await srv.serve(); stop.set(); await w

asyncio.run(main())
