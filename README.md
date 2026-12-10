# chrispivonka.com

[![Pipeline](https://github.com/chrispivonka/chrispivonka.com/actions/workflows/pipeline.yml/badge.svg?branch=main)](https://github.com/chrispivonka/chrispivonka.com/actions/workflows/pipeline.yml)
[![Release](https://img.shields.io/github/v/release/chrispivonka/chrispivonka.com?sort=semver)](https://github.com/chrispivonka/chrispivonka.com/releases/latest)
[![Website](https://img.shields.io/website?url=https%3A%2F%2Fchrispivonka.com&label=chrispivonka.com)](https://chrispivonka.com)
[![Last commit](https://img.shields.io/github/last-commit/chrispivonka/chrispivonka.com/main)](https://github.com/chrispivonka/chrispivonka.com/commits/main)
[![Open PRs](https://img.shields.io/github/issues-pr/chrispivonka/chrispivonka.com)](https://github.com/chrispivonka/chrispivonka.com/pulls)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

[![Bootstrap](https://img.shields.io/badge/Bootstrap-5-7952b3?logo=bootstrap&logoColor=white)](https://getbootstrap.com)
[![Notion](https://img.shields.io/badge/blog-Notion-000000?logo=notion)](infra/blog-webhook/SETUP.md)
[![AWS SAM](https://img.shields.io/badge/subdomains-AWS%20SAM-ff9900?logo=amazonaws&logoColor=white)](infra/)
[![npm](https://img.shields.io/badge/package%20manager-npm-cb3837?logo=npm)](https://www.npmjs.com)
[![AWS](https://img.shields.io/badge/hosted%20on-AWS%20S3%20%2B%20CloudFront-232f3e?logo=amazonwebservices)](https://aws.amazon.com)
[![Dependabot](https://img.shields.io/badge/dependabot-enabled-025e8c?logo=dependabot)](.github/dependabot.yml)
[![Conventional Commits](https://img.shields.io/badge/Conventional%20Commits-1.0.0-fe5196?logo=conventionalcommits&logoColor=white)](https://www.conventionalcommits.org)

Chris Pivonka's personal site: portfolio, resume, projects, a blog written in Notion, a contact
form, and two subdomains, a live 3D-printing lab and a cat camera.

| Site | What it is | Access |
| --- | --- | --- |
| [chrispivonka.com](https://chrispivonka.com) | The main site: home, projects, resume, contact | Everyone |
| [chrispivonka.com/blog/](https://chrispivonka.com/blog/) | Posts written in Notion | Everyone |
| `3dprinting.chrispivonka.com` | 3D Printing & Hardware Lab: live printer telemetry, camera and print requests | Google sign-in (allowlist); `AdminEmails` manage the queue |
| `kittycam.chrispivonka.com` | Kitty-Cam livestream | Google sign-in |

## Contents

- [Architecture](#architecture)
- [Repository layout](#repository-layout)
- [Getting started](#getting-started)
- [Scripts](#scripts)
- [Blog](#blog)
- [Testing](#testing)
- [CI/CD and releases](#cicd-and-releases)
- [Infrastructure](#infrastructure)
- [Contributing](#contributing)
- [License](#license)

## Architecture

```mermaid
flowchart LR
  visitor([Visitor]) --> cf[CloudFront] --> s3[(S3: site + blog)]
  visitor -- contact form --> ses[aws-ses-contact-form-handler<br/>API Gateway + Lambda + SES]
  notion[(Notion database)] -- webhook --> relay[blog-webhook Lambda] --> gh[Publish blog workflow]
  gh --> s3
  visitor --> sub[3dprinting / kittycam<br/>CloudFront + Lambda@Edge + S3]
  printer[[Bambu printer + publisher]] --> sub
```

- **Site:** static HTML, CSS and vanilla JavaScript with Bootstrap; there's no build step for the
  pages. The deploy stamps build info into them and syncs them to S3 behind CloudFront.
- **Contact form:** `js/contact-validation.js` validates and posts to the
  [aws-ses-contact-form-handler](https://github.com/chrispivonka/aws-ses-contact-form-handler) API.
- **Blog:** posts live in a Notion database; publishing one triggers a rebuild of `/blog/` (see
  [Blog](#blog)).
- **Subdomains:** each is a SAM stack of CloudFront, Lambda@Edge (Google OAuth 2 with PKCE) and
  S3, plus Lambda APIs. The 3D-printing lab gets live telemetry from a publisher next to the
  printer (`subdomains/3dprinting/publish-to-s3.py`, run in Docker).

## Repository layout

```
index.html, projects.html, resume.html, contact.html   The main site's pages
css/, js/, assets/, partials/   Styles, scripts, images and shared HTML fragments
scripts/
  deploy-site.sh       The main site's deploy
  deploy-subdomain.sh  A subdomain's SAM stack and pages: deploy-subdomain.sh 3dprinting|kittycam
  build-blog.mjs       Builds /blog/ from Notion
  publish-blog.sh      Builds and publishes the blog
  stamp-build.mjs      Stamps the commit and test results into the pages
  go-live.sh           Points the kittycam page at a new YouTube stream, no redeploy
  ci.sh                Extra CI check: spelling (codespell)
infra/
  3dprinting/, kittycam/   SAM stacks for the subdomains (with SETUP.md each)
  blog-webhook/            SAM stack: the Notion webhook relay (with SETUP.md)
subdomains/
  3dprinting/          The lab's pages, the printer publisher (Python, Docker) and camera relay
  kittycam/            The livestream page
__tests__/             Jest tests
```

## Getting started

### Prerequisites

| Tool | Version | Pinned in |
| --- | --- | --- |
| [Node.js](https://nodejs.org) | 26 | install the current release |
| [Python](https://www.python.org) | 3 | `npm run serve`; the 3D-printing publisher uses 3.15 (its `Dockerfile`) |
| [AWS SAM CLI](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html) | 1.x | only for subdomain work |

### Run the site locally

```sh
npm install
npm run serve        # http://localhost:8000
```

The Dev Container (`.devcontainer/`) has everything installed.

## Scripts

| Command | What it does |
| --- | --- |
| `npm run serve` | Serve the site at <http://localhost:8000> |
| `npm run lint` | ESLint on `js/` (no warnings allowed) |
| `npm test` | The Jest suite |
| `npm run blog:build` | Build `/blog/` from Notion (needs `NOTION_TOKEN` and `NOTION_DATABASE_ID`) |
| `npm run blog:preview` | Build the blog from the sample fixture, no Notion needed |
| `npm run audit` | `npm audit` at high severity |

## Blog

Posts are written in a Notion database. Setting a post's **Status** to **Published** sends a Notion
webhook to the `blog-webhook` relay (`infra/blog-webhook`), which triggers the **Publish blog**
workflow (`publish-blog.yml`). It rebuilds `/blog/` with `scripts/build-blog.mjs` and uploads it, so
a post is live within a couple of minutes. The workflow also runs on demand and when the builder
changes. Setup is in [infra/blog-webhook/SETUP.md](infra/blog-webhook/SETUP.md).

## Testing

- **Jest** (`__tests__/`): contact validation, the blog renderer and webhook relay, build stamping,
  the 3D-printing formatter, system status and the shared scripts.
- **Spelling:** `scripts/ci.sh` runs codespell.
- **Python:** ruff checks the 3D-printing publisher, and CI builds both Docker images.

## CI/CD and releases

CI and deploys come from the shared
[`chrispivonka/github-actions`](https://github.com/chrispivonka/github-actions) pipeline
(`.github/workflows/pipeline.yml`), which detects the languages in the repo and runs the matching
checks.

| Event | What happens |
| --- | --- |
| Pull request | PR title check, secret and vulnerability scans, workflow lint, `lint`, `test`, Python and Docker checks, then `scripts/ci.sh` |
| Merge to `main` | CI, then a release; `feat`, `fix`, `perf`, `refactor`, `revert` or breaking changes also deploy the site and both subdomains |
| Notion publish | `publish-blog.yml` rebuilds and uploads the blog |
| Manual run | Redeploy a release tag to production (rollback) |

- **There are no preview environments.** Merging to `main` is what goes live.
- PR titles must follow [Conventional Commits](https://www.conventionalcommits.org); the title
  decides whether a merge deploys.
- Dependabot opens weekly updates for npm, Docker images and GitHub Actions. Updates, majors
  included, merge themselves once the pipeline passes (`merge-when-green.yml`).

## Infrastructure

| Deployment | Script | Region | AWS role |
| --- | --- | --- | --- |
| `site` | `scripts/deploy-site.sh`: sync to S3, invalidate CloudFront | us-west-2 | the default deploy role |
| `3dprinting` | `scripts/deploy-subdomain.sh 3dprinting`: `sam deploy`, then the pages | us-east-1 | `PRINTING_DEPLOY_ROLE_ARN` |
| `kittycam` | `scripts/deploy-subdomain.sh kittycam`: `sam deploy`, then the page | us-east-1 | `KITTYCAM_DEPLOY_ROLE_ARN` |

AWS access uses OIDC roles that trust only this repository's `production` environment, so no keys
are stored. The bucket, distribution and hosted-zone IDs and the stream settings are secrets in that
environment. Each subdomain's one-time setup (certificates, OAuth app, hosted zone) is in its
`infra/*/SETUP.md`.

## Contributing

This is a personal site, but suggestions are welcome. Branch from `main`, keep pull request titles
in Conventional Commit form, and make sure `npm run lint` and `npm test` pass.

## License

MIT: feel free to use this as a template for your own portfolio.
