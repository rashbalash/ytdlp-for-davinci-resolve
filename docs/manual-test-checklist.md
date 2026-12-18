# Manual test checklist

## Pending owner verification

### Task 10: Resolve adapter against real Resolve Studio (plan Step 5, deferred)

Run in a throwaway project with a test timeline open, using a short local media file:

- [ ] Create bin `RF Test` under Master via `create_bin`; calling it again returns the same bin (no duplicate).
- [ ] `import_file` imports the clip into `RF Test` and the previously selected bin is current again afterwards.
- [ ] `apply_metadata` returns True; in the clip's Metadata panel `Description`, `Comments` and `Keywords` show the expected values (confirms these are valid field names; fix names in `metadata.py` if not).
- [ ] `place_at_playhead` puts the clip at the playhead on the lowest free track (video + audio), at the expected record frame.
- [ ] With V1/A1 occupied at the playhead, the clip lands on V2/A2; with every track busy, new tracks are added and used.
- [ ] Audio-only clip (`mediaType` 2) lands on an audio track only.
- [ ] `timelineFrameRate` (e.g. "23.976", "29.97 DF" projects) and `timelineDropFrameTimecode` read as assumed; drop-frame playhead maps to the right frame.
- [ ] With no timeline open, the "No timeline is open" message is returned and the clip stays in the bin.
- [ ] Delete the test bin, clips and timeline afterwards.
