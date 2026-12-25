# Changelog

*[Deutsche Fassung](CHANGELOG.de.md)*

All notable changes. The format loosely follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versioning follows
[SemVer](https://semver.org/).

The analysis version (`ANALYSIS_VERSION` in `app/core.py`) goes up whenever a
measurement or a verdict changes. That invalidates cache and result index, so
that no stale verdicts are served after an update.

## [1.3.0] – 2026-12-25

The analysis version goes up to 14: null test, loudness of a section, speed
stability, energy distribution and the handling of silence now measure
differently. Scan results and the result index are recomputed once.
`RENDER_VERSION` goes up to 5.

### Fixed

Data loss

- `-o`, `--residual` and `--csv` overwrote an input file when the target pointed
  to it, through links and relative paths as well. The call now stops before
  anything is written
- On start the result index emptied and deleted an existing file named
  `.schreibprobe`

Measurements and verdicts

- Null test: it compared the mono sum. Swapped channels therefore counted as
  bit-identical, and with stereo in opposite phase it gave up. It now measures
  every channel and arrives at the same value as the residual. With wide stereo
  the null depth therefore comes out slightly shallower than before
- Null test and residual: a long pause in the middle of the file led to an
  arbitrary offset and “no common origin”
- Loudness and peak level of a section still included audio beyond its end
- Comparison: with files of different length an identical beginning showed
  differences of up to 38 dB. A loud passage in only one of them also shifted
  the whole difference and the offset that was found
- Digital silence counted as full bandwidth up to the Nyquist frequency. It now
  has its own pattern (`stille`) and no bandwidth; a transcode with a long pause
  is recognised as one again
- Energy distribution: bins just below a band limit counted in the band above
- Speed stability: a fluctuation around 6 Hz lost up to a quarter of its value
  between wow and flutter
- The end of a recording that no longer filled a whole FFT window was missing
  from image and report

Image

- Difference view: narrow spots where A is quieter than B disappeared
- The subtitle sometimes gave a different band edge than the report

Web interface and API

- A late answer from the null test, the residual or the impulse scan ended up
  with the pair of files selected in the meantime, including the offset for A/B
  listening
- After a loading error the image of the previous file could still be saved
- Switching to single analysis left the comparison image in place
- A/B listening: the sample-accurate offset was rounded to milliseconds
- If a file was replaced during a comparison, the old figures were served for the
  new version
- Measurements alone, requested through the API, never triggered the cache
  clean-up

Command line

- `--scan --json` appended text to the JSON when combined with `--csv` or
  `--prune`
- `--quiet` still printed the results of `--lowfreq`, `--wow`, `--sweep` and
  `--clicks`
- Scans with `--seconds 5.1` and `5.9` shared one result

Publishing

- The image received its tags before it was checked that it starts on both
  platforms

### Changed

- If an output requested with `--null` or `--residual` is missing, the exit code
  is 1 instead of 0, and the message goes to standard error
- FastAPI 0.165.0, uvicorn 0.55.0, numpy 2.5.5 and python-multipart 0.0.34; all
  measurements give the same results as before. FastAPI now pulls in
  `opentelemetry-api`; the image does not send any data with it

## [1.2.0] – 2026-12-25

The analysis version goes up to 13: bandwidth, verdicts on upsampled files,
the impulse scan and steady tones now measure differently. Scan results and the
result index are recomputed once. `RENDER_VERSION` goes up to 4.

### Fixed

Measurements and verdicts

- Signal bandwidth: with a noise floor above about −93 dB it was always given as
  the Nyquist frequency. The smoothing padded the edge with zeros, and 0 dB is
  full level
- A 96 kHz recording in 192 kHz was reported as a possible transcode instead of
  as upsampled; the same went for sources at 176.4 and 192 kHz
- A flawless file with one dull passage was listed in the scan with the edge of
  that passage instead of its own bandwidth
- The window and column count of the image shifted the reported band edge, and
  in a comparison so did the length of the other file
- Impulse scan: at sample rates from 8 to 24 kHz clicks were missed and the
  report said there were none. The window lasted too long there, so every event
  counted as too wide. Nothing changes from 44.1 kHz upwards
- Steady tones: a tone between two bins and on a boundary of the 25 Hz raster
  fell into two halves and was not reported
- Tone sequence: after a leading reference tone the first step was missing
- Null test: a copy with inverted polarity counted as “no common origin”. It is
  now recognised and the inversion is mentioned (new field `inverted`)
- Clipping: in a section, the rate per minute was based on the duration of the
  whole file, so a clipped passage slipped through
- Lossless formats: further PCM variants, one of the DSD variants, DST, WMA
  Lossless and MPEG-4 ALS counted as lossy
- Files shorter than the FFT window gave an empty image and a verdict about
  nothing; in a comparison they failed
- 7.1: the back and side channels were labelled the wrong way round
- ffmpeg rejected a start time below 0.0001 s

Image

- When zoomed, the log and mel axes often had no labels at all; the linear axis
  showed a mark at its upper end that lay beyond it (“20k” at 19.6 kHz)
- Time marks such as “0:60.0” or “0:59” instead of “1:00”
- File names with two dollar signs were typeset as a formula or gave error 500

Web interface and API

- A single file whose name is not UTF-8 answered the whole folder and every scan
  with error 500. It is now skipped and logged
- Login: with an umlaut in the user name or password nobody got in
- A media folder labelled “Uploads” was silently replaced by the upload folder
- A residual larger than `CACHE_MAX_MB` was deleted before it was delivered
  (error 500)
- Invalid paths and numbers with hundreds of digits gave error 500
- The image cache did not notice a version of the same size saved within the
  same second
- Scans without `?lang=` always answered in the default language instead of
  following `Accept-Language`
- Uploads: with a filter set, “all” also selected the hidden files, and deleting
  the selection removed them too
- Presets: after “Vinyl/tape” other views stayed limited to 10 to 2000 Hz
- After changing folders, a scan hit was looked up in the wrong folder; a late
  answer showed the contents of the previous folder
- Scan table: a broken file upset the sorting of text columns
- Permalinks lost alignment, difference image and difference range
- The same file could not be uploaded twice in a row
- Playback: after switching A/B, playing again started in the middle of the
  image; a null test on unrelated material changed the offset
- Ctrl+X switched A/B, Enter on a button also triggered a redraw
- `LOG_LEVEL` was documented but never passed on by `docker-compose.yml`

Command line and result index

- `--prune` deleted every foreign JSON file and every empty folder when
  `--index` pointed at some other folder. The index now only touches its own
  files
- If a file was replaced while being measured, the old result was kept for the
  new version
- `--compare` failed when the target folder was missing, and ignored
  `--no-image` and `--title`
- `--json` ignored `--clicks`, `--wow` and `--sweep`; they are now part of the
  report as `clicks`, `wowflutter` and `sweep`
- When `--lowfreq` or `--clicks` failed, the remaining measurements did not run
- A file name that is not UTF-8 ended the whole scan
- `--delete` without any way to answer (cron) ended in a traceback
- `--residual` created files only the current user could read

### Changed

- `-o` with several files is an error: each one overwrote the image of the
  previous one. Use `-d` for several files

## [1.1.2] – 2026-11-25

Analysis version (12) unchanged, the scan result index stays valid.
`RENDER_VERSION` goes up to 3: comparison images with a wrong time axis and
cached measurement results are recomputed once.

### Fixed

- Speed stability: the standard 3150 Hz test tone (and 1 kHz with stronger
  fluctuation) was rejected with “no sufficiently steady tone found” as soon
  as it carried some wow. The tone share was measured within a fixed ±3 bins,
  but the fluctuation spreads the tone's energy over several Hz. The window
  now grows with frequency (±1 %); at 315 Hz every reading stays the same,
  noise and music are still rejected
- A/B comparison: after offset compensation the version trimmed at the start
  kept its old start time and its image was stretched over the full duration.
  Time axis, drag-to-zoom and A/B listening were off by up to the offset
- A/B comparison: when zoomed, the difference image started at 0 s instead of
  at the selected section
- A frequency range with nothing in it (fmin above the Nyquist frequency, fmax
  below the start of the log axis) produced an image with a reversed
  frequency axis; there is now a clear message instead
- `nfft` had no upper bound: a single request with `nfft=2**30` allocated
  gigabyte-sized windows. Allowed values are now 32 to 65536
- Command line: with three files of the same name (`CD1/01.flac`,
  `CD2/01.flac`, `CD3/01.flac`) the third image overwrote the second
- Command line: `--delete`/`--delete-all` counted failed deletions as deleted
  and still exited with 0
- A damaged result index entry (valid JSON, but not an object) aborted the
  whole scan
- The image cache answered with error 500 when cleanup removed an image right
  between the check and the access
- Frequency response from a tone sequence: unlike the other measurements, its
  length was not capped at 900 s
- Speed stability: the carrier search was one bin off whenever a bin fell
  exactly on 25 Hz (the normal case for 30 s at 48 kHz)
- Stereo statistics: an abort while reading left an ffmpeg process running

## [1.1.1] – 2026-09-27

Analysis version (12) and `RENDER_VERSION` (2) unchanged: scan results,
the result index and the image cache stay valid, nothing is recomputed
after the update.

### Fixed

- A result card vanished again when the report arrived after it: whoever
  started the impulse scan, null test, residual, speed stability or frequency
  response measurement while the report was still being computed lost that
  result. The report now only replaces its own placeholder, and a report for
  an image that has since been replaced is dropped
- Sentences on the release page broke in the middle, because GitHub shows
  every line break of the changelog there

### Changed

- Pinned versions now come from pip-compile: `requirements.in` and
  `requirements-dev.in` state the lower bounds, `requirements.txt` and
  `requirements-dev.txt` hold the resolved versions and replace
  `requirements-lock.txt`. Dependabot resolves the whole set on every update,
  so packages that depend on each other stay in step – its first update had
  raised `pydantic-core` without `pydantic` and could not be installed
- Test and lint tools are pinned as well; a new pytest or ruff release no
  longer changes CI on its own
- numpy 2.5.3 and contourpy 1.4.0; every measurement gives the same result as
  before
- GitHub Actions on their Node 24 versions: `checkout` 7, `setup-python` 7,
  `upload-artifact` 7, `setup-qemu-action` 4, `setup-buildx-action` 4,
  `login-action` 4, `metadata-action` 6, `build-push-action` 7. Dependabot
  now bundles action updates into one pull request

### Added

- Every tag also creates its GitHub release page, taken from the matching
  section of both changelogs (English on top, German below). The
  *Release-Seite* workflow creates it by hand for older tags
- Probe of the release: pull requests that change the *Release* workflow, the
  Dockerfile or the pinned versions build the image for amd64 and arm64
  without publishing it and start both – arm64 emulated with QEMU. So far
  the arm64 image was never started, and a broken build only surfaced at
  the next tag. Started by hand, *Release* is now a probe as well; before, it
  published the current state of main as `latest`

## [1.1.0] – 2026-09-26

Analysis version unchanged (12): scan results and the verdicts on individual
files stay the same, the result index of the interface does not need to be
recomputed. The image cache is refilled once (new `RENDER_VERSION`). Command
line scans now file their results under the scanned folder instead of under
`cli` and therefore compute once more; `--prune` removes the old entries.

### Fixed

- `--cutoff` on the command line judged at the FFT size of the image (default
  2048) instead of the reference resolution 4096 and could therefore differ
  from the interface and from `--json`
- The band verdict reused an existing spectrum even when it came from a single
  channel or a different overlap
- The metrics of a comparison were recomputed as soon as only the display
  changed (difference range, difference view off, colour map, image size); they
  are now cached independently of it
- Residual and cache files are written through a temporary file of their own:
  an interruption or two simultaneous requests no longer leave a half-written
  file that would afterwards be served as valid
- The energy distribution counted the boundary frequencies twice, the shares
  added up to slightly more than 100 %
- The CSV export of the interface had two untranslated column headers
- `numpy>=2.0` as the minimum version: the speed stability measurement uses
  `np.trapezoid`, which did not exist before
- Uploads are checked while they arrive and written straight into the upload
  folder. Before, every file first landed completely on the container's tmpfs –
  that is, in memory – before the size limit applied
- Upload names with a leading dot were invisible and could not be deleted from
  the interface; uploads of the same name at the same time could overwrite each
  other
- Setting `AUTH_PASS` without `AUTH_USER` silently disabled authentication
- Images were cached as `public` for a day: behind the login, proxies were
  allowed to store them, and a changed file stayed stale in the browser. Now
  `private` with an `ETag`; the browser revalidates and gets a 304
- Symlinks leading out of a media folder showed up in the browser (and failed
  when opened) and were analysed by the scan; the same rule now applies
  everywhere
- NaN and infinity as parameters ended as a server error instead of a 400
- Every scan brought its own concurrency limit, playback had none at all: two
  scans and a few playbacks multiplied the number of ffmpeg processes
- The interface picked its language from the browser alone and ignored
  `LANG_DEFAULT`; now the server decides, as it does for the verdicts
- Errors when deleting uploads were swallowed by the interface
- Messages of the parameter check and some errors from the core were German
  only; so were the help and output of the command line
- The command line scan aborted completely on an unexpected error in a single
  file, and different scan folders shared one key in the result index

### Changed

- The impulse scan streams: ten minutes at 44.1 kHz need 31 MB instead of
  2.5 GB and run seven times as fast
- The residual is computed block by block: five minutes of 96 kHz stereo need
  630 MB instead of 3.1 GB. As documented, its length is capped at
  `max_seconds`, even if a longer `duration` is requested
- Image rows that cover several FFT bins show the loudest of them instead of a
  sample. At FFT 16384, 14 of 15 bins used to fall through the gaps, and a
  narrow tone was visible or not depending on where it sat. In return, noise
  looks somewhat brighter at large FFT sizes; the default view (FFT 2048,
  linear) is unchanged
- The band edge search is vectorised: same result, three times as fast – which
  noticeably speeds up the collection scan
- Report, null test, impulse scan, low end, speed stability and frequency
  response are cached, keyed only by the parameters that change the result.
  Before, every change of the colour map decoded the file five more times
- File access of the scan, the result index and the cache runs outside the
  event loop; the cache is pruned at most every 30 seconds
- The scan limit applies across all scans together (`SCAN_JOBS`), playback has
  its own (`MAX_STREAMS`)
- Image and CI install pinned versions from `requirements-lock.txt`;
  Dependabot keeps them, the actions and the base image up to date.
  `python-multipart>=0.0.18`

### Added

- A/B switching while listening in comparison mode (button or key `X`):
  playback continues at the same musical spot with the time offset compensated
  – sample-accurately once the null test has run
- Residual boost in dB directly in the interface
- Upload progress per file; the interface uploads files one at a time
- Result index cleanup: `POST /api/index/prune` and `--prune` remove entries
  of deleted, changed or no longer mounted files and of older analysis versions
- `--jobs` for the command line scan (default: half the CPU count)

## [1.0.1] – 2026-09-13

Analysis version unchanged (12).

### Fixed

- The result index only checked whether its folder could be created. An
  existing but read-only folder therefore counted as usable: the index reported
  itself active while discarding every entry, and every scan recomputed
  everything without anyone noticing. It now writes a test file at startup
- An unusable index path switched the index off entirely. It now falls back to
  `~/.cache/spectro/index` and writes a warning to the log

### Changed

- CI and release use `actions/checkout@v5` and `actions/setup-python@v6`

## [1.0.0] – 2026-09-12

First release. Analysis version 12.

### Included

- Spectrograms with linear, logarithmic and mel frequency axis, zoom in time and
  frequency, playback of the visible section
- Band edge analysis with steepness check, detection of upsampled files by the
  start of the stopband
- A/B comparison with difference view, automatic offset compensation, null test
  and audible residual including its breakdown
- Impulse scan with bass counter-check, low end analysis (rumble, mains hum),
  steady tone detection
- Measurements according to EBU R128, real bit depth, stereo metrics
- Speed stability from a test tone: speed deviation, wow and flutter
- Collection scan with result index and event stream, CSV export
- Web interface, HTTP API and command line tool, in German and English
- Upload management: select and delete in bulk, also from the CLI
- 226 tests, every test signal generated with ffmpeg, twelve of them interface
  tests in a real browser

### Calibrated on real material

The thresholds come from measurements on record and tape rips, idle recordings
of the capture chain and two encoder ladders of ten versions each from two
sources. [CALIBRATION.md](CALIBRATION.md) documents every number together with
the false conclusions behind it.

### Known limits

- Lossy sources without an encoder lowpass cannot be proven from the spectrum.
  Across two ladders, eight and nine of ten versions were detected. AAC 256
  band-limits at 96.9 % of the Nyquist frequency, where it cannot be told apart
  from a converter's anti-aliasing filter (CALIBRATION.md, sections 2 and 11)
- The thresholds are calibrated on a limited number of real recordings
