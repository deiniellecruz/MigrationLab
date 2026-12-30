"use strict";
// Everything on screen is a pure function of the time, so the renderer can ask for any frame.
const D = window.DATA, n = x => x.toLocaleString("en-US");
const show = (t, at, html, cls = "") => {
  const o = Math.max(0, Math.min(1, (t - at) / 0.4));
  return `<div class="${cls}" style="opacity:${o.toFixed(2)};transform:translateY(${((1 - o) * 10).toFixed(1)}px)">${html}</div>`;
};

const LABEL = {
  "start_state.equivalent": "Starts from the same data", "plan.schema_valid": "Plan has a valid structure",
  "case.old_write_new_read": "Old app saves, new app reads", "case.new_write_old_read": "New app saves, old app reads",
  "case.old_create_new_read": "Old app creates, new app reads", "case.new_create_old_read": "New app creates, old app reads",
  "case.alternating_same_user": "Both edit the same user", "case.clear_from_old": "Old app clears a note",
  "case.clear_from_new": "New app clears a note", "case.unicode_new_write_old_read": "Special characters survive",
  "case.old_language_new_read": "Old app sets language", "case.new_language_old_read": "New app sets language",
  "case.old_create_language_new_read": "Old app creates with language", "case.new_create_language_old_read": "New app creates with language",
  "case.old_delete_new_gone": "Old app deletes a user", "case.new_delete_old_gone": "New app deletes a user",
  "retirement_gate": "Old app stopped before cleanup", "strict.app_errors": "Background requests succeed",
  "strict.lost_writes": "No saved change was lost", "strict.longest_wait": "No long waits for a lock",
  "strict.rerun": "Copy survives an interruption", "strict.schema": "Final structure is right", "strict.other_data": "Other data unchanged",
};
function label(name) {
  if (LABEL[name]) return LABEL[name];
  if (name.endsWith("old_smoke")) return "Old app still works";
  if (name.endsWith("new_smoke")) return "New app works";
  if (name.endsWith(".executes")) return "Stage SQL runs";
  if (name.endsWith(".preconditions")) return "Safe to drop old columns";
  if (name.includes("preservation")) return "Existing notes are intact";
  if (name.endsWith(".moved")) return "Every row was copied";
  if (name.endsWith("tables_agree")) return "Old and new places agree";
  if (name.startsWith("strict.row.")) return `User case ${name.split(".")[2]} ends right`;
  if (name.includes("rollback") || name.includes("revers") || name.includes("reapplied")) return "Release can be undone";
  if (name.endsWith("old_unreachable")) return "Old app is stopped";
  if (name.endsWith("columns_after_contract")) return "Old columns are gone";
  if (name.includes("django")) return "App migration applies";
  return name;
}
const STAGE = {"expand": "Create", "backfill": "Copy rows", "deploy_new": "Start new app", "rollback_check": "Test undo", "retire_old": "Stop old app", "contract": "Drop old"};

