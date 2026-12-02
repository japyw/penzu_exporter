# Penzu Exporter

A simple tool to back up your Penzu journal and export it to **Google Docs** or **Obsidian**.

It saves each entry as it goes, lets you pause and resume anytime, and handles big journals without losing your progress.

## What You Need

- Python 3.8+
- Google Chrome

## How to Use It

**1. Install**
```bash
pip install -r requirements.txt
playwright install chromium
```

**2. Find your Journal ID and Post ID**

Open your **newest** entry on [penzu.com](https://penzu.com) and look at the URL:
```text
https://penzu.com/journals/1234567/89012345
```
- **Journal ID:** `1234567`
- **Post ID:** `89012345`

**3. Export your journal**
```bash
python penzu_export.py
```
The script will ask for your IDs (or you can pass them directly: `python penzu_export.py -j 1234567 -p 89012345 -t 500`).

A Chrome window will open. Log in to Penzu if needed, and it will start saving your entries from newest to oldest. Press `Ctrl+C` anytime to pause—just run the script again to pick up where you left off.

## Convert Your Backup

**For Google Docs (or Word):**
```bash
python penzu_to_gdocs.py
```
This creates a `google_docs_export/` folder with one full file, yearly files (`by_year/`), and individual entries. Upload any `.txt` file to Google Drive, right-click it, and choose **Open with > Google Docs**. *(For large journals, the yearly files load much faster.)*

You can also add `--reverse` (newest first) or `--docx` (Word format, requires `python-docx`).

**For Obsidian:**
```bash
python penzu_to_obsidian.py
```
This puts your entries as Markdown notes into `obsidian_notes/`. Drop that folder into your Obsidian vault. *(Optional: run `python rename_notes.py` to clean up dates in the filenames.)*

## Good to Know

- **Why is it slow?** It waits about 10 seconds between entries so Penzu doesn't temporarily block your account.
- **Private & local:** Everything runs on your own computer. Your login and entries are never sent anywhere else.
- **Sleep mode:** Keeps Windows awake automatically. On a Mac, run `caffeinate python penzu_export.py`.
- **Extra options:** Run with `--fresh` to start over from scratch, or `--cdp` to use an existing Chrome window on port 9222.

## Credits & License

Based on earlier work by [@leandrocassius](https://github.com/leandrocassius/penzu-to-obsidian) and [@mirontoli](https://gist.github.com/mirontoli/a3dd9d9618477f1ddc5311c509bb8bab).

This is an unofficial open-source tool for backing up your own journal. Not affiliated with Penzu. Provided as-is under the [MIT License](LICENSE).
