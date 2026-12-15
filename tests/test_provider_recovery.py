"""T14/T15: local HTTP failures, session state and explicit retry."""
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
from types import SimpleNamespace

import pytest

from ai_review.adapters.reviewer import ReviewerController
from ai_review.core.session import ReviewSession
from ai_review.providers.openai_compatible import grade


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.server.count += 1
        if self.server.mode == "timeout":
            self.server.release.wait(2)
        content = "{invalid" if self.server.mode == "invalid" else json.dumps({
            "rating": 3, "correctness": "correct", "confidence": 0.9,
            "explanation": "ok", "missing_points": [], "incorrect_points": [],
        })
        payload = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
        try:
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except OSError:
            pass

    def log_message(self, *args):
        pass


@pytest.fixture
def mock_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.mode = "invalid"
    server.count = 0
    server.release = threading.Event()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.release.set()
    server.shutdown()
    server.server_close()
    thread.join()


class TaskManager:
    def __init__(self):
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.jobs = []

    def run_in_background(self, task, callback):
        self.jobs.append((self.pool.submit(task), callback))

    def finish(self, index):
        future, callback = self.jobs[index]
        future.result(timeout=5)
        callback(future)


def make_session(server):
    manager = TaskManager()
    controller = ReviewerController.__new__(ReviewerController)
    controller.mw = SimpleNamespace(taskman=manager)
    context = SimpleNamespace(supported=True, question="Q", targets=("A",), context="")
    states = []
    config = {"enabled": True, "base_url": f"http://127.0.0.1:{server.server_port}/v1", "model": "mock", "timeout": 0.1}
    session = ReviewSession(config, lambda card: context, grade, states.append, controller._dispatch)
    session.show_question(SimpleNamespace(id=1))
    return session, manager, states


def request(session):
    return session.submit(card_id=1, session_id=session.session_id, answer="A")


def test_t14_timeout_is_background_error_and_retry_works(mock_server):
    mock_server.mode = "timeout"
    session, manager, states = make_session(mock_server)
    try:
        assert request(session)
        assert not mock_server.release.is_set()
        assert states[-1]["status"] == "loading"
        manager.finish(0)
        assert states[-1]["status"] == "error" and states[-1]["error"] == "timeout"
        mock_server.release.set()
        mock_server.mode = "valid"
        assert request(session)
        manager.finish(1)
        assert states[-1]["status"] == "complete"
        assert mock_server.count == 2
    finally:
        mock_server.release.set()
        manager.pool.shutdown(wait=True)


def test_t15_invalid_json_then_user_retry_succeeds(mock_server):
    session, manager, states = make_session(mock_server)
    try:
        assert request(session)
        manager.finish(0)
        assert states[-1]["status"] == "error" and states[-1]["error"] == "invalid_response"
        assert mock_server.count == 1
        mock_server.mode = "valid"
        assert request(session)
        manager.finish(1)
        assert states[-1]["status"] == "complete"
        assert states[-1]["result"]["rating"] == 3
        assert mock_server.count == 2
    finally:
        manager.pool.shutdown(wait=True)