function attempt(a, number, t, len) {
  // The recorded attempt, played faster: `now` is its own clock.
  const now = Math.min(a.seconds, (t / len) * a.seconds), ended = t >= len;
  const seen = a.checks.filter(c => c.t <= now);
  const badAt = a.checks.find(c => c.outcome === "fail" || c.outcome === "refused");
  let on = -1; a.stages.forEach((s, i) => { if (s.t <= now) on = i; });
  const bounds = i => [a.stages[i].t, a.stages[i + 1] ? a.stages[i + 1].t : 1e9];
  const rail = a.stages.map((s, i) => {
    const [from, to] = bounds(i);
    const broke = seen.some(c => c.t >= from && c.t < to && !c.name.startsWith("strict.") && ["fail", "refused"].includes(c.outcome));
    const name = s.kind === "expand" && i > 0 ? "Sync back" : STAGE[s.kind];
    return `<div class="st ${broke ? "fail" : i < on || (ended && i === on) ? "done" : i === on ? "on" : ""}">${name}</div>`;
  }).join("");
  const at = k => (a.stages.find(s => s.kind === k) || {t: 1e9}).t;
  const newUp = now >= (a.checks.find(c => c.name.endsWith("new_smoke")) || {t: 1e9}).t;
  const oldDown = now >= at("retire_old"), table = now >= at("expand"), refused = seen.some(c => c.outcome === "refused");
  const dropped = now >= at("contract") && !refused;
  const recent = seen.filter(c => c.outcome !== "skipped").slice(-7);
  const keep = badAt && now >= badAt.t && !recent.includes(badAt) ? [badAt, ...recent.slice(1)] : recent;
  const word = {pass: "ok", fail: "FAIL", refused: "STOP", error: "FAIL"};
  return `<div class="row" style="align-items:baseline"><h2 class="grow">Attempt ${number} on the real test</h2><p class="sm">${now.toFixed(0)} s of ${a.seconds.toFixed(0)} s, sped up</p></div>
  <div class="rail">${rail}</div>
  <div class="row"><div style="width:600px">
    <div class="row"><div class="card old grow ${oldDown ? "off" : ""}"><b>Old app</b><p class="sm">${oldDown ? "Stopped" : "Serving requests"}</p></div>
    <div class="card new grow ${newUp ? "" : "off"}"><b>New app</b><p class="sm">${newUp ? "Serving requests" : "Not started"}</p></div></div>
    <div class="card db" style="margin-top:18px"><b>One shared database</b>
      <div class="row" style="margin-top:12px"><div class="card grow"><code>account_user</code><p class="sm">${dropped ? "Two columns removed" : "note, language_code"}</p></div>
      <div class="card grow ${table ? "" : "off"}"><code>customerprofile</code><p class="sm">${table ? "New table, kept in sync" : "Not created yet"}</p></div></div></div>
    </div>
    <div class="card grow" style="height:352px"><div class="row" style="align-items:baseline;margin-bottom:8px"><b class="grow">Runner's checks</b></div>
    ${keep.map(c => `<div class="chk ${c.outcome === "pass" ? "" : "bad"}"><span class="mark ${c.outcome === "pass" ? "good" : "bad"}">${word[c.outcome]}</span><span>${label(c.name)}</span></div>`).join("")}</div></div>`;
}

