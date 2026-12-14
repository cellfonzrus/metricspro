// Writes a one-line-per-page score table for the job summary from the
// Lighthouse CI manifest. Run from the repo root after `lhci upload`.
import { readFileSync } from "node:fs";
const rows = JSON.parse(readFileSync("lighthouse-reports/manifest.json", "utf8"));
const pct = (n) => (n == null ? "–" : Math.round(n * 100));
const out = ["| Page | Performance | Accessibility | Best practices | SEO |", "|---|---|---|---|---|"];
for (const r of rows) {
  const s = r.summary;
  out.push(`| ${new URL(r.url).pathname} | ${pct(s.performance)} | ${pct(s.accessibility)} | ${pct(s["best-practices"])} | ${pct(s.seo)} |`);
}
console.log(out.join("\n"));
