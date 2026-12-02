# Local Engine 1.8 interface candidate

The native desktop shell is reorganized into tool navigation, a scrollable primary download workbench and a separately scrollable task/runtime rail. Existing widget variables, presenter callbacks, bridge, queues and download backends remain intact. Buttons contributed by desktop hooks are reflowed rather than duplicated. The existing advanced panel can expand without forcing the window offscreen.

The Web Dashboard uses the existing API-connected modules and IDs. A new final layout layer provides a five-metric task overview, primary download panel and recent jobs, readable text, independent sidebar scrolling, mobile horizontal navigation and hidden-view correctness. Existing skin variables remain in use. No new remote scripts or background network calls.

Release gate: native UI smoke on Windows at 100%, 125%, 150%, 200% scaling; 920x560 and 1440x900 viewport; every presenter entry, download preview, task queue controls; dashboard mobile and desktop Playwright tests; full prior website and extension tests. Do not increment the production engine VERSION or publish a release until the gates pass. This is a UI rewrite, not a replacement of yt-dlp/FFmpeg or existing persistence.

Native quick preview now keeps upstream caption and author, with a read-only text dialog, clipboard and TXT/MD export. At narrow window widths the queue moves below the download workspace; the three areas retain scrollbars. Release tests include HTTP asset serving and UI contract checks.

Verification: the isolated Tk layout helper harness ran under Xvfb at 1440×900, 1280×720 and 920×560, plus callback and scroll checks (5 checks passed). The full source and packaged Windows UI are not verified. The browser workflow now uses the real dashboard assets with a local fixture API, 3 viewport sizes, navigation assertions and screenshot artifacts. GitHub workflow results are required for release; no production VERSION increment or main-branch merge has been performed.

Quick download stale-preview fix: changing the source URL invalidates already displayed previews and pending parse generations on native and Web Dashboard. A submitted task keeps its original URL but cannot reactivate the old preview after the URL changes. Native regression includes Tk variable trace and submission-state assertions.
