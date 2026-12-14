import json
from dotenv import load_dotenv
from . import config as cfgmod
from . import providers

load_dotenv()

class GenerationError(RuntimeError):
    """The provider did not return a usable document or interview response."""


LEVEL_MAP = {"fresher": "0-1 yr", "mid": "1-3 yr", "senior": "3-5 yr"}

DOC_PROMPTS = {
    "readme": """You are a senior software engineer writing a README.md for this project.

Start the document with a proper top-level heading: "# <Project Name>" followed by a short
one-line tagline describing what it does.

Then include these sections, each as a proper markdown heading (## level):
- ## Overview — what the project does, in 2-3 sentences
- ## Setup & Installation — step-by-step, only using dependencies/env vars actually present in the code
- ## Usage — realistic examples for every distinct API endpoint or CLI command found in the code
  (not just a sample — cover ALL of them, with method, path, and example request/response if visible)
- ## Tech Stack — every library/framework actually imported or used
- ## Project Structure — the real folder/file layout as seen in the code, do not truncate with "..."
  unless the code you were given is genuinely incomplete

Base everything strictly on the actual code below — do not invent features, flags, endpoints, or
files that don't exist in the code. If an endpoint's behavior isn't fully clear from the code shown,
describe only what is visible rather than guessing.

Return ONLY the README content in valid Markdown, starting directly with the "# <Project Name>"
heading. No preamble, no explanation, no wrapping code fence around the whole document.""",

    "prd": """You are a product manager writing a Product Requirements Document for this project,
inferred purely from the code.

Start the document with a proper top-level heading: "# Product Requirements Document — <Project Name>"

Then include these sections as proper markdown headings (## level):
- ## Problem Statement — what real-world problem this system solves
- ## Product Vision — the intended end-to-end experience
- ## Core Features — list EVERY distinct feature/endpoint/capability actually implemented in the
  code, not a shortened sample. Group related endpoints together if it aids clarity, but don't skip any.
- ## API Reference — if this is a backend/API project, list every route found: HTTP method, path,
  and a one-line description of what it does, based strictly on the route handler code
- ## Tech Stack — only libraries/frameworks actually imported or used
- ## Roadmap — inferred from real TODOs, unfinished functions, or partially implemented code paths.
  Do not invent roadmap items with no basis in the code or comments.

Do not invent features, endpoints, or roadmap items that have no basis in the code or comments.
Return ONLY the PRD content in valid Markdown, starting directly with the top-level heading.
No preamble, no explanation.""",

    "arch": """You are a senior software engineer writing an ARCHITECTURE.md for this project.

Start the document with a proper top-level heading: "# Architecture — <Project Name>"

Then include these sections as proper markdown headings (## level):
- ## Folder Structure — the real folder/file layout as seen in the code. List actual files and
  folders found; do not summarize with "..." if you were given the content of specific files —
  name them.
- ## Data Flow — trace the full request/data lifecycle end to end, referencing actual function and
  file names from the code
- ## Key Files & Modules — every file you were given code for, one line each, describing its
  responsibility
- ## API Endpoints — if applicable, a full list of every route/endpoint with method + path, mapped
  to the file that defines it
- ## Notable Design Decisions — patterns, libraries, or architectural choices visible in the code,
  and why they matter

Base this strictly on the code provided — do not guess about files, modules, or endpoints that
aren't shown. Return ONLY the ARCHITECTURE content in valid Markdown, starting directly with the
top-level heading. No preamble, no explanation.""",
}

def _call_model(prompt: str) -> str | None:
    """Dispatches to whichever provider is currently active (gemini / groq / openai)."""
    provider_name = cfgmod.get_active_provider()
    provider = providers.get_provider(provider_name)
    return provider.call_model(prompt)


def generate(code: str, level: str, n: int = 10) -> dict:
    exp = LEVEL_MAP.get(level, "1-3 yr")
    prompt = f"""
You are a senior software engineer conducting a technical interview.
Analyze this codebase and generate {n} interview questions with answers
for a {level} level developer ({exp} experience).
Return ONLY valid JSON. No explanation. No markdown.
Format:
{{"{level}": [{{"question": "...", "answer": "..."}}]}}
Codebase:
{code}
"""
    text = _call_model(prompt)
    if not text or not text.strip():
        raise GenerationError("The provider returned no interview response")

    text = text.replace("```json", "").replace("```", "").strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise GenerationError("The provider returned malformed interview JSON") from exc

    questions = data.get(level) if isinstance(data, dict) else None
    if not isinstance(questions, list) or not questions or any(
        not isinstance(item, dict)
        or not isinstance(item.get("question"), str)
        or not item["question"].strip()
        or not isinstance(item.get("answer"), str)
        or not item["answer"].strip()
        for item in questions
    ):
        raise GenerationError("The provider returned invalid interview questions")
    return data


def generate_docs(code: str, doc_type: str, project_path: str, previous_content: str = None) -> str:
    """Generate a single doc (readme / prd / arch) as Markdown text.

    If previous_content is given (a doc already exists from a prior run),
    ask the model to UPDATE it based on the current code instead of writing
    from scratch — this preserves any manual edits/wording that are still
    accurate.
    """
    import os

    instruction = DOC_PROMPTS.get(doc_type)
    if not instruction:
        raise ValueError(f"Unknown doc type: {doc_type}")

    project_name = os.path.basename(os.path.abspath(project_path.rstrip("/\\")))

    if previous_content:
        prompt = f"""{instruction}

You previously wrote a version of this document (included below). The codebase has
changed since then. UPDATE the document to accurately reflect the current code:
keep anything that's still accurate as-is, correct anything that's now wrong, and
add anything new that's missing. Do not rewrite everything from scratch — preserve
good existing wording and structure where it's still valid.

Project name: {project_name}

Previous version:
{previous_content}

Current codebase:
{code}
"""
    else:
        prompt = f"""{instruction}

Project name: {project_name}

Codebase:
{code}
"""

    text = _call_model(prompt)
    if not text or not text.strip():
        raise GenerationError(f"The provider returned no {doc_type.upper()} document")

    # strip a wrapping code fence if the model added one anyway
    if text.startswith("```"):
        parts = text.split("\n", 1)
        text = parts[1] if len(parts) > 1 else ""
        if text.endswith("```"):
            text = text.rsplit("```", 1)[0]

    text = text.strip()
    if not text or not any(line.lstrip().startswith("# ") for line in text.splitlines()):
        raise GenerationError(f"The provider returned an invalid {doc_type.upper()} document")
    return text