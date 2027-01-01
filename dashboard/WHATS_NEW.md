# Publishing a What's new clip

The tour shows the three newest website releases. A new release version brings the sidebar notice back. Replacing a recording for the same release leaves dismissals intact.

1. Export a silent H.264 MP4 with fast start and a WebP poster. The preview area is 2∶1. Keep both files outside Git.
2. Upload the pair to the public media bucket under `commera/whatsnew/`, for example `gift-cards-v1.mp4` and `gift-cards-v1.webp`. Set the content types to `video/mp4` and `image/webp`, and use `Cache-Control: public, max-age=31536000, immutable`. Bump the suffix on both files for every replacement.
3. Check that both public URLs load without authentication and that the MP4 supports byte ranges. Map the website release version to the shared filename stem in [latestRelease.js](latestRelease.js).
4. Set `COMMERA_MEDIA_ORIGIN` to the public HTTPS origin in the dashboard build environment. Omit the path and keep upload credentials out of the build. Run `npm --prefix dashboard run build` from the repository root.

Open the tour from the sidebar or Settings → About to verify playback. The three English recordings have translated, animated previews for other languages. Those previews also work when the origin is unset or a clip fails to load.
