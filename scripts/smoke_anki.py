"""Run an Anki smoke check with a disposable base and synthetic cards only.

This starts a visible, isolated Anki process. No existing Anki process is stopped.
Results contain only synthetic data. Incomplete/blocked tests return a nonzero code.
"""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]

def prepare(base, mock_port=9):
    addon = ROOT / "ai_review"
    if not (addon / "__init__.py").is_file() or not (addon / "manifest.json").is_file():
        raise RuntimeError("add-on entry point or manifest not ready")
    target = base / "addons21"
    target.mkdir(parents=True, exist_ok=True)
    shutil.copytree(addon, target / "ai_review", ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "user_files", "meta.json", "*.log"))
    # Never use a developer's provider credentials or remote endpoint in the test profile.
    config_path = target / "ai_review" / "config.json"
    if config_path.exists():
        config = json.loads(config_path.read_text(encoding="utf-8"))
        config.update({"api_key": "", "base_url": f"http://127.0.0.1:{mock_port}/v1", "model": "smoke", "field_mappings": {}})
        config_path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    helper = target / "ai_review_smoke_helper"
    helper.mkdir()
    shutil.copyfile(ROOT / "scripts" / "smoke_companion.py", helper / "__init__.py")

class MockHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        self.server.request_count += 1
        request = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
        system = request["messages"][0]["content"]
        if "生成一道等价题" in system:
            response = {"question": "SMOKE-GENERATED-QUESTION", "equivalent": True, "expected_targets": ["SMOKE-ANSWER"]}
        elif "生成一道短追问" in system:
            response = {"question": "SMOKE-FOLLOW-UP", "hint": "SMOKE-HINT"}
        elif "点评这次追问回答" in system:
            response = {"explanation": "SMOKE-FOLLOW-UP-FEEDBACK"}
        elif "用 Markdown 讲解" in system:
            user = json.loads(request["messages"][1]["content"])
            citations = [item["number"] for item in user["references"]]
            response = {"explanation": "## SMOKE-EXPLANATION\n\n| Topic | Detail |\n| --- | --- |\n| Topic | <img src=broken onerror=alert(1)> |",
                        "citations": [*citations, 999]}
        else:
            response = {"rating": 3, "correctness": "correct", "confidence": 0.9, "explanation": "SMOKE-MOCK-RESULT", "missing_points": [], "incorrect_points": []}
        payload = json.dumps({"choices": [{"message": {"content": json.dumps(response)}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)
    def log_message(self, *args):
        pass

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--anki", type=Path, default=Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Anki/Anki.exe")
    parser.add_argument("--timeout", type=int, default=90)
    parser.add_argument("--prefs-template", type=Path, help="copy only prefs21.db from a prior disposable AI Review smoke profile")
    args = parser.parse_args()
    if sys.platform != "win32": parser.error("this tool currently targets Windows")
    if not args.anki.is_file(): parser.error("Anki executable not found")
    base = Path(tempfile.mkdtemp(prefix="ai-review-smoke-")).resolve()
    successful = False
    try:
        if args.prefs_template:
            source = args.prefs_template.resolve()
            if source.name.lower() != "prefs21.db" or not source.parent.name.startswith("ai-review-smoke-"):
                parser.error("prefs template must be prefs21.db inside an ai-review-smoke-* temp folder")
            shutil.copyfile(source, base / "prefs21.db")
        mock = ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
        mock.request_count = 0
        threading.Thread(target=mock.serve_forever, daemon=True).start()
        prepare(base, mock.server_port)
        env = os.environ.copy()
        env.update({"AI_REVIEW_SMOKE_BASE": str(base), "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9", "NO_PROXY": "127.0.0.1,localhost", "AI_REVIEW_MOCK_PORT": str(mock.server_port),
                    "ANKI_SINGLE_INSTANCE_KEY": base.name})
        process_log = base / "anki-output.log"
        with process_log.open("w", encoding="utf-8") as log:
            proc = subprocess.Popen(
                [str(args.anki.resolve()), "-b", str(base), "-l", "en"],
                env=env, cwd=str(base), stdout=log, stderr=subprocess.STDOUT,
            )
        report = base / "smoke-result.json"
        try:
            end = time.monotonic() + args.timeout
            while time.monotonic() < end and proc.poll() is None:
                if report.exists():
                    try:
                        result = json.loads(report.read_text(encoding="utf-8"))
                        if result.get("completed") or result.get("errors"): break
                    except (OSError, ValueError): pass
                time.sleep(0.2)
            result = json.loads(report.read_text(encoding="utf-8")) if report.exists() else {"errors": ["no companion report; startup or profile selection blocked"]}
            result["anki_exit_code"] = proc.poll()
            if not report.exists() and process_log.exists():
                result["startup_log_tail"] = process_log.read_text(encoding="utf-8", errors="replace")[-4000:]
            result["mock_requests"] = mock.request_count
            print(json.dumps(result, ensure_ascii=False, indent=2))
            required = ("companion_loaded", "profile_opened", "synthetic_card", "auto_multifield", "mapping_controls", "mapping_switch", "mapping_saved", "mapping_effective", "menu", "settings_opened", "prompt_reset", "about_help", "connection_test", "settings_closed", "config_preserved", "review_question", "panel_input", "mock_result", "review_answer", "card_reset", "completed",
                        "learning_tabs", "embedding_consent_independent", "knowledge_library_created", "generated_question",
                        "follow_up", "hint", "follow_up_feedback", "rag_explanation")
            successful = all(result.get(k) for k in required) and not result.get("errors") and result["mock_requests"] == 6
            return 0 if successful else 1
        finally:
            if proc.poll() is None:
                proc.terminate()
                try: proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            mock.shutdown()
            mock.server_close()
    finally:
        if successful:
            shutil.rmtree(base)
        else:
            print(f"Synthetic smoke profile retained for diagnosis: {base}", file=sys.stderr)

if __name__ == "__main__": sys.exit(main())
