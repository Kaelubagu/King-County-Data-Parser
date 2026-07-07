/* ============================================================================
 * King County eReal Property — Detail Page Parser  (BROWSER, v2)
 * ----------------------------------------------------------------------------
 * Open an eReal Property detail page, e.g.:
 *   https://blue.kingcounty.com/Assessor/eRealProperty/Detail.aspx?ParcelNbr=1991201050
 * Paste this whole script into the DevTools Console (F12 -> Console).
 *
 * v2: the page is ONE giant nested table. Section labels and grid data are
 * siblings in the same flattened cell stream — there is NO separate child
 * table per section (that was the v1 bug that left tax roll & sales empty).
 * This version flattens all leaf cells, finds each section by its header
 * label, and chunks the following cells into fixed-width rows using the
 * known, stable column names.
 *
 * All data here is public King County Assessor record; this only reads.
 * ========================================================================== */

(function () {
  "use strict";

  const TAXROLL_COLS = [
    "Account", "Valued Year", "Tax Year", "Omit Year", "Levy Code",
    "Appraised Land Value ($)", "Appraised Imps Value ($)",
    "Appraised Total Value ($)", "New Dollars ($)",
    "Taxable Land Value ($)", "Taxable Imps Value ($)",
    "Taxable Total Value ($)", "Tax Value Reason",
  ];
  const SALES_COLS = [
    "Excise Number", "Recording Number", "Document Date", "Sale Price",
    "Seller Name", "Buyer Name", "Instrument", "Sale Reason",
  ];
  const REVIEW_COLS = [
    "Tax Year", "Review Number", "Review Type", "Appealed Value",
    "Hearing Date", "Settlement Value", "Decision", "Status",
  ];
  const SECTION_LABELS = [
    "PARCEL DATA", "LAND DATA", "BUILDING", "TAX ROLL HISTORY",
    "SALES HISTORY", "REVIEW HISTORY", "PERMIT HISTORY",
    "HOME IMPROVEMENT EXEMPTION",
  ];
  const SECTION_UP = SECTION_LABELS.map((s) => s.toUpperCase());

  const clean = (s) => (s || "").replace(/\s+/g, " ").trim();

  const parcelNbr =
    new URLSearchParams(location.search).get("ParcelNbr") ||
    (document.body.innerText.match(/Parcel\s*([\d-]+)/) || [])[1] ||
    "unknown";

  // Flatten leaf cells, KEEPING empties so fixed-width grids stay aligned.
  function flattenCells() {
    const out = [];
    document.querySelectorAll("td, th").forEach((td) => {
      if (td.querySelector("td, th")) return; // structural wrapper
      const a = td.querySelector("a");
      out.push({
        text: clean(td.textContent),
        href: a ? a.href : null,
      });
    });
    return out;
  }

  const cells = flattenCells();

  function findLabel(label, start) {
    const up = label.toUpperCase();
    for (let i = start || 0; i < cells.length; i++) {
      if (cells[i].text.toUpperCase() === up) return i;
    }
    for (let i = start || 0; i < cells.length; i++) {
      const t = cells[i].text.toUpperCase();
      if (t.indexOf(up) !== -1 && t.length < 40) return i;
    }
    return -1;
  }

  function nextSection(start) {
    let best = cells.length;
    SECTION_LABELS.forEach((l) => {
      const i = findLabel(l, start);
      if (i >= 0 && i < best) best = i;
    });
    return best;
  }

  function parseGrid(label, columns) {
    const sec = findLabel(label);
    if (sec < 0) return { columns: columns, rows: [] };
    const scanEnd = Math.min(sec + 6 + columns.length * 3, cells.length);
    let firstCol = -1;
    for (let i = sec + 1; i < scanEnd; i++) {
      if (
        cells[i].text.trim().toLowerCase() ===
        columns[0].trim().toLowerCase()
      ) {
        firstCol = i;
        break;
      }
    }
    if (firstCol < 0) return { columns: columns, rows: [] };
    const colset = new Set(columns.map((c) => c.trim().toLowerCase()));
    let dataStart = firstCol;
    while (
      dataStart < cells.length &&
      colset.has(cells[dataStart].text.trim().toLowerCase())
    ) {
      dataStart++;
    }
    const stop = nextSection(dataStart);
    const flat = cells.slice(dataStart, stop);
    const w = columns.length;
    const usable = Math.floor(flat.length / w) * w;
    const rows = [];
    for (let i = 0; i < usable; i += w) {
      const chunk = flat.slice(i, i + w);
      if (chunk.every((c) => c.text === "")) continue;
      const row = {};
      columns.forEach((col, j) => {
        row[col] = chunk[j].text;
        if (chunk[j].href) row[col + "_link"] = chunk[j].href;
      });
      rows.push(row);
    }
    return { columns: columns, rows: rows };
  }

  function parseKV(label, stopLabels) {
    const sec = findLabel(label);
    if (sec < 0) return {};
    let stop = cells.length;
    stopLabels.forEach((l) => {
      const i = findLabel(l, sec + 1);
      if (i >= 0 && i < stop) stop = i;
    });
    const seg = cells.slice(sec + 1, stop).filter((c) => c.text !== "");
    const out = {};
    for (let j = 0; j + 1 < seg.length; j++) {
      const k = seg[j].text;
      const v = seg[j + 1].text;
      if (
        k &&
        k.length < 50 &&
        SECTION_UP.indexOf(k.toUpperCase()) === -1 &&
        SECTION_UP.indexOf(v.toUpperCase()) === -1
      ) {
        if (!(k in out)) out[k] = v;
      }
    }
    return out;
  }

  const pdat = parseKV("PARCEL DATA", ["LAND DATA", "BUILDING"]);
  const ldat = parseKV("LAND DATA", ["BUILDING", "TAX ROLL HISTORY"]);

  const result = {
    parcelNumber: parcelNbr,
    sourceUrl: location.href,
    retrievedAt: new Date().toISOString(),
    parcelData: {
      Parcel: pdat["Parcel"] || "",
      Name: pdat["Name"] || "",
      "Site Address": pdat["Site Address"] || "",
      Jurisdiction: pdat["Jurisdiction"] || "",
      "Property Type": pdat["Property Type"] || "",
      "Property Name": pdat["Property Name"] || "",
      "Legal Description": pdat["Legal Description"] || "",
    },
    landData: {
      "Present Use": ldat["Present Use"] || "",
      "Land SqFt": ldat["Land SqFt"] || "",
      Acres: ldat["Acres"] || "",
      Zoning: ldat["Zoning"] || "",
      "Highest & Best Use As If Vacant":
        ldat["Highest & Best Use As If Vacant"] || "",
    },
    taxRollHistory: parseGrid("TAX ROLL HISTORY", TAXROLL_COLS),
    salesHistory: parseGrid("SALES HISTORY", SALES_COLS),
    reviewHistory: parseGrid("REVIEW HISTORY", REVIEW_COLS),
  };

  console.log("%c[eRealProperty v2] Parsed", "font-weight:bold", result);
  console.log(
    "Tax rows:", result.taxRollHistory.rows.length,
    " Sales rows:", result.salesHistory.rows.length
  );

  function toCSV(grid) {
    if (!grid.columns.length) return "";
    const esc = (s) => `"${String(s == null ? "" : s).replace(/"/g, '""')}"`;
    const lines = [grid.columns.map(esc).join(",")];
    grid.rows.forEach((r) =>
      lines.push(grid.columns.map((c) => esc(r[c])).join(","))
    );
    return lines.join("\n");
  }
  function download(name, content) {
    const b = new Blob([content], { type: "text/plain" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(b);
    a.download = name;
    a.click();
  }

  const old = document.getElementById("kc-er-panel");
  if (old) old.remove();
  const p = document.createElement("div");
  p.id = "kc-er-panel";
  p.style.cssText =
    "position:fixed;top:12px;right:12px;z-index:999999;width:340px;" +
    "background:#15202b;color:#e8eef4;font:12px/1.45 system-ui;padding:14px;" +
    "border-radius:8px;box-shadow:0 6px 24px rgba(0,0,0,.45)";
  p.innerHTML =
    '<div style="display:flex;justify-content:space-between;align-items:center">' +
    '<strong style="color:#6fc3ff">eRealProperty ' + parcelNbr + "</strong>" +
    '<button id="kcx" style="background:#33455a;color:#fff;border:0;' +
    'border-radius:4px;padding:2px 8px;cursor:pointer">×</button></div>' +
    '<p style="margin:8px 0;opacity:.8">Tax rows: ' +
    result.taxRollHistory.rows.length + " | Sales rows: " +
    result.salesHistory.rows.length + "</p>" +
    '<button id="kcj" style="width:100%;margin:4px 0;background:#2f6f4f;' +
    'color:#fff;border:0;border-radius:4px;padding:7px;cursor:pointer">' +
    "Copy full JSON</button>" +
    '<button id="kct" style="width:100%;margin:4px 0;background:#3a5a8c;' +
    'color:#fff;border:0;border-radius:4px;padding:7px;cursor:pointer">' +
    "Download Tax Roll CSV</button>" +
    '<button id="kcs" style="width:100%;margin:4px 0;background:#3a5a8c;' +
    'color:#fff;border:0;border-radius:4px;padding:7px;cursor:pointer">' +
    "Download Sales CSV</button>";
  document.body.appendChild(p);
  document.getElementById("kcx").onclick = () => p.remove();
  document.getElementById("kcj").onclick = () =>
    navigator.clipboard.writeText(JSON.stringify(result, null, 2));
  document.getElementById("kct").onclick = () =>
    download(parcelNbr + "_taxroll.csv", toCSV(result.taxRollHistory));
  document.getElementById("kcs").onclick = () =>
    download(parcelNbr + "_sales.csv", toCSV(result.salesHistory));

  window.__kcResult = result;
  return result;
})();
