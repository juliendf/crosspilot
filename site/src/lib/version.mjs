/**
 * The latest *published* release, for the version badges in the landing nav
 * and the docs header. The source of truth for a published version is the
 * GitHub release, not package.json.
 *
 * Fallbacks: APP_VERSION (set by CI or a local override), then the project
 * version in frontend/package.json (single source of truth), then 0.0.0.
 * A network failure or a repo with no releases must never fail a build.
 */

import { readFileSync } from "node:fs";

const RELEASES_URL = "https://api.github.com/repos/juliendf/crosspilot/releases/latest";

let cached;

async function fetchLatestRelease() {
  try {
    const res = await fetch(RELEASES_URL, {
      headers: { accept: "application/vnd.github+json" },
      // Unauthenticated GitHub API; never hold a build hostage to it.
      signal: AbortSignal.timeout(5000),
    });
    if (!res.ok) return null;
    const tag = (await res.json())?.tag_name;
    // Tags are `v<x.y.z>`; the badge already adds the v.
    return tag ? tag.replace(/^v/, "") : null;
  } catch {
    return null;
  }
}

/** Project version from frontend/package.json, or null when unreadable. */
function packageVersion() {
  try {
    const manifest = new URL("../../../frontend/package.json", import.meta.url);
    const version = JSON.parse(readFileSync(manifest, "utf8")).version;
    return typeof version === "string" && version.trim() ? version.trim() : null;
  } catch {
    return null;
  }
}

export async function appVersion() {
  cached ??= (await fetchLatestRelease()) || process.env.APP_VERSION || packageVersion() || "0.0.0";
  return cached;
}
