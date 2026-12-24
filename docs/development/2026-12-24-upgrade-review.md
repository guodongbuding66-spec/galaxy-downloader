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
