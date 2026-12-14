# compressor.py
import os

def compress(files: list[str], base_dir: str | None = None) -> str:
    result = []
    total_chars = 0

    # Provider ke hisaab se safe char budget:
    # - Groq free tier: TPM bahut tight (12k tokens/min) — sabse chhota rakha
    # - OpenAI: free trial/low-tier accounts ka bhi rate limit tight hota hai,
    #   paid accounts mein zyada khul jaata hai, but safe default rakha
    # - Gemini: free tier sabse generous hai
    MAX_CHARS_MAP = {
        "groq": 12000,
        "openai": 40000,   # 30000 → 40000, zyada endpoints cover karne ke liye
        "gemini": 60000,   # 50000 → 60000
    }

    provider = os.getenv("CHURN_PROVIDER", "").lower()
    if not provider:
        try:
            from . import config as cfgmod
            provider = cfgmod.get_active_provider()
        except Exception:
            provider = "gemini"

    MAX_CHARS = MAX_CHARS_MAP.get(provider, 20000)  # unknown provider ke liye safe fallback

    for filepath in files:
        if total_chars >= MAX_CHARS:
            break
        try:
            if os.path.islink(filepath):
                continue
            if base_dir:
                root = os.path.realpath(base_dir)
                resolved = os.path.realpath(filepath)
                if os.path.commonpath((root, resolved)) != root:
                    continue
            # O_NOFOLLOW prevents a symlink replacing the final path after
            # scanning on platforms that support it.
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(filepath, flags)
            with os.fdopen(fd, 'r', encoding='utf-8', errors='ignore') as f:
                lines = f.readlines()
            lines = [l for l in lines if l.strip() 
                    and not l.strip().startswith('#')
                    and not l.strip().startswith('//')
                    and not l.strip().startswith('*')]
            
            compressed = "".join(lines)

            remaining = MAX_CHARS - total_chars
            if len(compressed) > remaining:
                compressed = compressed[:remaining]

            # Use a path relative to base_dir (project root, or the temp clone dir
            # for GitHub URLs) in the header — not the absolute path. Absolute paths
            # embed the random temp-clone directory name, which changes on every
            # re-clone and silently breaks `docs --force`-free caching.
            display_path = filepath
            if base_dir:
                try:
                    display_path = os.path.relpath(filepath, base_dir)
                except ValueError:
                    display_path = filepath

            result.append(f"\n--- {display_path} ---\n{compressed}")
            total_chars += len(compressed)
        except:
            pass
    
    return "\n".join(result)