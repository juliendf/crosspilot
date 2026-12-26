// @ts-check
import { defineConfig } from "astro/config";
import starlight from "@astrojs/starlight";
import { satteri } from "@astrojs/markdown-satteri";
import { baseLinks } from "./base-links.mjs";

/**
 * Where the site is served from.
 *
 * Defaults to the GitHub Pages project URL, which needs the repository name as
 * a base path. Set SITE_URL and SITE_BASE (SITE_BASE="" for a root domain) to
 * move to a custom domain without touching this file; the deploy workflow passes
 * them through from repository variables.
 */
const site = process.env.SITE_URL || "https://juliendf.github.io";
const base = process.env.SITE_BASE === undefined ? "/crosspilot" : process.env.SITE_BASE || "/";

const repo = "https://github.com/juliendf/crosspilot";

export default defineConfig({
  site,
  base,
  trailingSlash: "always",
  markdown: {
    // Docs write links as `/self-hosting/docker/`; this adds the base path.
    processor: satteri({ hastPlugins: [baseLinks(base)] }),
  },
  integrations: [
    starlight({
      title: "CrossPilot",
      description:
        "AI-powered Hyrox and CrossFit hybrid training in a single Docker container. Self-hosted, with your choice of AI backend.",
      logo: { src: "./src/assets/logo.svg", alt: "CrossPilot" },
      favicon: "/favicon.svg",
      social: [{ icon: "github", label: "GitHub", href: repo }],
      editLink: { baseUrl: `${repo}/edit/main/site/` },
      customCss: ["./src/styles/starlight.css"],
      // SiteTitle adds the release-version badge next to the site title.
      components: { SiteTitle: "./src/overrides/SiteTitle.astro" },
      sidebar: [
        {
          label: "Start here",
          items: [
            { label: "Why CrossPilot", slug: "start/why" },
            { label: "Quickstart", slug: "start/quickstart" },
            { label: "Your first workout", slug: "start/first-workout" },
            { label: "Privacy & data", slug: "privacy" },
          ],
        },
        {
          label: "Self-hosting",
          items: [
            { label: "Docker & PostgreSQL", slug: "self-hosting/docker" },
            { label: "AI providers", slug: "self-hosting/ai-providers" },
            { label: "Authentication & security", slug: "self-hosting/auth-and-security" },
            { label: "Reverse proxy & HTTPS", slug: "self-hosting/reverse-proxy" },
          ],
        },
        {
          label: "Architecture",
          items: [
            { label: "System architecture", slug: "architecture/overview" },
            { label: "Development & testing", slug: "architecture/development" },
          ],
        },
        {
          label: "Reference",
          items: [
            { label: "Environment variables", slug: "reference/environment" },
            { label: "API reference", slug: "reference/api" },
            { label: "Troubleshooting & FAQ", slug: "reference/troubleshooting" },
            { label: "Status & known limits", slug: "reference/limits" },
          ],
        },
        {
          label: "Project",
          items: [
            { label: "Releases", link: `${repo}/releases` },
            { label: "Changelog", link: `${repo}/blob/main/docs/CHANGELOG.md` },
          ],
        },
      ],
      head: [{ tag: "meta", attrs: { name: "theme-color", content: "#09090b" } }],
    }),
  ],
});