const short = "CREATE TABLE account_customerprofile (\n";
function diff(t) {
  const col = s => s.match(/user_id [^,]*/)[0];
  return `<h2>The repair</h2><p style="margin:8px 0 20px">The agent reads the failed checks and changes one line.</p>
  <pre>${short}<span class="del">- ${col(D.table[0])}</span>\n${t > 5 ? `<span class="add">+ ${col(D.table[1])}</span>` : " "}\n  note text,\n  language_code character varying(35) NOT NULL)</pre>
  <div class="row" style="margin-top:24px">${show(t, 1.5, `<b>Before</b><p class="sm">The new table is tied to the user row, so the database blocks the old app's delete.</p>`, "card grow")}
  ${show(t, 5, `<b>After</b><p class="sm">The delete goes through, and a trigger removes the matching row in the new table.</p>`, "card grow")}
  ${show(t, 10, `<b>Trade-off</b><p class="sm">The database itself no longer blocks a profile that has no user.</p>`, "card grow")}</div>`;
}

const SCENES = [
  {len: 17, caps: [[0, "Most apps cannot shut down while their database changes. For a while, the old and new versions both serve users."],
    [9, "If the change breaks the version that is still running, users get errors, even when every test has passed."]],
   draw: t => `<h1 style="max-width:900px;">A database change can pass every test and still break the app</h1>
    <div class="row" style="margin-top:52px">${show(t, 2, "<h2>Old app</h2><p>Still serving users</p>", "card old grow")}${show(t, 3.5, "<h2>New app</h2><p>Rolling out, server by server</p>", "card new grow")}</div>
    ${show(t, 5.5, "<h2>One shared database</h2><p>Changed while both are running</p>", "card db gap")}` },
  {len: 21, caps: [[0, "Here is an example recorded with an open-source app. We rename one column. All 110 of the app's own tests that we ran pass."],
    [9, "But the old app still asks for the old name. Reading, saving and creating a user all fail."]],
   draw: t => `<h2>Rename one column</h2><p style="margin:8px 0 24px"><code>account_user.note</code> becomes <code>customer_note</code></p>
    <div class="row">${show(t, 1.5, `<b>The app's own tests we ran</b><div class="big good" style="margin-top:10px">110 of 110 pass</div>`, "card grow")}
    ${show(t, 9, `<b>Old app, still running</b><div class="big bad" style="margin-top:10px">3 of 3 actions fail</div>`, "card old grow")}</div>
    ${show(t, 11, `<pre style="margin-top:24px">${[["read", "old_read_error"], ["save", "old_write_error"], ["create", "old_create_error"]].map(([w, k]) => `${w.padEnd(8)}${D.unsafe[k].replace("ProgrammingError: ", "")}`).join("\n")}</pre>`)}` },
  {len: 16, caps: [[0, "MigrationLab finds this before users do. An AI agent writes a step-by-step plan, and a runner tries it on both versions."],
    [9, "The agent only proposes. The runner decides. Now watch it handle a harder change: moving two columns to a new table."]],
   draw: t => `<h2>Find the breakage before users do</h2><div class="row" style="margin-top:36px">
    ${show(t, 1, "<h2>Agent</h2><p>Writes a plan in stages, and revises it from evidence</p>", "card ai grow")}
    ${show(t, 3, "<h2>Dry run</h2><p>Tries the SQL on a separate copy and gives advice</p>", "card grow")}
    ${show(t, 5, "<h2>Runner</h2><p>Runs the plan with both apps live, and decides</p>", "card grow")}</div>
    ${show(t, 9, `<p style="margin-top:44px">The change: move <code>note</code> and <code>language_code</code> out of the user table, into a new one. The old app knows only the old place, the new app only the new one.</p>`)}` },
  {len: 23, caps: [[0, "This is a recorded review with a 27-billion-parameter model. Its first draft has an SQL error. The dry run reports it."],
    [8, "The second draft runs, but users cannot be created. The third fixes that, and one warning is left."],
    [16, "The agent has no dry-run fixes left, so this plan goes to the real test."]],
   draw: t => `<h2>Three drafts, checked on a separate copy</h2><div style="margin-top:28px">
    ${[[1, "Draft 1", "SQL error", D.dry[0].first_error.error.split("\n")[0]], [8, "Draft 2", `${D.dry[1].flags.length} warnings`, "A link between the tables blocks creating users"], [12.5, "Draft 3", `${D.dry[2].flags.length} warning`, "The same link stops the old app deleting a user"]]
      .map(([at, a, b, c]) => show(t, at, `<div class="row card" style="margin-bottom:16px;align-items:center"><b style="width:110px">${a}</b><b class="bad" style="width:160px">${b}</b><p class="grow">${c}</p></div>`)).join("")}</div>` },
  {len: 27, caps: [[0, "The runner starts the old app, builds the new table beside it, and copies the rows. The old app keeps serving throughout."],
    [10, "Then the new app starts, and the runner checks that each version can read what the other saved."],
    [18, "But the old app cannot delete a user. The runner refuses to drop the old columns, so no data is removed."]],
   draw: t => attempt(D.a1, 1, t, 23) },
  {len: 13, caps: [[0, `Attempt 1 fails. ${D.a1.traffic.failed} background requests hit errors. In a live app, real people would have seen them.`]],
   draw: t => `<h2 class="bad">Attempt 1 failed</h2><div class="row" style="margin-top:32px">
    ${show(t, .6, `<div class="big bad">${D.a1.traffic.failed}</div><p>requests failed, of ${n(D.a1.traffic.old + D.a1.traffic.new)} sent while the plan ran</p>`, "card grow")}
    ${show(t, 2.5, `<div class="big">Stopped</div><p>before the old columns were dropped, so no data was removed</p>`, "card grow")}</div>
    ${show(t, 4.5, `<pre style="margin-top:28px">delete on table "account_user" violates foreign key constraint\n"account_customerprofile_user_id_fkey"</pre>`)}` },
  {len: 19, caps: [[0, "The runner's evidence goes back to the agent. It finds the cause and removes the link that blocked the delete."],
    [10, "That has a cost, which a person should review: the database no longer enforces the link itself."]], draw: diff},
  {len: 23, caps: [[0, "Attempt 2 starts again from the same data. The old app serves requests while the new table is built and filled."],
    [10, "This time both versions agree at every step, including deletes. The old app is stopped before the old columns go."]],
   draw: t => attempt(D.a2, 2, t, 21) },
  {len: 21, caps: [[0, `Attempt 2 passes all ${D.a2.count.pass} checks. No request failed. The app's own tests, a separate judge, passed too.`],
    [10, "This is one recorded review, not a success rate. A harder case, merging duplicate users, is still unsolved."]],
   draw: t => `<h2 class="good">Attempt 2 passed</h2><div class="row" style="margin-top:26px">
    ${show(t, .5, `<div class="big good">${D.a2.count.pass} of ${D.a2.checks.length}</div><p>checks passed</p>`, "card grow")}
    ${show(t, 1.5, `<div class="big good">${D.a2.traffic.failed}</div><p>failed requests, of ${n(D.a2.traffic.old + D.a2.traffic.new)}</p>`, "card grow")}
    ${show(t, 2.5, `<div class="big">${Math.round(D.wall / 60)} min</div><p>for the whole review, ${D.calls} model calls</p>`, "card grow")}</div>
    ${show(t, 10, `<p style="margin-top:28px"><b>What this does not show:</b> one scenario, test data and one machine. It is not a zero-downtime guarantee, and the runner's checks are our own.</p>`)}
    ${show(t, 11.5, `<p style="margin-top:20px"><b>Works today with:</b> PostgreSQL and two Django apps. <b>Our goal:</b> any database, any app.</p>`)}
    ${show(t, 13, `<p style="margin-top:20px"><b>Try it without a GPU:</b> github.com/harsha711/MigrationLab</p>`)}` },
];
const TOTAL = SCENES.reduce((s, x) => s + x.len, 0);
window.TOTAL = TOTAL;
window.CAPTIONS = [];
{ let at = 0; for (const s of SCENES) { s.caps.forEach(([c, text], i) => CAPTIONS.push({from: at + c, to: at + (s.caps[i + 1] ? s.caps[i + 1][0] : s.len), text})); at += s.len; } }
window.seek = t => {
  let at = 0, s = SCENES[0];
  for (const x of SCENES) { s = x; if (t < at + x.len) break; at += x.len; }
  if (t >= TOTAL) { at = TOTAL - s.len; }
  const local = Math.min(t - at, s.len);
  const html = s.draw(local), cap = CAPTIONS.filter(c => c.from <= t).pop().text;
  const box = document.getElementById("scene");
  box.className = s.draw.toString().includes("attempt(") ? "" : "mid";
  box.innerHTML = html;
  document.getElementById("cap").textContent = cap;
  document.getElementById("bar").style.width = `${Math.floor(t) / TOTAL * 100}%`;
  return `${html}|${cap}|${Math.floor(t)}`;
};
const el = document.getElementById("stage");
const fit = () => { const k = Math.min(innerWidth / 1280, innerHeight / 720); el.style.transform = `scale(${k}) translate(-50%,-50%)`; };
addEventListener("resize", fit); fit();
if (!location.hash.includes("render")) {   // watch it in a browser: space pauses, arrows move 5 s
  let t = 0, last = performance.now(), playing = true;
  addEventListener("keydown", e => { if (e.key === " ") playing = !playing; if (e.key === "ArrowRight") t += 5; if (e.key === "ArrowLeft") t = Math.max(0, t - 5); });
  const tick = now => { if (playing) t = Math.min(TOTAL, t + (now - last) / 1000); last = now; seek(t); requestAnimationFrame(tick); };
  requestAnimationFrame(tick);
}
