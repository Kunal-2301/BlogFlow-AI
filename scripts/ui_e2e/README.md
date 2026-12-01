# Browser end-to-end (opt-in)
Drives the **real UI** in headless Chromium against the **real API + worker**. The LLM, search provider, cover-image
provider and the web pages are the scripted fixtures from `backend/tests/` (no keys, no network), so it is a UI/integration
check, not a quality check of real model output.

```bash
cd frontend && NEXT_DIST_DIR=.next-harness BACKEND_URL=http://localhost:8100 npm run build   # own build dir; /api rewrite is baked in at BUILD time
export HARNESS_DIR=/tmp/blogflow-ui HARNESS_PORT=8100 && rm -rf $HARNESS_DIR
(cd backend && uv run python ../scripts/ui_e2e/harness.py &)               # API :8100 + worker (scripted providers)
(cd frontend && NEXT_DIST_DIR=.next-harness npx next start -p 3100 &)
mkdir -p /tmp/pw && cd /tmp/pw && npm i playwright && npx playwright install chromium && cp /path/to/scripts/ui_e2e/run.mjs .
node run.mjs /tmp/pw/out        # prints PASS/FAIL per step, console/network errors, saves screenshots
```
It covers 23 steps: registration + httpOnly-cookie check, form validation, plan/outline approvals, live research, sources
panel, outline edit, editor typing + autosave, citation chips, AI suggestion accept/reject, version history, cover image,
SEO, responsive preview, publish-needs-confirmation, public page, export, library, analytics, trends, mobile layout, logout.

The script aborts unless it reaches the harness (`/api/v1/__harness`), so it can never create users or spend credits on a real instance. Rebuild the frontend normally afterwards.
