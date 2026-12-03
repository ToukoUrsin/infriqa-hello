"use strict";
const $ = (s) => document.querySelector(s);
const inr = (v) => v == null ? "" : "\u20b9" + Number(v).toLocaleString("en-IN", {minimumFractionDigits: 2, maximumFractionDigits: 2});
function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) { if (v == null) continue; if (k === "class") e.className = v; else e.setAttribute(k, v); }
  for (const k of kids.flat(Infinity)) { if (k == null || k === false) continue; e.append(k.nodeType ? k : document.createTextNode(String(k))); }
  return e;
}
const LABEL = {same: "Same", check: "Check", none: "No match", unresolved: "Not found"};
let photo = null; let busy = false;
const SAVED = "samesalt:last";

$("#rx-text").addEventListener("input", () => { $("#example-note").textContent = ""; }, {once: true});
$("#photo-btn").addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("#photo").click(); } });
$("#photo").addEventListener("change", async (e) => {
  const f = e.target.files[0]; if (!f) return;
  if (f.size > 12e6) return showError("That photo is over 12 MB. Try a smaller one.");
  try { photo = await shrink(f); showError(""); } catch (_) { photo = null; e.target.value = ""; return showError("That file is not a photo we can read. Use a JPEG, PNG or WebP image."); }
  $("#photo-img").src = photo; $("#photo-name").textContent = "Photo added: the agent reads the medicine lines from it instead of the text.";
  $("#photo-preview").classList.add("on");
});
$("#sample-photo").addEventListener("click", async () => {  // a synthetic printed prescription, so anyone can try the photo path
  try { const b = await (await fetch("/static/sample-rx.jpg")).blob(); photo = await shrink(b); } catch (_) { return showError("Could not load the sample photo."); }
  $("#photo-img").src = photo; $("#photo-name").textContent = "Sample photo added (synthetic): the agent reads the medicine lines from it instead of the text.";
  $("#photo-preview").classList.add("on");
});
$("#photo-clear").addEventListener("click", () => { photo = null; $("#photo").value = ""; $("#photo-preview").classList.remove("on"); });

function shrink(file) {  // longest side 1600 px, JPEG: keeps uploads small on mobile data
  return new Promise((res, rej) => {
    const img = new Image(); const url = URL.createObjectURL(file);
    img.onload = () => { const s = Math.min(1, 1600 / Math.max(img.width, img.height)); const c = document.createElement("canvas");
      c.width = Math.round(img.width * s); c.height = Math.round(img.height * s); c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
      URL.revokeObjectURL(url); res(c.toDataURL("image/jpeg", 0.85)); };
    img.onerror = () => rej(new Error("unreadable")); img.src = url;
  });
}
function showError(msg) { const e = $("#error"); e.textContent = msg; e.hidden = !msg; }

function skeleton(n) {
  const tb = $("#rows"); tb.replaceChildren();
  for (let i = 0; i < n; i++) tb.append(h("tr", {class: "skeleton"}, ...[28, 0, 0, 60, 60, 60].map((w) => h("td", {}, h("div", {style: null})))));
  $("#total").replaceChildren(); $("#result").hidden = false; $("#result-meta").textContent = "Reading and matching\u2026";
}

$("#rx").addEventListener("submit", async (e) => {
  e.preventDefault(); if (busy) return; showError("");
  const text = $("#rx-text").value.trim();
  if (!text && !photo) { $("#result").hidden = true; return showError("Type at least one medicine, or add a photo."); }
  busy = true; const btn = $("#go"); btn.disabled = true; btn.textContent = "Matching\u2026";
  skeleton(Math.max(1, Math.min(8, photo ? 4 : text.split(/\n/).filter(Boolean).length)));
  try {
    const r = await fetch("/api/match", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(photo ? {image: photo} : {text})});
    const d = await r.json().catch(() => ({}));
    if (!r.ok || d.error) {
      $("#result").hidden = true;
      return showError(d.error || (r.status === 422 ? "That is too long. Type up to 2,000 characters (about 15 medicines)." : "Something went wrong. Try again."));
    }
    render(d);
    if (photo && (d.items || []).length) { $("#rx-text").value = d.items.map((x) => x.line).join("\n"); $("#example-note").textContent = "Lines read from the photo. To run them as typed text, remove the photo."; }
    if (!photo) try { sessionStorage.setItem(SAVED, JSON.stringify({text: $("#rx-text").value, d})); } catch (_) {}
  } catch { $("#result").hidden = true; showError("Network problem. Check your connection and try again."); }
  finally { busy = false; btn.disabled = false; btn.textContent = "Find Jan Aushadhi equivalents"; }
});

