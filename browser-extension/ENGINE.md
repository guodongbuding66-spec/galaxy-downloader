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
