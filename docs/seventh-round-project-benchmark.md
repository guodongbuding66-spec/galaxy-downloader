# Seventh-round project benchmark and acceptance scope

The account's 100 most recently starred public repositories were read on 2026-12-24. Relevant repositories informed design decisions; a star is **not** a request to install or execute the repository, and a source-code license does not license its users' media. No third-party source code or dependencies were added by this round. The references below are design references, not an endorsement or a claim of feature parity.

| Reference | License | Galaxy improvement / decision |
| --- | --- | --- |
| [Filee](https://github.com/KnifeLemon/Filee), [react-dropzone](https://github.com/react-dropzone/react-dropzone) | MIT, MIT | Preserve completed files when another picker/drop is rejected; accessible append/remove/focus; cancelable, retryable ZIP with actual byte verification. The browser converter's supported formats and codecs remain explicitly bounded. |
| [TanStack Table](https://github.com/TanStack/table) | MIT | Full batch receipt inspection, independent status/line filtering, pagination, and export of the filtered receipt without confusing acceptance with completion. |
| [Floating UI](https://github.com/floating-ui/floating-ui), [SmoothUI](https://github.com/educlopez/smoothui), [react-awesome-button](https://github.com/rcaferati/react-awesome-button) | MIT | Make controls responsive and usable before adding decorative motion. Fix the mobile theme portal outside the modal focus trap, desktop menu keyboard navigation, and focus when crossing the mobile breakpoint. Native mobile theme control stays within the modal. Existing reduced-motion preferences are respected. |
| [changedetection.io](https://github.com/dgtlmoon/changedetection.io) | Apache-2.0 | Local, explicit comparison of two exported collection snapshots. Added, removed, changed, unchanged and uncertain/failure states are distinct. No unattended crawling, notification system or remote upload is introduced. |
| [Playwright](https://github.com/microsoft/playwright), [axe-core](https://github.com/dequelabs/axe-core) | Apache-2.0, MPL-2.0 | Playwright actual Chromium interaction and keyboard/focus/viewport assertions complement unit tests; this is not a claim of an automated axe audit or certification against WCAG. |
| [Openverse](https://github.com/WordPress/openverse) | MIT | Useful as an openly licensed asset discovery reference. Its [terms](https://github.com/WordPress/openverse/blob/main/documentation/terms_of_service.md) state that Openverse does not verify the license of every work; a result is not proof of rights. No new Openverse downloader or platform-verification claim without an independent, lawful source/license and complete-file test. |

## Release gates

- Use fixtures rather than unknown or protected media. No access restriction bypass, credentials, local-device access, or downloads of unverified content in tests.
- Prove failure cases before repairs, re-run across actual browser interactions, and require the full regression suite, build, lint, and standard hosted CI on the exact candidate.
- UI/bridge acceptance is not completed download: a missing mutation response is an uncertain state and must not trigger automatic re-submission to another endpoint. The local engine is separately tested; a browser mock is not a real local desktop install.
- Desktop distribution remains independently gated by dependency security and actual Windows installation/operation acceptance; do not infer it from web acceptance.
- No visual-effects library was added. Accessibility, layout bounds, real response progress, and correct state transitions take precedence over motion.
