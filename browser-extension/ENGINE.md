# Browser download center (0.5.0)
- Existing toolbar still opens the page candidate browser; select 下载中心 to open the full extension workbench. Restricted browser pages fall back to the workbench.
- Direct public HTTP(S) file URLs use the browser download manager, not FFmpeg. The extension records only its own download IDs. No cookies are exported.
- Enhanced build: from repo root run `pnpm install --frozen-lockfile`, then `node browser-extension/build-enhanced.mjs`. Load `browser-extension/dist/chromium-enhanced` via chrome://extensions or edge://extensions, Developer mode, Load unpacked.
- Firefox development build: `node browser-extension/build-enhanced.mjs --firefox`; load manifest in about:debugging. Official signing and enhanced distribution are not included. Existing minimal Firefox packaging still works, without WASM.
- FFmpeg is packaged from the existing locked npm dependencies, loaded locally in an extension-page worker. 128 MiB input cap, single task, MP3/WAV/MP4, cancel by terminating worker. Keep workbench open during conversion and blob saving. No remote JS/WASM. Review FFmpeg license and source distribution obligations before public distribution.
- This is not a full browser port of yt-dlp. For platform pages, HLS/DASH manifests, large jobs, authenticated content, use the existing Galaxy Local Engine or web parser where supported. No DRM circumvention.
- Verify with authorized public direct media and local fixtures, including invalid URL, oversize, cancellation, audio-only and video files, and Chrome/Edge/Firefox. A real browser run is required before release.

## Post text and galleries
Video results expose upstream textContent/desc and supplementary images, with existing TXT/Markdown/ZIP/CBZ actions. The extension candidate browser exposes a user-triggered post-text panel, using visible detail selectors and clearly labeled metadata fallback. Image sources are upstream candidates, not guaranteed watermark-free. This change does not erase embedded watermarks or transcribe speech/OCR.

The enhanced extension also supports PNG frame capture at a user-selected timestamp from a local or directly accessible video. The result preserves any embedded watermarks; it does not reconstruct underlying pixels.

## Media lab and ASR
Smart frame sampling uses browser video decoding, a 9×8 dHash, and local JSZip. It approximates changes at 5–60 sample points (not every scene boundary); output uses 1920px long-edge JPEG. OCR is optional and runs locally with bundled Tesseract.js, English and Simplified Chinese data. To build it, install pinned npm packages into an isolated directory (see CI), set GALAXY_OCR_NODE_MODULES to that directory's node_modules and run build-enhanced.mjs. No runtime CDN or OCR upload. ASR uses the authenticated localhost Galaxy Headless service (127.0.0.1:17837), requiring installed ASR models and downloaded media in the managed media library. It supports TXT/SRT/VTT up to 5000 transcript segments. It does not send browser cookies or store the entered token. Actual browser and model testing required before release.

Strict Douyin/XHS static gallery fallback uses a matching post ID in publicly supplied JSON, prefers explicit source URLs, preserves URL signatures, rejects unrelated asset hosts, and returns no gallery if the post cannot be identified. This is not a guaranteed no-watermark resolver; platform live tests are required.

Extension 0.6.0: structured current-post data is read only on an explicit action. The post asset button submits up to 20 observed image URLs to the existing bounded download API, with no modification of watermark or URL signatures. When structured data is unavailable, the ordinary candidate picker remains available.

Batch content collection supports XLSX OpenXML workbooks as well as CSV, with inline string cells to avoid formula execution, plus TXT/Markdown inside archives. Explicit upstream download URLs are preferred over preview URLs when provided.

## Clear stream browser download
The enhanced extension now includes explicit HLS/DASH mode. It supports finished clear HLS with muxed TS or single-map fMP4, and static single-period DASH MP4 with explicit SegmentList (separate audio/video tracks are remuxed). It rejects protected/live/complex streams and caps aggregate bytes at 128 MiB and segments at 800 (plus initialization). No credentials, key fetching, remote code or DRM bypass. Highest compatible bandwidth is selected; actual codecs and browser FFmpeg compatibility must be tested. DASH SegmentTemplate, byte-range and advanced HLS are not supported yet.

DASH now also supports finite SegmentTemplate with inherited attributes, Number/Time/RepresentationID/Bandwidth expansion, fixed segment duration or SegmentTimeline with bounded repeat counts, including bounded r=-1. SegmentBase and mixed descriptors remain unsupported. The previous SegmentTemplate limitation is superseded by this paragraph.

The enhanced CI job includes a real Chromium extension/WASM smoke using four generated H.264/AAC fixtures (TS, fMP4, DASH SegmentList, DASH SegmentTemplate). The workflow verifies both tracks and duration with ffprobe and uploads output files and screenshots. This CI test is added but its successful execution must be verified before release.

## Optional native yt-dlp connector (Windows)
This is not browser-only yt-dlp. The extension can request the optional nativeMessaging permission and invoke the installed, narrow GalaxyNativeHost adapter. It only accepts status, public URL parse and allowlisted download quality; no cookies, arbitrary shell or custom endpoints. Start Local Engine; copy your extension ID from its workbench. In the extracted release directory run `powershell -File .\register-native-host.ps1 -Browser Chrome -ExtensionId YOUR_ID` (Edge uses `-Browser Edge`; Firefox uses `-Browser Firefox`). Register only your exact extension. To remove, use the same script with `-Unregister`. Local Engine must be running. Source tests and release packaging were added; actual Windows connector installation and browser interaction require CI and user-machine verification.

Verified locally: the exact Git blob versions of the native host and its initial unit test passed seven unit tests; a standalone Python native host process passed status, parse, download and rejection checks with a loopback fixture service. Added a subprocess test for CI and installer/uninstaller registry checks. This does not replace a real Windows browser/native host smoke test. Uninstall removes only registrations pointing to this installation's manifest.

ASR extension access now also uses Native Messaging instead of a direct browser fetch to Headless (which intentionally rejects browser Origin headers). Only fixed ASR/media/transcript routes are exposed, with optional user-entered Bearer token, validated media IDs, and bounded response size. Partial transcript output is labelled; full export remains available in Local Engine. The source-level API integration still requires real model/runtime smoke tests.
