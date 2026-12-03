"use strict";
const $ = (s) => document.querySelector(s);
function h(tag, attrs, ...kids) { const e = document.createElement(tag); for (const [k, v] of Object.entries(attrs || {})) if (v != null) e.setAttribute(k === "class" ? "class" : k, v);
  for (const k of kids.flat(Infinity)) if (k != null) e.append(k.nodeType ? k : document.createTextNode(String(k))); return e; }
const ms = (v) => v == null ? "\u2014" : (v >= 1000 ? (v / 1000).toFixed(2) + " s" : v + " ms");
const pc = (v) => v == null ? "\u2014" : (100 * v).toFixed(1) + "%";
const usd = (v) => v == null ? "\u2014" : "$" + Number(v).toFixed(5);
function kv(el, pairs) { el.replaceChildren(...pairs.map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", {}, v)))); }
function sum(el, s) { kv(el, [["Prescriptions", s.requests], ["Latency p50", ms(s.p50_ms)], ["Latency p95", ms(s.p95_ms)], ["Errors", pc(s.error_rate)],
  ["Fallback to rules", pc(s.fallback_rate)], ["Photos we could not read", pc(s.photo_unreadable_rate)], ["Cache hits / line", pc(s.cache_hit_rate)], ["Model cost / prescription", usd(s.cost_per_prescription_usd)], ["Model calls / prescription", s.llm_calls_per_prescription == null ? "\u2014" : s.llm_calls_per_prescription.toFixed(2)]]); }
(async () => {
  const d = await (await fetch("/api/ops")).json();
  $("#ver").textContent = "version " + d.version;
  if (d.telemetry_store === "sqlite") { const n = $("#store-note");
    n.replaceChildren("This host (Fly.io) keeps telemetry in SQLite on the machine, so these counters restart whenever the machine scales to zero after idle. The Infriqa deployment of the same image keeps telemetry in managed Postgres: ",
      h("a", {href: "https://infriqa-hello-dev.infriqa.ai/ops"}, "infriqa-hello-dev.infriqa.ai/ops"), "."); n.hidden = false; }
  sum($("#live"), d.live_24h); sum($("#all"), d.all_24h);
  const tb = $("#ver-t tbody"); tb.replaceChildren(...Object.entries(d.all_24h.by_version || {}).map(([k, v]) => h("tr", {}, h("td", {}, k), h("td", {class: "num"}, v.n), h("td", {class: "num"}, ms(v.p50_ms)), h("td", {class: "num"}, ms(v.p95_ms)),
    h("td", {class: "num"}, pc(v.fallback_rate)), h("td", {class: "num"}, usd(v.cost_per_prescription_usd)))));
  // service objectives for real users (web traffic, 24 h); the runbook in the README says what to do on a breach
  const L = d.slo_24h || d.live_24h, slo = [
    ["p95 latency under 6 s", L.p95_ms, L.p95_ms != null && L.p95_ms < 6000, ms(L.p95_ms)],
    ["Errors under 2% (unreadable photos excluded)", L.error_rate, L.error_rate != null && L.error_rate < 0.02, pc(L.error_rate)],
    ["Fallback to rules under 5%", L.fallback_rate, L.fallback_rate != null && L.fallback_rate < 0.05, pc(L.fallback_rate)],
    ["Model cost under $0.002 / prescription", L.cost_per_prescription_usd, L.cost_per_prescription_usd != null && L.cost_per_prescription_usd < 0.002, usd(L.cost_per_prescription_usd)]];
  $("#slo tbody").replaceChildren(...slo.map(([name, v, ok, shown]) => h("tr", {}, h("td", {}, name), h("td", {class: "num"}, shown),
    h("td", {}, h("span", {class: "stamp " + (v == null ? "none" : ok ? "same" : "check")}, v == null ? "no traffic" : ok ? "OK" : "Breach")))));
  const e = d.eval;
  if (e) {
    $("#eval-note").textContent = e.description || "";
    $("#eval tbody").replaceChildren(...(e.rows || []).map((r) => h("tr", {}, h("td", {}, r.method), h("td", {class: "num"}, r.correct_pct + "%"), h("td", {class: "num"}, r.unsafe_pct + "%"),
      h("td", {class: "num"}, r.found_when_exists_pct + "%"), h("td", {class: "num"}, r.cost_per_prescription_usd == null ? "\u2014" : usd(r.cost_per_prescription_usd)), h("td", {class: "num"}, ms(r.p50_ms)))));
  } else { $("#eval-note").textContent = "No eval results bundled with this version yet."; }
  kv($("#rt"), [["Model", d.llm.model], ["Gateway", d.llm.gateway], ["Strategy", d.llm.strategy], ["Model enabled", d.llm.disabled ? "no (drill)" : (d.llm.configured ? "yes" : "no key")],
    ["Telemetry store", d.telemetry_store], ["Uptime", Math.round(d.uptime_s / 60) + " min"], ["JA list fetched", d.data_dates.ja_list_fetched || "\u2014"], ["Brand prices", "1mg, ~2023"]]);
  try { const log = await (await fetch("/static/changelog.json?v=20261203g")).json();
    $("#log tbody").replaceChildren(...log.map((r) => h("tr", {}, h("td", {class: "num", style: null}, r.when), h("td", {}, r.what), h("td", {}, r.effect))));
  } catch {}
})();
