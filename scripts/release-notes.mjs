#!/usr/bin/env node
/**
 * Render the release notes for a tag from docs/CHANGELOG.md.
 *
 * Usage:
 *   node scripts/release-notes.mjs v0.2.0 docs/CHANGELOG.md > release-notes.md
 *
 * Prints the body of the matching `## [X.Y.Z]` section (Keep a Changelog),
 * without the version heading. Exits 1 when the section does not exist so a
 * release is never created with empty notes.
 */

import { readFileSync } from "node:fs";

const [, , rawTag, changelogPath = "docs/CHANGELOG.md"] = process.argv;

if (!rawTag) {
  console.error("usage: node scripts/release-notes.mjs <tag> [changelog]");
  process.exit(1);
}

const version = rawTag.replace(/^v/, "");
const lines = readFileSync(changelogPath, "utf8").split("\n");

const escape = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const heading = new RegExp(`^## \\[${escape(version)}\\](\\s|$)`);

const start = lines.findIndex((line) => heading.test(line));
if (start === -1) {
  console.error(`No "## [${version}]" section found in ${changelogPath}`);
  process.exit(1);
}

const nextHeading = lines.findIndex(
  (line, index) => index > start && /^## \[/.test(line),
);
const body = lines
  .slice(start + 1, nextHeading === -1 ? lines.length : nextHeading)
  .join("\n")
  .trim();

if (!body) {
  console.error(`The "## [${version}]" section in ${changelogPath} is empty`);
  process.exit(1);
}

process.stdout.write(`${body}\n`);
