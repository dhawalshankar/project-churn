import os
import json
import tempfile

FILENAME_MAP = {
    "readme": "README.md",
    "prd": "PRD.md",
    "arch": "ARCHITECTURE.md",
}

PDF_SECTION_ORDER = ["readme", "prd", "arch"]
CACHE_FILENAME = ".churn-cache.json"


def load_cache(output_dir: str) -> dict:
    """Per-doc-type { hash } tracking so unchanged docs can be skipped."""
    path = os.path.join(output_dir, CACHE_FILENAME)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_cache(output_dir: str, cache: dict):
    tmp_path = None
    try:
        os.makedirs(output_dir, exist_ok=True)
        path = os.path.join(output_dir, CACHE_FILENAME)
        fd, tmp_path = tempfile.mkstemp(
            dir=output_dir, prefix=".churn-cache-", suffix=".tmp"
        )
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cache, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
        tmp_path = None
    except Exception as e:
        print(f"⚠️  Could not save cache file: {e}")
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def read_existing_doc(output_dir: str, doc_type: str) -> str | None:
    filename = FILENAME_MAP.get(doc_type)
    if not filename:
        return None
    path = os.path.join(output_dir, filename)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return f.read()
        except Exception:
            return None
    return None


def save(data: dict, level: str, path: str = "churn-output.md", fmt: str = "md"):
    if fmt == "json":
        # auto switch extension if user didn't specify
        if path.endswith(".md"):
            path = path.replace(".md", ".json")
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    else:
        with open(path, 'w', encoding='utf-8') as f:
            f.write(f"# Churn — {level.upper()} Level\n\n")
            for i, qa in enumerate(data.get(level, []), 1):
                f.write(f"**Q{i}: {qa['question']}**\n\n")
                f.write(f"{qa['answer']}\n\n---\n\n")

    print(f"✅ Saved to {path}")


def save_docs(generated: dict, output_dir: str = "churn-docs", write_types=None, make_pdf: bool = False):
    """Write each generated doc as its own markdown file (only for doc_types
    listed in write_types — pass None to write everything in `generated`),
    and optionally combine all of them into a single REPORT.pdf."""
    os.makedirs(output_dir, exist_ok=True)
    write_set = set(generated.keys()) if write_types is None else set(write_types)

    for doc_type, content in generated.items():
        if doc_type not in write_set:
            continue
        filename = FILENAME_MAP.get(doc_type, f"{doc_type.upper()}.md")
        path = os.path.join(output_dir, filename)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"✅ Saved {filename}")

    if make_pdf:
        pdf_path = os.path.join(output_dir, "REPORT.pdf")
        try:
            _write_pdf(generated, pdf_path)
            print("✅ Saved REPORT.pdf")
        except ImportError:
            print("⚠️  PDF export needs 'xhtml2pdf' and 'markdown'. Install with:\n"
                  "    pip install xhtml2pdf markdown")
        except Exception as e:
            print(f"⚠️  Could not generate PDF: {e}")

    print(f"\n📂 Output saved to {output_dir}/")


def _write_pdf(generated: dict, pdf_path: str):
    # Pure-Python PDF rendering — no native GTK/Pango/Cairo dependency,
    # so it works out of the box on Windows (unlike weasyprint).
    import markdown as md
    from xhtml2pdf import pisa

    sections = []
    for doc_type in PDF_SECTION_ORDER:
        if doc_type in generated:
            html_body = md.markdown(generated[doc_type], extensions=["fenced_code", "tables"])
            sections.append(f'<div class="doc-section">{html_body}</div><pdf:nextpage />')

    full_html = f"""
    <html>
    <head>
    <style>
        body {{ font-family: Helvetica, Arial, sans-serif; font-size: 10pt; line-height: 1.4; color: #1a1a1a; }}
        h1 {{ font-size: 18pt; color: #111; }}
        h2 {{ font-size: 14pt; color: #111; }}
        h3 {{ font-size: 12pt; color: #111; }}
        pre {{ background-color: #f5f5f5; padding: 6px; font-size: 8pt; }}
        code {{ background-color: #f0f0f0; padding: 1px 3px; font-size: 9pt; }}
        table {{ border-collapse: collapse; width: 100%; margin: 8px 0; }}
        th, td {{ border: 1px solid #ddd; padding: 4px; font-size: 9pt; }}
    </style>
    </head>
    <body>
    {''.join(sections)}
    </body>
    </html>
    """

    with open(pdf_path, "wb") as f:
        result = pisa.CreatePDF(full_html, dest=f)

    if result.err:
        raise RuntimeError("xhtml2pdf reported errors while rendering the PDF")
