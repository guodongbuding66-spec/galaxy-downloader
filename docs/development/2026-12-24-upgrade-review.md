# 2026-12-24 reliability and workbench upgrade

The repository was reviewed from production-source baseline `b294fca2eaaa818ce14f15581590ec8f4ef28ec1` by three independent QA tracks before release. Tests use controlled, synthetic data; an application test does not authorize downloading media or validate external service availability.

## Reference project research

The public Star list was scanned for relevant references rather than merging code from competing projects. In particular:

- [VidBee](https://github.com/nexmoe/VidBee) (MIT): unified task history, explicit queue lifecycle (pause/resume/retry) and locally controlled processing. Galaxy keeps parse history separate from successful downloads.
- [Captae](https://github.com/sol1560/Captae) (AGPL-3.0): desktop/browser extension handoff and organized local output. Design reference only; no source or assets imported.
- [Filee](https://github.com/KnifeLemon/Filee) (MIT): offline processing and clear input-to-output workflow, with the original file preserved.
- [aria2](https://github.com/aria2/aria2) (GPL-2.0): explicit transfer status and resumability. This cycle validates HTTP response ranges/validators and does not invent resumability when the origin declines it.
- [Playwright](https://github.com/microsoft/playwright) (Apache-2.0) and [axe-core](https://github.com/dequelabs/axe-core) (MPL-2.0): isolated browser scenarios and accessible interactions. Automated checks are not substitutes for actual device validation.

No third-party implementation or visual assets were copied. Existing dependency and license responsibilities remain unchanged.

## Release boundaries

The web frontend and its first-party media/installer relays, the separately deployed container backend, the browser extension package, and the Local Engine desktop installer are distinct release surfaces. GitHub main source version is not proof that every binary or backend deployment is live. The web site's minimum and installer URL stay pinned to the verified published 0.15.2 Windows ZIP; the development source has a different version. Verify the deployed web build's `/build-info.json` commit/tree against the reviewed revision before declaring publication successful.

## Security and verification follow-up

- The production JavaScript lockfile moves Next.js from 16.4.0 to the patched 16.4.5 (GHSA-2464-fhr4-w9xw, GHSA-673q-mjm6-r5xr, GHSA-p3m5-59mp-jv5r). The follow-up full audit also identified seven moderate Next.js advisories patched by 16.4.5 and two semver advisories (fixed in 6.3.2 / 7.8.6), now included in the lock. The canonical dependency manager is pnpm, as declared in package.json and used by CI. The older npm lockfile is not the CI build input.
- Local Engine source moves Pillow to 13.x and removes four Windows build-time downgrades. The dependency audit dropped from 43 findings to one unfixed medium-severity [CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) (ImageMath arithmetic). Keep the audit unsuppressed. No ImageMath call was found in the application or the installed dependency Python sources; synthetic image, QR and document tests passed with ImageMath imports prohibited. This is a reachability observation, not a patch to Pillow or a desktop release clearance. Pillow is not in the hosted website's JavaScript runtime.
- The automatic container live smoke validates the fixed CC0 flower fixture using actual Docker HTTP parsing and transfer, and marks other platform live checks NOT_TESTED. Local deterministic regressions remain separate. No external third-party streams are used for acceptance.
- Real Chromium tests cover six locales at 1280×800, 390×844 and 320×568. This is not a real-device or complete deep-page translation audit. The collection workbench controls, validation, export/report labels and statuses have now been translated into the six supported languages; the rest of the deep-page translation audit remains incomplete.

- Desktop queue source prevents a timed-out bridge callback from later submitting or cancelling a task. This source-level fix has independent concurrent retry regression coverage; it is not a published native installer.
