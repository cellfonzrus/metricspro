// Writes a one-line-per-page score table for the job summary from the
// Lighthouse CI manifest, plus the timings behind any score under 90 so a
// failure says WHY without downloading the reports. Run from the repo root
// after `lhci upload`.
import { readFileSync } from "node:fs";
import path from "node:path";
const rows = JSON.parse(readFileSync("lighthouse-reports/manifest.json", "utf8")).filter((r) => r.isRepresentativeRun);
const pct = (n) => (n == null ? "–" : Math.round(n * 100));
const out = ["| Page | Performance | Accessibility | Best practices | SEO |", "|---|---|---|---|---|"];
const notes = [];
for (const r of rows) {
  const s = r.summary;
  const page = new URL(r.url).pathname;
  out.push(`| ${page} | ${pct(s.performance)} | ${pct(s.accessibility)} | ${pct(s["best-practices"])} | ${pct(s.seo)} |`);
  const low = Object.entries(s).filter(([, v]) => v != null && v < 0.9);
  if (!low.length) continue;
  const lhr = JSON.parse(readFileSync(path.join("lighthouse-reports", path.basename(r.jsonPath)), "utf8"));
  const a = lhr.audits;
  const timing = ["first-contentful-paint", "largest-contentful-paint", "total-blocking-time", "cumulative-layout-shift", "speed-index"]
    .map((k) => `${a[k]?.title ?? k}: ${a[k]?.displayValue ?? "?"}`).join(", ");
  const failing = Object.values(a).filter((x) => x.score != null && x.score < 0.9 && ["binary", "numeric", "metricSavings"].includes(x.scoreDisplayMode)).map((x) => x.title);
  notes.push(`- **${page}** (${low.map(([k, v]) => `${k} ${pct(v)}`).join(", ")}): ${timing}. Low audits: ${failing.slice(0, 8).join("; ")}`);
}
console.log(out.join("\n") + (notes.length ? "\n\n**Below 90:**\n" + notes.join("\n") : ""));
