#!/usr/bin/env node
// Stamps deploy metadata into the HTML right before it is uploaded, so the
// footer always names the version and commit that is actually live and the
// header uptime counts from the real deploy time.
//
//   node scripts/stamp-build.mjs [--sha <sha>] [--deployed-at <iso>] [--tests <n>] <file.html>...
//
// Defaults: --sha from $GITHUB_SHA, --deployed-at from now, version from
// package.json. --tests is optional; when given, the "[TESTS: N PASSING]"
// badge is updated too.
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const REPO_URL = "https://github.com/chrispivonka/chrispivonka.com";
const FOOTER_RE = /<a\b[^>]*\bid="footer-commit-hash"[^>]*>[^<]*<\/a>/g;
const TESTS_RE = /\[TESTS: [^\]]*\]/g;
// Local scripts and stylesheets: src="js/x.js", href="css/x.css", with or
// without an existing ?v=. Absolute (http/https, //) URLs are left alone.
const ASSET_RE = /\b(src|href)="(?!https?:|\/\/)([^"?#]+\.(?:js|css))(?:\?v=[^"#]*)?"/g;

export function stampHtml(html, { version, sha, deployedAt, tests }) {
  const short = sha.slice(0, 7);
  const anchor =
    `<a href="${REPO_URL}/commit/${sha}" target="_blank" rel="noopener noreferrer" ` +
    `id="footer-commit-hash" data-deployed-at="${deployedAt}">v${version} · ${short}</a>`;
  let out = html.replace(FOOTER_RE, anchor);
  // Cache-bust local JS/CSS so browsers pick up a deploy straight away
  // instead of running yesterday's scripts against today's HTML.
  out = out.replace(ASSET_RE, (_m, attr, path) => `${attr}="${path}?v=${short}"`);
  if (tests !== undefined) {
    out = out.replace(TESTS_RE, `[TESTS: ${tests} PASSING]`);
  }
  return out;
}

function parseArgs(argv) {
  const opts = { files: [] };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--sha") {
      opts.sha = argv[++i];
    } else if (a === "--deployed-at") {
      opts.deployedAt = argv[++i];
    } else if (a === "--tests") {
      opts.tests = argv[++i];
    } else {
      opts.files.push(a);
    }
  }
  return opts;
}

function main() {
  const opts = parseArgs(process.argv.slice(2));
  const root = join(dirname(fileURLToPath(import.meta.url)), "..");
  const { version } = JSON.parse(readFileSync(join(root, "package.json"), "utf8"));
  const sha = opts.sha || process.env.GITHUB_SHA;
  if (!sha || !/^[0-9a-f]{7,40}$/i.test(sha)) {
    throw new Error(`stamp-build: need a commit sha (got "${sha}")`);
  }
  const deployedAt = opts.deployedAt || new Date().toISOString();
  if (Number.isNaN(Date.parse(deployedAt))) {
    throw new Error(`stamp-build: bad --deployed-at "${deployedAt}"`);
  }
  let tests;
  if (opts.tests !== undefined && opts.tests !== "") {
    if (!/^\d+$/.test(opts.tests)) {
      throw new Error(`stamp-build: bad --tests "${opts.tests}"`);
    }
    tests = Number(opts.tests);
  }
  for (const file of opts.files) {
    const before = readFileSync(file, "utf8");
    const after = stampHtml(before, { version, sha, deployedAt, tests });
    if (after !== before) {
      writeFileSync(file, after);
      console.log(`stamped ${file}: v${version} · ${sha.slice(0, 7)} @ ${deployedAt}`);
    }
  }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  main();
}
