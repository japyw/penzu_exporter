"""
penzu_to_gdocs.py
-----------------
Converts posts.json (or posts.jsonl) into beautifully formatted files
ready to upload and open directly in Google Docs.

Features:
- Produces multiple output formats tailored for Google Docs:
    1. Complete Consolidated Files (All entries in one file: .txt, .md, .docx)
    2. Yearly Consolidated Files (e.g. Penzu_2020.txt, Penzu_2021.txt) - highly recommended
       so Google Docs doesn't lag on a 1000+ page file.
    3. Individual Entry Files (.txt and .md)
- Chronological Sorting: Automatically sorts entries from oldest to newest
  (the way a journal should be read), or newest-first with --reverse.
- Form Feed (\\f) Page Breaks: Text files include form feed breaks so word processors
  recognize page divisions between entries.
- Word Document (.docx) Support: If python-docx is installed (pip install python-docx),
  generates .docx files with native page breaks, Heading 1 styles, and metadata.

Usage:
    python penzu_to_gdocs.py
    python penzu_to_gdocs.py --reverse     # Newest entries first
    python penzu_to_gdocs.py --docx        # Attempt docx generation
"""

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

INPUT_JSON = "posts.json"
INPUT_JSONL = "posts.jsonl"
OUTPUT_DIR = "google_docs_export"


def sanitize_filename(name: str) -> str:
    """Strip characters that are invalid in Windows/Mac/Linux filenames."""
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]', " ", name).strip()
    return re.sub(r"\s+", " ", cleaned)


def parse_entry_datetime(dt_str: str | None) -> tuple[datetime | None, str, str]:
    """
    Parses an ISO date string and returns:
    (datetime_obj, formatted_date_string, year_string)
    """
    if not dt_str:
        return None, "Undated Entry", "Unknown_Year"

    dt = None
    try:
        dt = datetime.fromisoformat(dt_str)
    except Exception:
        try:
            # Fallback for older formats like YYYY-MM-DD
            dt = datetime.strptime(dt_str[:10], "%Y-%m-%d")
        except Exception:
            pass

    if dt:
        date_str = dt.strftime("%A, %B %d, %Y")
        time_str = dt.strftime("%I:%M %p").lstrip("0")
        year_str = str(dt.year)
        full_display = f"{date_str} at {time_str}" if "T" in dt_str or " " in dt_str else date_str
        return dt, full_display, year_str
    else:
        raw_date = dt_str[:10]
        year_str = raw_date[:4] if len(raw_date) >= 4 else "Unknown"
        return None, raw_date, year_str


def format_txt_entry(entry: dict) -> str:
    """Formats a single entry into clean plain text with headers and form feed."""
    _, date_str, _ = parse_entry_datetime(entry.get("created_at"))
    title = (entry.get("title") or "Untitled").strip()
    tags = entry.get("tags", [])
    tag_str = ", ".join(f"#{t}" for t in tags) if tags else ""
    body = (entry.get("plaintext") or "").strip()

    banner = "=" * 80
    lines = [
        banner,
        f"DATE:  {date_str}",
        f"TITLE: {title}",
    ]
    if tag_str:
        lines.append(f"TAGS:  {tag_str}")
    lines.append(banner)
    lines.append("")
    lines.append(body if body else "(No text content)")
    lines.append("")
    lines.append("\f")  # Form feed (acts as a page break in Google Docs / Word)
    lines.append("")

    return "\n".join(lines)


def format_md_entry(entry: dict) -> str:
    """Formats a single entry into clean Markdown."""
    _, date_str, _ = parse_entry_datetime(entry.get("created_at"))
    title = (entry.get("title") or "Untitled").strip()
    tags = entry.get("tags", [])
    tag_str = " ".join(f"`#{t}`" for t in tags) if tags else ""
    body = (entry.get("plaintext") or "").strip()

    lines = [
        f"# {title}",
        "",
        f"**Date:** {date_str}" + (f"  |  **Tags:** {tag_str}" if tag_str else ""),
        "",
        body if body else "*(No text content)*",
        "",
        "---",
        "",
    ]
    return "\n".join(lines)


