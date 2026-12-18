"""Build an isolated Vercel upload directory from an explicit runtime allowlist."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = (
    "api.py", "web_entry.py",
    "retrieval/__init__.py", "retrieval/database.py", "retrieval/lexical.py", "retrieval/medicine.py",
    "retrieval/query.py", "retrieval/search.py", "retrieval/snapshot.py",
    "retrieval/requirements.txt", "retrieval/live-requirements.txt",
    "tools/__init__.py", "tools/conversations.py", "tools/gemini.py", "tools/hosted_quota.py",
    "tools/quota.py", "tools/sql.py", "tools/requirements.txt", "tools/web-requirements.txt",
)
PATH_TOOLS = {
    "combined": ["execute_sql", "retrieve_conversations"],
    "filtered": ["execute_sql", "retrieve_conversations"],
    "search": ["retrieve_conversations"], "sql": ["execute_sql"], "clarify": [],
}


def validate_walkthroughs(path):
    """Check the display schema. Publication approval is supplied separately."""
    def fields(item, required, optional=()):
        return isinstance(item, dict) and set(required) <= item.keys() <= set(required) | set(optional)

    def text(value, length):
        return isinstance(value, str) and 0 < len(value) <= length

    items = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(items, list) or len(items) != 6:
        raise ValueError("Expected six publication-approved walkthroughs")
    routes = (("combined",), ("filtered",), ("search",), ("search",), ("clarify", "sql"), ("sql",))
    for item, allowed_routes in zip(items, routes, strict=True):
        if (not fields(item, ("question", "label", "route", "result")) or item["route"] not in allowed_routes
                or not text(item["question"], 1000) or not text(item["label"], 80)):
            raise ValueError("Invalid walkthrough")
        route = item["route"]
        result = item["result"]
        if (not fields(result, ("answer", "citations", "scope", "limitations", "tools"),
                       ("elapsed_ms", "sql", "steps", "conversations"))
                or not text(result["answer"], 8000) or result["tools"] != PATH_TOOLS[route]
                or not fields(result["scope"], (), ("start", "end", "retrieved_episodes"))
                or not isinstance(result["limitations"], list)
                or not all(text(limit, 500) for limit in result["limitations"])):
            raise ValueError("Invalid saved answer")
        conversations = result.get("conversations", [])
        if (not isinstance(conversations, list)
                or any(not isinstance(thread, list) or not thread
                       or any(not fields(m, ("text", "speaker"), ("sent_at",))
                              or not text(m["text"], 4000) or m["speaker"] not in ("Customer", "Pharmacy")
                              or (m.get("sent_at") is not None and not text(m["sent_at"], 40))
                              for m in thread) for thread in conversations)):
            raise ValueError("Invalid saved conversation")
        refs = set()
        used = set()
        for citation in result["citations"]:
            if (not fields(citation, ("ref", "quote", "example", "message_index")) or type(citation["ref"]) is not int
                    or citation["ref"] < 1 or citation["ref"] in refs or not text(citation["quote"], 4000)):
                raise ValueError("Saved citations require an approved conversation and message index")
            example, index = citation["example"], citation["message_index"]
            if (type(example) is not int or not 1 <= example <= len(conversations)
                    or type(index) is not int or not 0 <= index < len(conversations[example - 1])
                    or conversations[example - 1][index]["text"] != citation["quote"]):
                raise ValueError("Saved citation does not match a conversation message")
            used.add(example)
            refs.add(citation["ref"])
        if len(used) != len(conversations):
            raise ValueError("Saved conversations must be cited")
        if refs != set(map(int, re.findall(r"\[(\d+)\]", result["answer"]))):
            raise ValueError("Saved citations must match the saved answer")
        if ("[SQL]" in result["answer"]) != ("sql" in result):
            raise ValueError("Saved SQL evidence must match the saved answer")
        if sql := result.get("sql"):
            if (not fields(sql, ("summary", "columns", "rows"), ("truncated",)) or not text(sql["summary"], 500)
                    or len(sql["columns"]) > 12 or len(sql["rows"]) > 20
                    or not all(text(column, 80) for column in sql["columns"])
                    or not all(isinstance(row, list) and len(row) == len(sql["columns"])
                               and all(cell is None or type(cell) in (str, int, float) for cell in row)
                               for row in sql["rows"])):
                raise ValueError("Invalid saved aggregates")
        if steps := result.get("steps"):
            if ([step["tool"] for step in steps] != result["tools"]
                    or not all(fields(step, ("tool", "status"), ("detail",))
                               and step["status"] in ("completed", "failed") for step in steps)):
                raise ValueError("Invalid saved tool trace")
    return items


def stage(target, dist, *, local_smoke):
    target.mkdir(parents=True)
    for relative in RUNTIME:
        path = target / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / relative, path)
    site = target / ("site" if local_smoke else "public")
    (site / "assets").mkdir(parents=True)
    shutil.copy2(dist / "index.html", site / "index.html")
    for asset in (dist / "assets").iterdir():
        if not asset.is_file() or not re.fullmatch(r"index-[\w-]+\.(?:css|js)", asset.name):
            raise ValueError(f"Unexpected build artifact: {asset.name}")
        shutil.copy2(asset, site / "assets" / asset.name)
    requirements = []
    for file in ("retrieval/requirements.txt", "retrieval/live-requirements.txt",
                 "tools/requirements.txt", "tools/web-requirements.txt"):
        requirements.extend(line for line in (ROOT / file).read_text(encoding="utf-8-sig").splitlines()
                            if line and not line.startswith("-r "))
    (target / "requirements.txt").write_text("\n".join(requirements) + "\n")
    # Local smoke stages bind the hosted guards but force the live switch off.
    override = "import os\nos.environ['DEMO_LIVE_ENABLED'] = '0'\n" if local_smoke else ""
    static = ", static=Path(__file__).with_name('site')" if local_smoke else ""
    imports = "from pathlib import Path\n" if local_smoke else ""
    (target / "main.py").write_text(
        override + imports + "from web_entry import build_app\n\n"
        f"app = build_app(hosted=True{static})\n")
    (target / ".python-version").write_text("3.12\n")
    config = {"$schema": "https://openapi.vercel.sh/vercel.json",
              "framework": "fastapi", "functions": {"main.py": {"maxDuration": 100}},
              "headers": [{"source": "/(.*)", "headers": [
                  {"key": "Referrer-Policy", "value": "no-referrer"},
                  {"key": "X-Content-Type-Options", "value": "nosniff"},
                  {"key": "Content-Security-Policy", "value":
                   "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                   "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"},
              ]}]}
    (target / "vercel.json").write_text(json.dumps(config, indent=2) + "\n")
    print(f"Staged {sum(p.is_file() for p in target.rglob('*'))} files in {target}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="Fresh directory name under .phase4-release")
    parser.add_argument("--local-smoke", action="store_true", help="Use the local synthetic build with live disabled")
    parser.add_argument("--approved-walkthroughs", type=Path, help="Approved JSON file outside this repository")
    parser.add_argument("--verified-repository", help="Externally verified public repository URL")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,60}", args.name):
        parser.error("Use a directory name containing letters, numbers, hyphens or underscores")
    base = ROOT / ".phase4-release" / args.name
    base.mkdir(parents=True, exist_ok=False)
    if args.local_smoke:
        stage(base / "local-only", ROOT / "web/dist", local_smoke=True)
        return
    if not args.approved_walkthroughs or not args.verified_repository:
        parser.error("Release requires separately approved walkthroughs and a verified repository URL")
    if args.approved_walkthroughs.resolve().is_relative_to(ROOT):
        parser.error("Keep approved release content outside the shared repository")
    if not re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+", args.verified_repository):
        parser.error("Expected a verified public GitHub repository URL")
    examples = validate_walkthroughs(args.approved_walkthroughs)
    build = base / "web-build"
    build.mkdir()
    for name in ("index.html", "package.json", "package-lock.json", "tsconfig.json", "vite.config.ts"):
        shutil.copy2(ROOT / "web" / name, build / name)
    shutil.copytree(ROOT / "web/src", build / "src")
    (build / "src/examples.ts").write_text(
        (ROOT / "web/src/examples.ts").read_text(encoding="utf-8-sig").split("const scope")[0]
        + "export const examples: Walkthrough[] = " + json.dumps(examples, ensure_ascii=False, allow_nan=False) + ";\n",
        encoding="utf-8")
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm:
        raise RuntimeError("npm unavailable")
    env = dict(os.environ, VITE_RELEASE="1", VITE_REPOSITORY_URL=args.verified_repository)
    subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=build, check=True)
    subprocess.run([npm, "run", "build"], cwd=build, env=env, check=True)
    stage(base / "deploy", build / "dist", local_smoke=False)


if __name__ == "__main__":
    main()
