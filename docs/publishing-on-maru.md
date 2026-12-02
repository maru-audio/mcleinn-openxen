# Publish the OpenXen hardware listing

> Draft integration: the latest published CLI, `maruaudio@0.0.11`, does not yet
> recognize hardware listings. Before merging, update the development dependency
> to the first released version supporting `family: hardware`, install it to
> generate `package-lock.json`, and verify `npm run maru:check`. The commands below
> describe that supported release; they are not a claim that 0.0.11 can publish
> this hardware manifest. Maru's website also needs its hardware publishing update.

Find the project at [OpenXen on Maru](https://maru.audio/hardware/@mcleinn/openxen).
Visit the [Maru homepage](https://maru.audio) or [publish on Maru](https://maru.audio/publish)
for the publishing entry points.

The optional Maru tools publish the hardware page and its guide. They do not build
firmware, upload hardware files, or publish this npm project. The manifest is
`.maru/listing.json`; the About document is `docs/maru-guide.md`.

The commands explicitly target **mcleinn/openxen on main**. Running them from the
Maru fork never creates a second listing under `@maru-audio`. Maru reads committed
files from GitHub, not uncommitted changes from your computer. Merge this change
upstream before publishing, and push later guide changes to main first.

## Publish by hand

Install Node.js 22.12 or newer (Node 24 is suitable), then:

```sh
npm ci --ignore-scripts
npm exec -- maru login
npm run maru:check
npm run maru:publish
npm run maru:status
```

The exact `maruaudio` version is a development dependency. Before merging this
integration, install the supported version and commit `package-lock.json`. These npm scripts use that local CLI. There is no global
install requirement. `maru:publish` validates before asking Maru to read main;
`maru:status` only reads the result. No website release is needed for later guide
updates once the hardware listing support is live on Maru.

Sign in to Maru and link the GitHub account that owns `mcleinn/openxen` at
[Connections](https://maru.audio/account/connections). The first authorized
publication claims the existing community identity and updates the same hardware
record. It does not create another device.

**Current permission boundary:** Maru's publisher accepts the linked owner of a
personally owned GitHub repository. Collaborator write permission alone does not
let another person's Maru account publish this listing. Adding a maintainer credit
does not change that rule for personally owned repositories. A collaborator can
edit and push the guide; the owner then publishes, or opts into the CI delegation
below. Do not share an interactive Maru login with collaborators.

## Optional CI: inactive until the owner enables it

`docs/maru-listing.workflow.yml.example` is a template outside GitHub's workflow
directory. It registers no workflow and runs no job. This pull request does not
enable Actions publishing, set repository variables or create credentials.

To enable it deliberately:

1. The repository owner creates a Maru access token at
   [Access tokens](https://maru.audio/account/tokens), with only `listings:publish`.
   Add it as the upstream repository's Actions secret `MARU_TOKEN`. GitHub's
   `GITHUB_TOKEN` is not a Maru credential.
2. Copy the template to `.github/workflows/maru-listing.yml`, review it, then
   commit and push that file to the upstream main branch.
3. Use the workflow's manual Run workflow action for the first publication.
   No enablement variable is required.

Adding the workflow file enables publishing by default for the upstream
repository. The optional `MARU_LISTING_ENABLED` repository variable is an off
switch: set it to `false` in GitHub Settings → Secrets and variables → Actions →
Variables to skip the job before a runner starts. Leave it unset or set it to
`true` to run normally. Revoke the Maru token to end its authority.
See [GitHub's job condition documentation](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-jobs-with-conditions).

When enabled, a relevant push to main or a manual run uses the owner's limited
Maru token. This lets editors' merged changes reach the same listing without
requiring each editor to own the upstream GitHub account. The job reads current
main, so intermediate queued runs converge on the latest committed guide. Maru
limits reads to one per repository per minute and ten per account per hour; after
a rate-limit refusal, wait before manually rerunning.

There is no pull-request trigger. Forks fail the repository condition. The
workflow runs only the locked CLI, validates the manifest, and asks Maru to read
upstream; it does not build the instrument. Action versions are pinned to commits.

## Update the tools

To deliberately update the CLI and its lockfile:

```sh
npm install --save-dev --save-exact maruaudio@VERSION --ignore-scripts
npm run maru:check
```

Use a version whose listing validator supports `family: hardware`. If the CLI
reports an unknown family, update to a supported release rather than changing the
manifest to plugins. Server-side hardware support must also be live before the
first publication can complete.
