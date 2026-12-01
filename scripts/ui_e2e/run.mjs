import { chromium } from "playwright";
const S = process.argv[2] || "./out", B = "http://localhost:3100";
import { mkdirSync } from "node:fs"; mkdirSync(`${S}/shots`, { recursive: true });
const br = await chromium.launch(); const ctx = await br.newContext({ viewport: { width: 1360, height: 900 } }); const page = await ctx.newPage();
const problems = []; page.on("console", (m) => { if (m.type() === "error") problems.push("console: " + m.text().slice(0, 200)); }); page.on("pageerror", (e) => problems.push("pageerror: " + e.message.slice(0, 200)));
page.on("response", (r) => { if (r.status() >= 400 && !r.url().includes("/auth/refresh")) problems.push(`http ${r.status()} ${r.url().replace(B, "")}`); });
// Safety: never drive a real BlogFlow instance (it would create users/blogs and spend API credits).
{ const r = await page.request.get(B + "/api/v1/__harness").catch(() => null);
  if (!r || r.status() !== 200) { console.error(`ABORT: ${B} is not proxying to the test harness. Build the frontend with BACKEND_URL=http://localhost:8100.`); await br.close(); process.exit(2); } }
const results = []; const shot = (n) => page.screenshot({ path: `${S}/shots/${n}.png`, fullPage: true });
async function step(name, fn) { try { await fn(); results.push("PASS  " + name); } catch (e) { results.push("FAIL  " + name + " :: " + e.message.split("\n")[0].slice(0, 160)); await shot("FAIL_" + name.replace(/\W+/g, "_")).catch(() => {}); } }

