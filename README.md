# FastVideoSplitter

Review short videos for still images, localized animation, slideshows and repeated motion. Inspect the motion map and timeline, then export the parts worth keeping.

![FastVideoSplitter showing the flashing overlay sample](layout.png)

## Run on Windows

Use Python 3.12 or newer, uv, and FFmpeg with ffprobe and libx264 on PATH. From this directory run

```powershell
uv run --locked fastvideosplitter samples
```

Omit `samples` to start empty. You can also pass individual files or folders. Folder imports include immediate MP4, MOV, MKV, AVI and WebM files.

## Review

1. Drop files or folders into the window and choose **Analyze all**. **Analyze current** scans only the selected video. Rescanning replaces existing edits after confirmation.
2. Filter the list by classification or click column headings to sort. Scroll horizontally for duration, unique seconds, stationary area and cycle count. Check filenames to flag them for review.
3. Toggle **Motion map** and **Grid** to see where the regional colour changed over the whole clip. Orange marks activity. Teal shows the changing area over time, scaled to the clip's peak. Purple marks the strongest repeating span.
4. Click the timeline or drag its playhead to seek. Scroll to zoom. Select a segment to jump to its start. Space toggles playback.

## Edit and export

- **Keep one loop** keeps only the first cycle. **Remove repeats** also keeps the introduction and ending. These commands replace the current segment list.
- **Split here** cuts at the playhead. **Merge next** retains the selected segment's keep state. Edit the two times in seconds and choose **Trim to range** to exclude the edges. **Reset to detected segments** restores the analysis.
- Checked ranges appear blue. Gray ranges are excluded. **Export kept segments** writes one H.264 MP4 per checked range with AAC audio when present. **Extract stills** saves each checked range's midpoint as a PNG.
- **Export visible videos** processes checked segments from analyzed files in the current filter. Filename flags only affect this operation through the Flagged filter. Use an empty destination and distinct source stems. FFmpeg refuses to overwrite existing files.
- Detection settings and dock layout persist in the user profile. File lists, flags and edits last for the session. Source files are unchanged.

## How detection works

FFmpeg averages each sample into a 16 × 16 RGB grid at the source's average rate, capped at 60 samples per second. NumPy measures tile variation, stable intervals, and large changes between holds. The detector compares active tile statistics at different time offsets. A repeat must show movement within cycles and substantially less variation between corresponding points in successive cycles. The defaults search 0.2–3 seconds with at least three cycles and a 90% match. Change the thresholds in **Detection settings** before scanning.

Unique duration counts the strongest repeating span once plus the rest of the video. Still and slideshow files without a loop show a dash. The match percentage measures relative agreement, not a probability. Localized repetitive motion can also come from genuine subjects. Camera shake, variable frame rates, tiny movements and compression can affect results. Review the suggested cuts before exporting.

## Verify

```powershell
uv run --locked pytest -q
uv run --locked ruff check src tests
```

The sample clips are six seconds each at 24 fps. The flashing overlay and repeating motion have twelve half-second cycles. The slideshow changes at two and four seconds. The moving edge stops at five seconds. The still has no motion.
