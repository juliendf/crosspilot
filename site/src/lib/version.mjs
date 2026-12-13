/**
 * The latest *published* release, for the version badges in the landing nav
 * and the docs header. The source of truth is the GitHub release, not
 * package.json.
 *
 * Fallbacks: APP_VERSION (set by CI or a local override), then 1.0.0.
 * A network failure or a repo with no releases must never fail a build.
 */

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

export async function appVersion() {
  cached ??= (await fetchLatestRelease()) || process.env.APP_VERSION || "1.0.0";
  return cached;
}
