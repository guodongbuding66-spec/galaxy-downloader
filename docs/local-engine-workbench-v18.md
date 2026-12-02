# Local Engine 1.8 interface candidate

The native desktop shell is reorganized into tool navigation, a scrollable primary download workbench and a separately scrollable task/runtime rail. Existing widget variables, presenter callbacks, bridge, queues and download backends remain intact. Buttons contributed by desktop hooks are reflowed rather than duplicated. The existing advanced panel can expand without forcing the window offscreen.

The Web Dashboard uses the existing API-connected modules and IDs. A new final layout layer provides a five-metric task overview, primary download panel and recent jobs, readable text, independent sidebar scrolling, mobile horizontal navigation and hidden-view correctness. Existing skin variables remain in use. No new remote scripts or background network calls.

Release gate: native UI smoke on Windows at 100%, 125%, 150%, 200% scaling; 920x560 and 1440x900 viewport; every presenter entry, download preview, task queue controls; dashboard mobile and desktop Playwright tests; full prior website and extension tests. Do not increment the production engine VERSION or publish a release until the gates pass. This is a UI rewrite, not a replacement of yt-dlp/FFmpeg or existing persistence.

Native quick preview now keeps upstream caption and author, with a read-only text dialog, clipboard and TXT/MD export. At narrow window widths the queue moves below the download workspace; the three areas retain scrollbars. Release tests include HTTP asset serving and UI contract checks.
