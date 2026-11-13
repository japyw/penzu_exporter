# Penzu Exporter (Enhanced for Google Docs & Obsidian)

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python: 3.8+](https://img.shields.io/badge/Python-3.8%2B-blue.svg)](https://www.python.org/)

A resilient, crash-proof, and pauseable Python exporter for Penzu journals. Built to safely back up hundreds or thousands of journal entries without losing progress, and format them for **Google Docs** and **Obsidian**.

---

## Background & Credits

Full credit for the original approach goes to:
- **[@leandrocassius](https://github.com/leandrocassius)** for the Python implementation [penzu-to-obsidian](https://github.com/leandrocassius/penzu-to-obsidian).
- **[@mirontoli](https://gist.github.com/mirontoli)** for the original JavaScript script [penzu-export.js](https://gist.github.com/mirontoli/a3dd9d9618477f1ddc5311c509bb8bab).

The core mechanic — attaching to an authenticated browser session and traversing the journal history chain backwards entry-by-entry via Penzu's internal API — is their brilliant idea.

### What This Version Improves
When exporting larger journals over multiple hours, older approaches often struggle with browser memory bloat, rate-limiting kicks, or lost progress if a laptop sleeps or Wi-Fi hiccups. This rewrite hardens the tool for large-scale, unattended exports:

- **Pause & Resume:** Press `Ctrl+C` anytime to pause. Rerunning the script detects existing progress and resumes from the exact next entry.
- **Crash-Proof Streaming:** Every entry is flushed immediately to disk (`posts.jsonl` and `posts.json`). Even on power loss or a system crash, zero captured data is lost.
- **10x Lighter In-Page Fetching:** Uses asynchronous `fetch()` inside the open page context rather than reloading heavy DOM trees hundreds of times, keeping RAM and CPU usage minimal.
- **Rate-Limit & Network Resilience:** Automatically cools down for 60 seconds when hitting HTTP 429 (rate limits) and retries network hiccups with exponential backoff.
- **Windows Sleep Prevention:** Keeps Windows awake while running so long exports aren't aborted by system standby.
- **Dedicated Chrome Profile:** Automatically opens Chrome with a dedicated, persistent session — no need to fiddle with command-line debugging flags (though `--cdp` port 9222 is still supported).
- **Google Docs Formatter (`penzu_to_gdocs.py`):** Generates consolidated master files, split yearly archives (`by_year/`) to prevent Google Docs from lagging on 500+ page documents, individual files, and optional Word `.docx` documents.
- **Live Progress & ETA:** Clean real-time progress bar, entry counter, and time-remaining estimates.

---

## Requirements

- Python 3.8+
- Google Chrome installed

---

## Quick Start

### 1. Install Dependencies

```bash
pip install -r requirements.txt
playwright install chromium
```

### 2. Find Your Journal & Post IDs

1. Open Chrome and log into [penzu.com](https://penzu.com).
2. Open your journal and click on your **most recent (newest)** entry.
3. Look at the URL in your browser address bar:
   ```text
   https://penzu.com/journals/1234567/89012345
   ```
   - **Journal ID:** `1234567` (first number)
   - **Starting Post ID:** `89012345` (second number)

### 3. Run the Exporter

```bash
python penzu_export.py -j YOUR_JOURNAL_ID -p YOUR_POST_ID -t ESTIMATED_TOTAL
```

*Example:*
```bash
python penzu_export.py -j 1234567 -p 89012345 -t 500
```
*(You can also run `python penzu_export.py` with no flags, and it will prompt you interactively.)*

**What happens:**
1. A Chrome window opens. Log into your Penzu account in that window if not already logged in.
2. The script begins exporting backwards through your history automatically.
3. **To pause:** Press `Ctrl+C`. Rerun the command whenever you want to resume.

---

## Output Formats

### Format for Google Docs

```bash
python penzu_to_gdocs.py
```

Creates a `google_docs_export/` folder with:
- `Penzu_Journal_Complete.txt` / `.md`: Entire journal in one file with form-feed (`\f`) page breaks.
- `by_year/`: Split files (e.g. `Penzu_2022.txt`, `Penzu_2023.txt`).
- `individual_entries/`: One text file per entry.

**How to open in Google Docs:**
1. Upload the `.txt` files to [Google Drive](https://drive.google.com).
2. Right-click the uploaded file and select **Open with > Google Docs**.
> **Tip:** If your journal has hundreds of entries, open the files in `by_year/` instead of the master file — Google Docs performs much faster with smaller year-by-year documents.

---

### Format for Obsidian

```bash
python penzu_to_obsidian.py
```

Generates individual Markdown notes in `./obsidian_notes/` with YAML frontmatter (date, title, tags, ID). Drop this folder directly into your Obsidian vault.

*(Optional)* If your note filenames have date/weekday prefixes you'd like cleaned up:
```bash
python rename_notes.py
```

---

## CLI Reference

### `penzu_export.py`

| Option | Flag | Description |
|---|---|---|
| `--journal-id` | `-j` | Your Penzu Journal ID |
| `--post-id` | `-p` | Starting (newest) Post ID |
| `--total` | `-t` | Estimated total entries (for ETA and progress calculation) |
| `--fresh` | | Ignore existing checkpoints and start from scratch |
| `--cdp` | | Connect to an existing Chrome instance on port 9222 |

### `penzu_to_gdocs.py`

| Option | Description |
|---|---|
| `--reverse` | Sort newest-first (default is oldest-first chronological order) |
| `--docx` | Generate Word `.docx` documents (requires `python-docx`) |

---

## Troubleshooting & Tips

- **Why is there a delay between entries?**
  Penzu strictly rate-limits requests. Fetching faster than 10 seconds per entry will trigger `HTTP 429 Too Many Requests`. The polite built-in delay prevents account blocks.
- **Export interrupted?**
  Just run `python penzu_export.py` again. It reads `posts.jsonl` and continues without re-downloading anything.
- **Running on macOS/Linux:**
  Fully supported. On macOS, use `caffeinate python penzu_export.py` to prevent your Mac from sleeping during long exports.

---

## Privacy

This tool runs **100% locally** on your computer. All requests happen directly between your local browser and Penzu. No passwords, tokens, or journal contents are ever transmitted to any external server.

---

## Disclaimer

This software is an independent, open-source tool developed solely for personal data portability, backup, and archival purposes. It is designed to help users download and safeguard their own personal journal entries and content that they have created and have legitimate rights and access to.

- **No Affiliation:** This project is not affiliated with, endorsed by, sponsored by, or associated in any way with Penzu Inc. or any of its subsidiaries or affiliates. "Penzu" and related names, marks, and logos are the property of their respective owners.
- **Terms of Service & Compliance:** Users are solely responsible for ensuring that their use of this software complies with Penzu's Terms of Service and all applicable local and international laws.
- **No Liability / As-Is:** This software is provided "as is" under the MIT License, without warranty of any kind, express or implied. The author(s) and contributors accept no responsibility or liability for any account limitations, rate limits, data loss, service interruptions, or other consequences arising from the use of this tool. Use entirely at your own risk.

---

## License

MIT License. See [LICENSE](LICENSE) for details.