await step("register", async () => {
  await page.goto(B + "/register"); await shot("01_register");
  await page.getByLabel("Name").fill("Dana Writer"); await page.getByLabel("Email").fill("dana@example.com");
  await page.getByLabel("Password").fill("weak"); await page.getByText("Use at least 10 characters.").waitFor();
  await page.getByLabel("Password").fill("Str0ngPassw0rd"); await page.getByRole("button", { name: "Create account" }).click();
  await page.waitForURL("**/settings**"); await page.getByText("Welcome!").waitFor(); await shot("02_settings");
});
await step("cookie-not-in-js", async () => {
  const ls = await page.evaluate(() => JSON.stringify(Object.entries(localStorage)));
  if (/refresh|eyJ/.test(ls)) throw new Error("token-like value in localStorage: " + ls);
  const c = (await ctx.cookies()).find((c) => c.name === "blogflow_rt"); if (!c?.httpOnly || c.sameSite !== "Strict") throw new Error("cookie flags wrong " + JSON.stringify(c));
  if (await page.evaluate(() => document.cookie.includes("blogflow_rt"))) throw new Error("cookie readable by JS");
});
await step("session-survives-reload", async () => { await page.goto(B + "/"); await page.getByRole("heading", { name: /Welcome back, Dana/ }).waitFor(); await shot("03_dashboard_empty"); });
await step("setup-banner-when-no-keys", async () => { await page.getByText("Finish setup to run research").waitFor(); });
let blogUrl;
await step("new-blog-validation+submit", async () => {
  await page.getByRole("link", { name: "New blog" }).first().click(); await page.getByRole("heading", { name: "Create a new blog" }).waitFor();
  await page.getByRole("button", { name: "Generate blog" }).click(); await page.getByText("Describe the topic in at least 5 characters.").waitFor();
  await page.getByLabel("What should the blog be about?").fill("How agentic coding tools perform in practice");
  await page.getByLabel("Article length").selectOption("custom"); await page.getByLabel("Custom word count").fill("300");
  await page.getByLabel("Freshness").selectOption("all"); await shot("04_new_blog");
  await page.getByRole("button", { name: "Generate blog" }).click(); await page.waitForURL(/\/blogs\/[0-9a-f-]{36}$/); blogUrl = page.url();
});
await step("plan-approval", async () => { await page.getByRole("heading", { name: "Review the research plan" }).waitFor({ timeout: 30000 }); await shot("05_plan_review"); await page.getByRole("button", { name: /Approve & start research/ }).click(); });
await step("live-research-then-outline", async () => {
  await page.getByText("Live", { exact: true }).waitFor(); await page.waitForTimeout(500); await shot("06_live_research");
  await page.getByRole("button", { name: "Approve outline" }).waitFor({ timeout: 60000 }); await shot("07_outline");
});
await step("sources-panel", async () => {
  await page.getByRole("tab", { name: "Sources" }).click(); await page.getByText("Sources (7)").waitFor();
  await page.getByText("content extracted").first().waitFor(); await page.getByText("unavailable").first().waitFor(); await page.getByText("injection filtered").first().waitFor(); await shot("08_sources");
  await page.getByRole("button", { name: "Exclude" }).first().click(); await page.getByRole("button", { name: "Include" }).first().waitFor();
  await page.getByRole("button", { name: "Include" }).first().click();
});
await step("outline-edit+approve", async () => {
  await page.getByRole("tab", { name: "Outline" }).click();
  const h = page.getByLabel("Heading 1"); await h.fill("A heading edited in the browser");
  await page.getByRole("button", { name: "Move down" }).first().click();
  await page.getByRole("button", { name: "Save changes" }).click(); await page.getByText("Outline saved").waitFor();
  await page.getByRole("button", { name: "Approve outline" }).click();
  await page.getByRole("textbox", { name: "Article body" }).waitFor({ timeout: 60000 }); await shot("09_editor");
});
await step("editor-type+autosave", async () => {
  const ed = page.getByRole("textbox", { name: "Article body" });
  await ed.locator("p").first().click(); await page.keyboard.press("End"); await page.keyboard.type(" Typed by a human in the browser.");
  await page.getByText(/Unsaved changes/).waitFor(); await page.getByText(/Saved · v2/).waitFor({ timeout: 8000 });
  await page.getByRole("button", { name: "Bold" }).click(); await page.getByRole("button", { name: "Save", exact: true }).click(); await page.getByText(/Saved as version/).waitFor();
});
await step("citations-render-as-chips", async () => { const n = await page.locator(".ProseMirror [data-cite]").count(); if (n < 2) throw new Error("citation chips: " + n); });
await step("ai-suggestion-accept-reject", async () => {
  const ed = page.getByRole("textbox", { name: "Article body" }); const before = await ed.innerText();
  await ed.locator("p").first().click(); await page.getByRole("button", { name: "Suggest edit" }).click(); await page.getByRole("region", { name: "AI suggestion" }).waitFor();
  if ((await ed.innerText()) !== before) throw new Error("document changed before accept"); await shot("10_ai_suggestion");
  await page.getByRole("button", { name: "Reject" }).click(); if ((await ed.innerText()) !== before) throw new Error("reject changed doc");
  await page.getByRole("button", { name: "Suggest edit" }).click(); await page.getByRole("button", { name: "Accept change" }).waitFor(); await page.getByRole("button", { name: "Accept change" }).click();
  await page.waitForFunction(() => document.querySelector(".ProseMirror")?.textContent?.includes("clearer, tighter rewrite"));
});
await step("word-count-vs-target", async () => { await page.getByText(/target ·/).waitFor(); });
await step("fix-issue-with-ai", async () => {
  const ed = page.getByRole("textbox", { name: "Article body" }); const before = await ed.innerText();
  await page.getByRole("button", { name: "Fix with AI" }).first().click(); await page.getByRole("region", { name: "AI suggestion" }).waitFor({ timeout: 20000 });
  if ((await ed.innerText()) !== before) throw new Error("changed before accept"); await shot("10b_fix_issue");
  const saves = page.waitForResponse((r) => r.url().endsWith("/content") && r.request().method() === "PUT" && r.ok());
  await page.getByRole("button", { name: "Accept change" }).click(); await saves;
  await page.waitForFunction(() => document.querySelector(".ProseMirror")?.textContent?.includes("Leaders now ask"));
});
await step("version-history", async () => { await page.getByRole("button", { name: "History" }).click(); await page.getByText("Version history").waitFor(); await page.getByText("ai draft").first().waitFor(); await shot("11_versions"); });
await step("cover-image", async () => { await page.getByRole("img", { name: "Abstract network" }).first().waitFor(); const ok = await page.evaluate(() => [...document.images].some((i) => i.alt === "Abstract network" && i.naturalWidth > 0)); if (!ok) throw new Error("cover image not loaded"); });
await step("seo-tab", async () => { await page.getByRole("tab", { name: "SEO" }).click(); await page.getByText("Checklist ·").waitFor(); await page.getByText("coding-agents-in-practice").first().waitFor(); await shot("12_seo"); });
await step("preview-responsive", async () => {
  await page.getByRole("tab", { name: "Preview" }).click(); await page.getByRole("article", { name: "Blog preview" }).waitFor();
  await page.getByRole("link", { name: "[1]" }).first().waitFor(); await page.getByRole("button", { name: "Mobile" }).click();
  const w = await page.getByRole("article", { name: "Blog preview" }).evaluate((e) => e.getBoundingClientRect().width); if (w > 400) throw new Error("mobile width " + w); await shot("13_preview_mobile");
});
await step("publish-requires-confirmation", async () => {
  await page.getByRole("tab", { name: "Publish" }).click(); await page.getByText("Publishing readiness").waitFor();
  const btn = page.getByRole("button", { name: "Publish now" }); if (!(await btn.isDisabled())) throw new Error("publish enabled without confirmation"); await shot("14_publish");
  await page.getByLabel(/I have reviewed this article/).check(); await btn.click(); await page.getByText(/Live at/).waitFor({ timeout: 15000 });
});
await step("public-page", async () => { const r = await page.request.get(B + "/p/coding-agents-in-practice"); const t = await r.text(); if (r.status() !== 200 || !t.includes("Leaders now ask") /* last accepted edit (Fix with AI) is what got published */ || !t.includes("<h1>How Coding Agents Perform In Practice</h1>") || t.includes("[S1]")) throw new Error("public page " + r.status()); });
await step("export-md", async () => { const [d] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Markdown" }).click()]); if (!d.suggestedFilename().endsWith(".md")) throw new Error("bad download"); });
await step("exclude-source-then-rerun-analysis", async () => {
  await page.goto(blogUrl); await page.getByRole("tab", { name: "Sources" }).click(); await page.getByText("Sources (7)").waitFor();
  await page.getByRole("button", { name: "Exclude" }).first().click(); await page.getByText("Your source selection changed").waitFor(); await shot("19_rerun_prompt");
  await page.getByRole("button", { name: "Re-run analysis" }).click(); await page.getByText("Re-running analysis…").waitFor();
  await page.getByRole("tab", { name: "Outline" }).click(); await page.getByRole("button", { name: "Approve outline" }).waitFor({ timeout: 60000 });
  await page.getByRole("button", { name: "Approve outline" }).click(); await page.getByRole("textbox", { name: "Article body" }).waitFor({ timeout: 60000 });
});
await step("regenerate-outline-after-article", async () => {
  await page.getByRole("tab", { name: "Outline" }).click(); await page.getByRole("heading", { name: "Regenerate the outline" }).waitFor();
  await page.getByLabel("Outline feedback").fill("Add a section on security"); await page.getByRole("button", { name: "Regenerate outline" }).click();
  await page.getByRole("button", { name: "Approve outline" }).waitFor({ timeout: 60000 }); await shot("20_regenerated_outline");
});
await step("library", async () => { await page.goto(B + "/library"); await page.getByRole("link", { name: "How Coding Agents Perform In Practice" }).first().waitFor(); await page.getByLabel("Search blogs").fill("zzzz"); await page.getByText("No blogs found").waitFor(); await shot("15_library_empty_search"); });
await step("analytics", async () => { await page.goto(B + "/analytics"); await page.getByRole("heading", { name: "Analytics" }).waitFor(); await page.getByText("Blogs generated").waitFor(); await shot("16_analytics"); });
await step("trends-no-provider-error-is-graceful", async () => { await page.goto(B + "/trends"); await page.getByLabel("Topic to follow").fill("Agentic AI"); await page.getByRole("button", { name: "Follow" }).click(); await page.getByText("Agentic AI").first().waitFor(); await shot("17_trends"); });
await step("dashboard-mobile", async () => { await page.setViewportSize({ width: 390, height: 800 }); await page.goto(B + "/"); await page.getByRole("button", { name: "Menu" }).waitFor(); const sw = await page.evaluate(() => document.documentElement.scrollWidth); if (sw > 395) throw new Error("horizontal scroll " + sw); await shot("18_dashboard_mobile"); });
await step("logout", async () => { await page.setViewportSize({ width: 1360, height: 900 }); await page.goto(B + "/"); await page.getByRole("button", { name: "Sign out" }).click(); await page.waitForURL("**/login"); await page.goto(B + "/"); await page.waitForURL("**/login"); });
console.log(results.join("\n")); console.log("\nBROWSER PROBLEMS:", problems.length ? "\n" + [...new Set(problems)].join("\n") : "none"); await br.close();