function render(d) {
  const tb = $("#rows"); tb.replaceChildren();
  if (!d.items.length) { tb.append(h("tr", {}, h("td", {colspan: 6, class: "empty"}, "No medicine lines found. Type one per line, for example: Telma 40 1-0-0"))); }
  d.items.forEach((it, i) => {
    const b = it.brand, j = it.ja;
    const sub = (it.checks || []).length || it.per_day_assumed;
    const money = it.monthly_saving_inr != null
      ? (it.status === "same" ? h("span", {class: "saving"}, "save " + inr(it.monthly_saving_inr)) : h("span", {class: "saving-if"}, "if same: " + inr(it.monthly_saving_inr)))
      : it.as_needed ? h("span", {class: "muted"}, "as needed") : it.not_cheaper ? h("span", {class: "muted"}, "not cheaper") : null;
    tb.append(h("tr", {class: "row" + (sub ? " has-sub" : "")},
      h("td", {class: "idx"}, String(i + 1)),
      h("td", {class: "c-brand"}, b ? h("div", {class: "prod"}, b.name) : h("div", {class: "prod"}, it.query || it.line),
        b ? h("div", {class: "comp"}, b.composition) : it.generic ? h("div", {class: "comp"}, "generic name") : null, h("div", {class: "line-typed"}, (d.from_photo ? "read: " : "typed: ") + it.line)),
      h("td", {class: "c-ja"}, j ? [h("div", {class: "prod"}, j.name), h("div", {class: "comp"}, "Drug code " + j.code + " \u00b7 pack " + j.pack + " \u00b7 MRP " + inr(j.mrp_inr))]
        : h("div", {class: "comp"}, it.status === "unresolved" ? "Not found in our brand list (about 254,000 names from around 2023), or we could not tell which brand it is. Check the spelling." : "\u2014")),
      h("td", {class: "c-status"}, h("span", {class: "stamp " + it.status}, LABEL[it.status] || it.status)),
      h("td", {class: "num c-unit", "data-l": "Per unit"}, b && b.unit_price_inr != null ? [h("span", {class: j ? "strike" : ""}, inr(b.unit_price_inr)), j && j.unit_price_inr != null ? [" ", h("span", {}, inr(j.unit_price_inr))] : null]
        : (!b && j && j.unit_price_inr != null ? h("span", {}, inr(j.unit_price_inr)) : null)),
      h("td", {class: "num c-month", "data-l": it.period_days && it.period_days !== 30 ? it.period_days + " days" : "Per month"}, money)));
    if (sub) {
      const notes = [...(it.checks || [])];
      if (it.per_day_assumed) notes.push("No dose given; the monthly figure assumes one a day.");
      else if (it.per_day != null && it.monthly_brand_inr != null) notes.push(fmtDay(it.per_day) + " \u00d7 " + it.period_days + " days" + (it.days ? " (the course you typed)" : "") + ": " + inr(it.monthly_brand_inr) + " \u2192 " + inr(it.monthly_ja_inr) + ".");
      tb.append(h("tr", {class: "sub"}, h("td", {}), h("td", {colspan: 5}, h("ul", {class: "notes"}, notes.map((n) => h("li", {}, n))))));
    }
  });
  if ((d.skipped || []).length) tb.append(h("tr", {class: "sub"}, h("td", {}), h("td", {colspan: 5}, h("ul", {class: "notes"},
    h("li", {}, "Skipped " + d.skipped.length + (d.skipped.length === 1 ? " line" : " lines") + " with no medicine name we can read (Latin letters) or over the 15-line limit: " + d.skipped.join(" \u00b7 "))))));
  const t = d.total || {}; const tot = $("#total"); tot.replaceChildren();
  if (t.monthly_brand_inr > 0) {
    const pct = Math.round(100 * t.monthly_saving_inr / t.monthly_brand_inr);
    const per = t.periods || [30];
    const lbl = per.length === 1 && per[0] === 30 ? "Each month, for the lines marked Same" : "For the lines marked Same (30 days, or the course length you typed)";
    tot.append(h("span", {class: "lbl"}, lbl), h("span", {class: "fig"}, h("span", {class: "strike"}, inr(t.monthly_brand_inr)), " \u2192 ", inr(t.monthly_ja_inr)),
      h("span", {class: "lbl"}, "You save"), h("span", {class: "big"}, inr(t.monthly_saving_inr) + " (" + pct + "%)"),
      h("span", {class: "sm"}, "Brand prices are 1mg list prices from around 2023; Jan Aushadhi MRPs are current. Lines marked Check, as-needed lines and lines where Jan Aushadhi is not cheaper are not counted."));
  } else {
    const its = d.items || [], same = its.filter((x) => x.status === "same");
    tot.append(h("span", {class: "sm"}, same.length && same.every((x) => x.generic) ? "These lines are already generic names, so there is no brand price to compare. Ask for them by name at a Kendra; the Jan Aushadhi price is shown per unit."
      : same.length ? "The lines marked Same have no brand price to compare here (generic names, as-needed lines, or Jan Aushadhi is not cheaper), so there is no total."
      : "No line has an exact Jan Aushadhi equivalent, so there is no saving to show."));
  }
  $("#result-meta").textContent = (d.ms / 1000).toFixed(1) + " s \u00b7 " + d.mode + (d.cost_usd ? " \u00b7 $" + d.cost_usd.toFixed(4) + " model cost" : "");
  $("#trace").textContent = (d.trace || []).map((s) => JSON.stringify(s)).join("\n");
  $("#result").hidden = false;
}

function fmtDay(n) { if (n > 0 && n < 0.2) return "once a week"; if (n === 0.5) return "\u00bd a day"; return (Number.isInteger(n) ? n : n.toFixed(1)) + " a day"; }

// keep the last typed result across reload and Back (this tab only; photos are never kept)
try {
  const s = JSON.parse(sessionStorage.getItem(SAVED) || "null");
  if (s && s.d && Array.isArray(s.d.items)) { $("#rx-text").value = s.text; $("#example-note").textContent = ""; render(s.d); }
} catch (_) {}