def load_entries(input_json: str, input_jsonl: str) -> list[dict]:
    """Loads entries from posts.json or posts.jsonl, deduplicating by ID."""
    entries_by_id = {}
    ordered_ids = []

    # Check JSONL first
    jsonl_path = Path(input_jsonl)
    if jsonl_path.exists():
        with open(jsonl_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                    item_id = str(item.get("id"))
                    if item_id not in entries_by_id:
                        ordered_ids.append(item_id)
                    entries_by_id[item_id] = item
                except Exception:
                    pass

    # Check JSON
    json_path = Path(input_json)
    if not entries_by_id and json_path.exists():
        with open(json_path, "r", encoding="utf-8") as f:
            items = json.load(f)
            for item in items:
                item_id = str(item.get("id"))
                if item_id not in entries_by_id:
                    ordered_ids.append(item_id)
                entries_by_id[item_id] = item

    return [entries_by_id[i] for i in ordered_ids]


def try_create_docx(entries: list[dict], output_path: Path):
    """Creates a .docx file if python-docx is installed."""
    try:
        import docx
        from docx.shared import Pt, Inches, RGBColor
    except ImportError:
        return False

    doc = docx.Document()

    # Document margins
    for section in doc.sections:
        section.top_margin = Inches(1.0)
        section.bottom_margin = Inches(1.0)
        section.left_margin = Inches(1.0)
        section.right_margin = Inches(1.0)

    for i, entry in enumerate(entries):
        _, date_str, _ = parse_entry_datetime(entry.get("created_at"))
        title = (entry.get("title") or "Untitled").strip()
        tags = entry.get("tags", [])
        body = (entry.get("plaintext") or "").strip()

        # Title (Heading 1)
        h1 = doc.add_heading(title, level=1)
        h1.paragraph_format.space_before = Pt(12)
        h1.paragraph_format.space_after = Pt(4)

        # Date & Tags subtitle
        sub = doc.add_paragraph()
        sub.paragraph_format.space_after = Pt(14)
        run_date = sub.add_run(date_str)
        run_date.font.italic = True
        run_date.font.size = Pt(10)
        run_date.font.color.rgb = RGBColor(100, 100, 100)

        if tags:
            tag_str = "   " + "  ".join(f"#{t}" for t in tags)
            run_tag = sub.add_run(tag_str)
            run_tag.font.size = Pt(9.5)
            run_tag.font.color.rgb = RGBColor(70, 130, 180)

        # Body paragraphs
        for paragraph_text in body.split("\n\n"):
            paragraph_text = paragraph_text.strip()
            if paragraph_text:
                p = doc.add_paragraph(paragraph_text)
                p.paragraph_format.space_after = Pt(8)
                p.paragraph_format.line_spacing = 1.15

        # Page break between entries (except last)
        if i < len(entries) - 1:
            doc.add_page_break()

    doc.save(str(output_path))
    return True


def convert(reverse: bool = False):
    entries = load_entries(INPUT_JSON, INPUT_JSONL)
    if not entries:
        print(f"Error: No entries found in '{INPUT_JSON}' or '{INPUT_JSONL}'.")
        print("Run penzu_export.py first to export your entries.")
        return

    print(f"Loaded {len(entries)} entries from export.")

    # Penzu exports backward (newest -> oldest).
    # For reading/Google Docs, chronological (oldest -> newest) is standard.
    if not reverse:
        entries.reverse()
        print("Ordered chronologically: Oldest entries first (standard).")
    else:
        print("Ordered reverse-chronologically: Newest entries first.")

    out_dir = Path(OUTPUT_DIR)
    by_year_dir = out_dir / "by_year"
    individual_dir = out_dir / "individual_entries"

    out_dir.mkdir(exist_ok=True)
    by_year_dir.mkdir(exist_ok=True)
    individual_dir.mkdir(exist_ok=True)

    # 1. Master Consolidated Text & Markdown Files
    complete_txt_path = out_dir / "Penzu_Journal_Complete.txt"
    complete_md_path = out_dir / "Penzu_Journal_Complete.md"

    print("\nWriting master consolidated files...")
    with open(complete_txt_path, "w", encoding="utf-8") as f_txt, \
         open(complete_md_path, "w", encoding="utf-8") as f_md:

        f_txt.write("PENZU JOURNAL EXPORT - COMPLETE ARCHIVE\n")
        f_txt.write(f"Total Entries: {len(entries)}\n")
        f_txt.write(f"Generated: {datetime.now().strftime('%B %d, %Y')}\n\n")

        f_md.write("# Penzu Journal - Complete Archive\n\n")
        f_md.write(f"**Total Entries:** {len(entries)}  |  **Exported:** {datetime.now().strftime('%B %d, %Y')}\n\n---\n\n")

        for entry in entries:
            f_txt.write(format_txt_entry(entry))
            f_md.write(format_md_entry(entry))

    # 2. Group by Year
    print("Writing yearly files (ideal for fast Google Docs loading)...")
    entries_by_year: dict[str, list[dict]] = {}
    for entry in entries:
        _, _, year = parse_entry_datetime(entry.get("created_at"))
        entries_by_year.setdefault(year, []).append(entry)

    for year, year_entries in sorted(entries_by_year.items()):
        year_txt = by_year_dir / f"Penzu_{year}.txt"
        year_md = by_year_dir / f"Penzu_{year}.md"

        with open(year_txt, "w", encoding="utf-8") as f_ytxt, \
             open(year_md, "w", encoding="utf-8") as f_ymd:

            f_ytxt.write(f"PENZU JOURNAL - YEAR {year}\n")
            f_ytxt.write(f"Total Entries: {len(year_entries)}\n\n")

            f_ymd.write(f"# Penzu Journal - {year}\n\n")
            f_ymd.write(f"**Entries:** {len(year_entries)}\n\n---\n\n")

            for entry in year_entries:
                f_ytxt.write(format_txt_entry(entry))
                f_ymd.write(format_md_entry(entry))

        # Optional docx per year
        year_docx = by_year_dir / f"Penzu_{year}.docx"
        try_create_docx(year_entries, year_docx)

    # 3. Individual Entry Files
    print("Writing individual entry files...")
    used_names: dict[str, int] = {}
    for entry in entries:
        dt, date_str, _ = parse_entry_datetime(entry.get("created_at"))
        date_prefix = dt.strftime("%Y-%m-%d") if dt else "0000-00-00"
        title = sanitize_filename(entry.get("title") or "Untitled")
        base_name = f"{date_prefix} - {title}"

        if base_name in used_names:
            used_names[base_name] += 1
            file_name = f"{base_name} ({used_names[base_name]})"
        else:
            used_names[base_name] = 0
            file_name = base_name

        # Truncate filename if excessively long for Windows filesystem
        if len(file_name) > 120:
            file_name = file_name[:117] + "..."

        indiv_txt = individual_dir / f"{file_name}.txt"
        with open(indiv_txt, "w", encoding="utf-8") as f:
            f.write(format_txt_entry(entry))

    # Optional Master DOCX
    master_docx_path = out_dir / "Penzu_Journal_Complete.docx"
    docx_created = try_create_docx(entries, master_docx_path)

    print("\n" + "=" * 65)
    print("CONVERSION COMPLETE!")
    print(f"Processed: {len(entries)} entries across {len(entries_by_year)} years")
    print(f"Output folder: '{OUTPUT_DIR}/'")
    print("-" * 65)
    print("Files created:")
    print(f"  1. Master Archive:")
    print(f"     - '{complete_txt_path.name}' (Plain text with page breaks)")
    print(f"     - '{complete_md_path.name}' (Formatted Markdown)")
    if docx_created:
        print(f"     - '{master_docx_path.name}' (Native Word/Docs format with page breaks)")
    else:
        print("     - Note: Run 'pip install python-docx' if you want direct .docx files")

    print(f"\n  2. Yearly Archives in '{by_year_dir.name}/':")
    for year in sorted(entries_by_year.keys()):
        count = len(entries_by_year[year])
        print(f"     - Penzu_{year}.txt ({count} entries)")

    print(f"\n  3. Individual Entries in '{individual_dir.name}/': {len(entries)} files")
    print("=" * 65)
    print("\nHOW TO UPLOAD TO GOOGLE DOCS:")
    print("  1. Go to Google Drive (drive.google.com).")
    print("  2. Drag and drop 'Penzu_Journal_Complete.txt' or any yearly file from 'by_year/'.")
    print("  3. Right-click the uploaded file in Google Drive and select:")
    print("     'Open with' -> 'Google Docs'.")
    print("  4. Google Docs automatically converts the text into a clean Google Doc!")
    print("=" * 65 + "\n")


def main():
    parser = argparse.ArgumentParser(description="Convert Penzu export to Google Docs format")
    parser.add_argument("--reverse", action="store_true", help="Sort newest first (default is oldest first)")
    args = parser.parse_args()
    convert(reverse=args.reverse)


if __name__ == "__main__":
    main()
