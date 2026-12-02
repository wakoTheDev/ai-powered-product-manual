// Simulated-browser test of the chat UI.  cd tests && npm i jsdom && node ui_test.js
const { JSDOM } = require("jsdom"); const fs = require("fs");
const root = require("path").join(__dirname, "..", "app", "static") + "/";
const html = fs.readFileSync(root + "index.html", "utf8").replace(/<script src="app.js"><\/script>/, "").replace(/<link[^>]*>/g, "");
const dom = new JSDOM(html, { url: "http://localhost:8000/", pretendToBeVisual: true, runScripts: "dangerously" });
const w = dom.window, calls = [];
w.HTMLDialogElement.prototype.showModal = function () { this.open = true; };
w.matchMedia = () => ({ matches: false });
w.confirm = () => true;
w.navigator.clipboard = { writeText() {} };
Object.assign(w, { TextDecoder, TextEncoder, ReadableStream, Response, AbortController });
let n = 0;
w.fetch = async (url, opts = {}) => {
  const body = opts.body ? JSON.parse(opts.body) : null; calls.push({ url, method: opts.method || "GET", headers: opts.headers || {}, body });
  const J = (o, s = 200) => new Response(JSON.stringify(o), { status: s, headers: { "Content-Type": "application/json" } });
  if (url === "/api/info") return J({ status: "ready", version: "t1", auth_required: false, review_available: true });
  if (url === "/api/chat") {
    const enc = new TextEncoder(), ev = [{ type: "start" }, { type: "token", text: "The weight is 15 kg." }, { type: "done", seconds: 1 }];
    return new Response(new ReadableStream({ start(c) { ev.forEach((e) => c.enqueue(enc.encode("data: " + JSON.stringify(e) + "\n\n"))); c.close(); } }), { status: 200 });
  }
  if (url === "/api/feedback") return J({ ok: true, id: ("a" + (++n)).padEnd(32, "0") });
  if (url.startsWith("/api/feedback/")) return J({ ok: true });
  if (url === "/api/review/session") return (opts.headers || {})["X-Reviewer-Token"] === "rev" ? J({ ok: true }) : J({ detail: "no" }, 401);
  if (url.startsWith("/api/review/items")) return J({ total: 1, items: [{ id: "b".padEnd(32, "0"), kind: "feedback", ts: 1.8e9, model: "t1", rating: "down", reason: "wrong", state: "pending", review: null,
      messages: [{ role: "user", content: "Weight of X?" }, { role: "assistant", content: "15 <b>kg</b>" }] }] });
  if (url.startsWith("/api/review/")) return J({ ok: true });
  return J({}, 404);
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const ok = (c, m) => { console.log((c ? "PASS " : "FAIL ") + m); if (!c) process.exitCode = 1; };
(async () => {
  const sc = w.document.createElement("script"); sc.textContent = fs.readFileSync(root + "app.js", "utf8"); w.document.body.append(sc); await sleep(100);
  const $ = (s) => w.document.querySelector(s), $$ = (s) => [...w.document.querySelectorAll(s)];
  ok($("#reviewBtn").hidden === false && $("#queueBtn").hidden === true, "reviewer button visible, queue hidden for the public");
  w.eval('send("What is the weight of X?")'); await sleep(300);
  ok($$(".row.bot").length === 1, "assistant answer rendered");
  // ---- public thumbs down
  $$(".row.bot .actions button").find((b) => b.textContent.includes("👎")).click(); await sleep(150);
  const fb1 = calls.find((c) => c.url === "/api/feedback");
  ok(fb1 && fb1.body.rating === "down" && !("correction" in fb1.body) && !("comment" in fb1.body), "public 👎 posts only the rating (no text fields)");
  ok($(".fixbox") && !$(".fixbox textarea"), "public sees NO text box after 👎");
  const chips = $$(".fixbox .reasons button"); ok(chips.length === 4, "public sees 4 fixed reason buttons");
  chips[0].click(); await sleep(100);
  ok(calls.some((c) => /\/api\/feedback\/a1/.test(c.url) && c.body.reason === "wrong"), "reason sent as a fixed value");
  // ---- reviewer sign-in
  $("#reviewBtn").click(); await sleep(50);
  const dlg = $("#reviewerDlg"); ok(dlg.open, "reviewer dialog opens");
  $("#rtokenInput").value = "rev"; dlg.returnValue = "ok"; dlg.dispatchEvent(new w.Event("close")); await sleep(150);
  ok($("#modeBadge").hidden === false && $("#queueBtn").hidden === false && $("#reviewBtn").hidden === true, "reviewer mode badge + queue button appear");
  // ---- reviewer thumbs down on a new answer
  w.eval('send("Another question?")'); await sleep(300);
  const downs = $$(".row.bot .actions button").filter((b) => b.textContent.includes("👎")); downs[downs.length - 1].click(); await sleep(150);
  ok($(".fixbox textarea"), "reviewer sees the expected-answer text box");
  $(".fixbox textarea").value = "The weight is 9 kg."; $('.fixbox [data-a="send"]').click(); await sleep(150);
  const rc = calls.find((c) => /\/api\/review\/a2/.test(c.url) && c.method === "POST");
  ok(rc && rc.body.action === "correct" && rc.body.correction === "The weight is 9 kg." && rc.headers["X-Reviewer-Token"] === "rev", "correction sent via the reviewer endpoint with the reviewer header");
  // ---- queue
  $("#queueBtn").click(); await sleep(200);
  ok(!$("#queue").hidden && $$(".qitem").length === 1, "review queue lists the item");
  ok(!$(".qitem .content b"), "queue content is HTML-escaped (no injected <b>)");
  $('.qitem [data-a="approve"]').click(); await sleep(150);
  ok(calls.some((c) => /\/api\/review\/b/.test(c.url) && c.body && c.body.action === "approve"), "approve action posted");
  $("#qExit").click(); await sleep(50);
  ok($("#modeBadge").hidden === true && $("#queueBtn").hidden === true, "exiting reviewer mode hides reviewer controls");
  w.eval('send("Third question?")'); await sleep(300);
  const d3 = $$(".row.bot .actions button").filter((b) => b.textContent.includes("👎")); d3[d3.length - 1].click(); await sleep(150);
  ok($(".fixbox") && !$(".fixbox textarea"), "after exit, the public flow again has no text box");
  process.exit(process.exitCode || 0);
})();
