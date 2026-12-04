/**
 * @jest-environment node
 */
import { stampHtml } from "../scripts/stamp-build.mjs";
import { formatUptime } from "../js/scripts.js";

const SHA = "906a674a1b2c3d4e5f60718293a4b5c6d7e8f901";
const HTML = `<footer><a href="https://github.com/chrispivonka/chrispivonka.com" target="_blank" rel="noopener noreferrer" id="footer-commit-hash">local build</a></footer>
<span>[TESTS: 196 PASSING]</span>`;

describe("stampHtml", () => {
  const opts = { version: "2.1.0", sha: SHA, deployedAt: "2026-12-04T16:00:00.000Z" };

  it("writes the version, short sha, commit link and deploy time into the footer", () => {
    const out = stampHtml(HTML, opts);
    expect(out).toContain(">v2.1.0 · 906a674</a>");
    expect(out).toContain(`href="https://github.com/chrispivonka/chrispivonka.com/commit/${SHA}"`);
    expect(out).toContain('data-deployed-at="2026-12-04T16:00:00.000Z"');
  });

  it("restamps an already stamped footer instead of nesting", () => {
    const once = stampHtml(HTML, opts);
    const twice = stampHtml(once, { ...opts, version: "2.1.1" });
    expect(twice.match(/footer-commit-hash/g)).toHaveLength(1);
    expect(twice).toContain(">v2.1.1 · 906a674</a>");
  });

  it("updates the test badge only when a count is given", () => {
    expect(stampHtml(HTML, opts)).toContain("[TESTS: 196 PASSING]");
    expect(stampHtml(HTML, { ...opts, tests: 241 })).toContain("[TESTS: 241 PASSING]");
  });
});

describe("stampHtml asset cache-busting", () => {
  const opts = { version: "2.1.0", sha: SHA, deployedAt: "2026-12-04T16:00:00.000Z" };
  it("versions local scripts and stylesheets with the short sha", () => {
    const html = '<link rel="stylesheet" href="css/styles.css"><script type="module" src="js/scripts.js"></script>' +
      '<script src="./printing-loader.js?v=2.1.1"></script>';
    const out = stampHtml(html, opts);
    expect(out).toContain('href="css/styles.css?v=906a674"');
    expect(out).toContain('src="js/scripts.js?v=906a674"');
    expect(out).toContain('src="./printing-loader.js?v=906a674"');
  });
  it("leaves CDN and absolute URLs alone", () => {
    const html = '<script src="https://cdn.jsdelivr.net/x.js"></script><link href="//fonts.example/a.css">';
    expect(stampHtml(html, opts)).toBe(html);
  });
});

describe("formatUptime", () => {
  it("formats minutes and seconds", () => {
    expect(formatUptime(65_000)).toBe("uptime: 1m 5s");
  });
  it("includes hours and days once reached", () => {
    expect(formatUptime(((2 * 24 + 3) * 3600 + 4 * 60 + 5) * 1000)).toBe("uptime: 2d 3h 4m 5s");
  });
  it("never goes negative", () => {
    expect(formatUptime(-5000)).toBe("uptime: 0m 0s");
  });
});
