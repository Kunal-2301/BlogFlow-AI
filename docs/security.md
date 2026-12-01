# Security

| Threat | Control | Tested in |
|---|---|---|
| SSRF (localhost, RFC1918, link-local, cloud metadata, decimal/hex/octal IPs, IPv4-mapped IPv6, creds in URL, odd ports, non-http schemes) | `security/ssrf.py`: validate scheme/port/host and **every resolved IP**, every redirect hop; manual redirects (max 4); streamed byte cap (5 MB); content-type allow-list | `test_security_ssrf.py`, `test_extraction.py`, `test_mcp.py` |
| DNS rebinding | each hop re-validated; **residual risk**: no IP pinning between validation and connect (documented limitation) | – |
| Prompt injection via web pages | injection sentences stripped at extraction; content wrapped as untrusted data; system prompt forbids following it; evil-page e2e test asserts the instruction never reaches the LLM | `test_workflow_e2e.py` |
| Fabricated facts/quotes/citations | verification quote-in-source check; article guards (citations, figures, quotations, close-copy); publish blocked on critical failures | `test_guards.py`, dataset |
| Tool abuse (MCP) | research agents now **call search + extraction through the permissioned MCP client**: per-agent allow-list, schema validation, timeout, rate limit, execution log; no shell/file tools | `test_mcp.py` |
| AuthN | argon2id; 15-min JWT access; opaque refresh tokens stored hashed, **rotated; reuse revokes the family**; login/register rate limit (Redis-shared if configured) | `test_auth.py`, `test_ratelimit_security.py` |
| AuthZ | ownership checked in the backend on every blog route (404 on foreign ids); admin role enforced server-side; role cannot be set at signup | `test_api_journey.py`, `test_ratelimit_security.py` |
| Secrets | provider/WordPress secrets Fernet-encrypted; never returned (masked last-4); `.env` ignored | `test_api_journey.py` |
| XSS | server renders Markdown with raw HTML disabled, then `nh3` allow-list; client re-sanitizes (DOMPurify); public page has strict CSP | `test_api_journey.py`, `markdown.test.ts` |
| Upload abuse | magic-byte sniffing (PNG/JPEG/WebP only), 5 MB cap | – |
| Duplicate publishing | `(project,destination)` uniqueness + explicit `republish` | `test_api_journey.py` |
| Test isolation | the test suite and the UI harness never load `.env` or shell API keys; the browser script refuses to run unless the backend identifies itself as the harness | `test_real_wiring.py` |
| Unbounded agents | node/loop limits, token budget, job timeout, recursion limit | `test_llm.py`, e2e |

## Known limitations (be aware)
* The 15-minute access token is held in memory only. The refresh token is an **httpOnly, SameSite=Strict cookie scoped to `/api/v1/auth`** (Secure in production); cookie-based refresh also requires the `X-BlogFlow-CSRF` header. An XSS can still *use* the session while the page is open, but cannot exfiltrate the long-lived token. API clients may use the refresh token from the JSON body.
* Live events use fetch-streaming with the Authorization header; no credential is placed in any URL.
* In-process rate limiting is per replica unless `BLOGFLOW_REDIS_URL` is set.
* Originality is detected by n-gram overlap against the *collected* sources only; it is not a plagiarism-database check.
