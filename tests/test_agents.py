"""The agent tool: a subagent runs its own loop in its own session directory, several at a time when one response
asks for several, and its counters and cost join its parent's."""
from __future__ import annotations

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from fake_providers import FakeAnthropic, FakeChat, text, tool_use
from fakes import FakeResponses, call, meta, say, send_json, send_sse, stream_events, transcript
from test_progress_updates import agent as make_agent


class Routed(FakeResponses):
    """A fake Responses API that answers each request with answer(body), so parallel subagents get what was
    scripted for them whichever order their requests arrive in."""

    def __init__(self, answer):
        self.answer, self.lock = answer, threading.Lock()
        self.requests, self.paths, self.headers = [], [], []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
                with outer.lock:
                    outer.requests.append(body)
                    outer.paths.append(self.path)
                    outer.headers.append(dict(self.headers))
                    output = outer.answer(body)
                if callable(output):
                    output = output(body)
                resp = {"id": f"resp{len(outer.requests)}", "status": "completed", "model": "fake", "output": output,
                        "usage": {"input_tokens": 1000, "input_tokens_details": {"cached_tokens": 900},
                                  "output_tokens": 50, "output_tokens_details": {"reasoning_tokens": 20}}}
                if body.get("stream"):
                    send_sse(self, stream_events(resp))
                else:
                    send_json(self, 200, resp)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()


def script(parent, child=()):
    """One entry per request: the parent's in order, the subagent's in order (a subagent's request is told apart
    by the note its prompt ends with)."""
    p, c = list(parent), list(child)

    def answer(body):
        if "subagent" in body["instructions"]:
            return c.pop(0) if c else [say("child exhausted")]
        return p.pop(0) if p else [say("parent exhausted")]
    return answer


def outputs(h):
    return {it["call_id"]: it["output"] for it in transcript(h) if it.get("type") == "function_call_output"}


def test_an_agent_runs_its_own_loop_and_its_reply_is_the_result(tmp_path):
    srv = Routed(script([[call("agent", 1, task="Look around.", description="Look around")], [say("Done.")]],
                        [[call("bash", 1, command="echo from-child", description="Print a line")],
                         [say("Child reply.")]]))
    try:
        a = make_agent(tmp_path, srv)
        seen = []
        a.observer = lambda kind, data: seen.append((kind, data))
        assert a.submit("go") == ("replied", "Done.")
        out = outputs(a.h)["call_agent_1"]
        assert out.startswith("Child reply.\n\n[agent finished · 2 model calls · 1 bash calls · ")
        assert "Child reply." not in a.items[1]["arguments"]        # the parent reads the reply, not the work
        child = next(r for r in srv.requests if "subagent" in r["instructions"])
        parent = next(r for r in srv.requests if "subagent" not in r["instructions"])
        assert [t["name"] for t in parent["tools"]] == ["bash", "agent"]
        assert [t["name"] for t in child["tools"]] == ["bash"]                   # a subagent cannot start agents
        assert "Tool: bash." in child["instructions"] and "Tools: bash, agent." in parent["instructions"]
        assert "start agents" in child["instructions"] and "start agents" not in parent["instructions"]
        assert "Look around." in child["input"][0]["content"][0]["text"]
        assert child["input"][0]["content"][0]["text"].endswith("Look around.")  # nothing of the parent's conversation
        m = meta(a.h)
        assert (m["model_calls"], m["bash_calls"], m["agent_calls"], m["tool_calls"]) == (4, 1, 1, 2)
        assert m["input_tokens"] == 4000 and m["output_tokens"] == 200 and m["cached_tokens"] == 3600
        assert m["cost_usd"] > 0 and m["cost_known"] is True
        events = [d for k, d in seen if k == "agent_event"]
        assert [(d["agent"], d["event"]) for d in events] == [(1, "model_call"), (1, "tool_start"), (1, "tool_end"),
                                                             (1, "model_call")]
        assert events[1]["data"]["args"]["command"] == "echo from-child"
        starts = [d for k, d in seen if k == "tool_start"]
        assert starts == [{"name": "agent", "args": {"task": "Look around.", "description": "Look around"}, "call": 1}]
        dirs = list((a.h / "agents").iterdir())
        assert len(dirs) == 1 and (dirs[0] / "transcript.json").exists() and (dirs[0] / "log" / "result.md").exists()
        traces = a.h.parent / f".{a.h.name}.trace"
        assert (traces / "requests.jsonl").exists() and (traces / dirs[0].name / "requests.jsonl").exists()
        assert not (dirs[0] / "blobs.jsonl").exists()          # its trace is outside what the model can read
    finally:
        srv.close()


def test_two_agents_run_at_the_same_time_and_results_keep_their_places(tmp_path):
    both = threading.Barrier(2, timeout=20)                 # neither can answer before both have arrived

    def hold(body):
        both.wait()
        return [say(f"Reply {body['input'][0]['content'][0]['text']}")]

    srv = Routed(script([[call("agent", 1, task="one", description="First"),
                          call("agent", 2, task="two", description="Second")], [say("Both.")]], [hold, hold]))
    try:
        a = make_agent(tmp_path, srv)
        assert a.submit("go") == ("replied", "Both.")       # hangs, then fails, if they ran one after the other
        out = outputs(a.h)
        assert out["call_agent_1"].startswith("Reply one\n\n[agent finished")
        assert out["call_agent_2"].startswith("Reply two\n\n[agent finished")
        assert meta(a.h)["agent_calls"] == 2
        assert len(list((a.h / "agents").iterdir())) == 2
    finally:
        srv.close()


def test_more_agents_than_places_run_as_many_at_a_time_as_there_are_places(tmp_path, monkeypatch):
    a = None
    running, peak, lock = 0, 0, threading.Lock()

    def hold(body):
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.3)
        with lock:
            running -= 1
        return [say("reply")]

    srv = Routed(script([[call("agent", 1, task="a", description="A"), call("agent", 2, task="b", description="B"),
                          call("agent", 3, task="c", description="C"), call("agent", 4, task="d", description="D")],
                         [say("Four.")]], [hold] * 4))
    try:
        a = make_agent(tmp_path, srv)
        monkeypatch.setattr(sys.modules[type(a).__module__], "AGENTS_MAX_PARALLEL", 2)
        assert a.submit("go") == ("replied", "Four.")
        assert peak == 2, f"ran {peak} at once"
        assert meta(a.h)["agent_calls"] == 4
    finally:
        srv.close()


def test_esc_stops_the_parent_and_its_agent_and_leaves_valid_transcripts(tmp_path):
    reached = threading.Event()

    def slow(body):
        reached.set()
        time.sleep(30)
        return [say("too late")]

    srv = Routed(script([[call("agent", 1, task="long", description="Long job")], [say("never")]], [slow]))
    try:
        a = make_agent(tmp_path, srv)
        mod = sys.modules[type(a).__module__]
        errors = []

        def run():
            try:
                a.submit("go")
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)
        t = threading.Thread(target=run)
        t.start()
        assert reached.wait(10)
        a.cancel()
        t.join(20)
        assert not t.is_alive(), "the turn did not stop"
        assert len(errors) == 1 and isinstance(errors[0], mod.Cancelled)
        assert a._children == {}
        assert outputs(a.h)["call_agent_1"] == "[interrupted by the user before this finished]"
        child = next((a.h / "agents").iterdir())
        assert mod.Agent(child).provider.open_calls(json.loads((child / "transcript.json").read_text())["items"]) == []
        assert meta(a.h)["agent_calls"] == 1
    finally:
        srv.close()


def test_bad_arguments_start_nothing_and_other_calls_still_run(tmp_path):
    srv = Routed(script([[call("agent", 1, task="  ", description="Nothing"), call("agent", 2, description="No task"),
                          call("bash", 3, command="echo after", description="Print after")], [say("Done.")]]))
    try:
        a = make_agent(tmp_path, srv)
        assert a.submit("go") == ("replied", "Done.")
        out = outputs(a.h)
        assert out["call_agent_1"].startswith("agent: task must not be empty")
        assert out["call_agent_2"].startswith("agent: missing or invalid argument(s) task")
        assert out["call_bash_3"].startswith("after\n[exit 0")
        assert not (a.h / "agents").exists()
    finally:
        srv.close()


def test_an_agent_that_cannot_finish_says_so_instead_of_pretending(tmp_path):
    srv = Routed(script([[call("agent", 1, task="loop", description="Loop")], [say("Understood.")],
                         [say("parent exhausted")]],
                        [[call("bash", 1, command="true", description="Do nothing")],
                         [call("bash", 1, command="true", description="Do nothing")], [say("never reached")]]))
    try:
        a = make_agent(tmp_path, srv)
        mod = sys.modules[type(a).__module__]
        mod.AGENTS_MAX_TURNS = 2                              # two loop iterations, each ending in a tool call
        try:
            assert a.submit("go") == ("replied", "Understood.")
        finally:
            mod.AGENTS_MAX_TURNS = 40
        out = outputs(a.h)["call_agent_1"]
        assert out.startswith("max_turns=2 reached\n\n[agent did not finish: max_turns=2 reached · "
                             "2 model calls · 2 bash calls · ")
        assert sum(1 for r in srv.requests if "subagent" in r["instructions"]) == 2   # it was stopped, not left to run
        assert meta(a.h)["agent_calls"] == 1
    finally:
        srv.close()

@pytest.mark.parametrize("provider", ["openai-responses", "openai-chat", "anthropic"])
def test_an_agent_runs_on_every_provider(tmp_path, provider):
    args = {"task": "Look around.", "description": "Look around"}
    scripts = {"openai-responses": ([[call("agent", 1, **args)], [say("Done.")]], [[say("Child reply.")]]),
               "openai-chat": ([{"tool_calls": [("agent", args)]}, {"content": "Done."}],
                               [{"content": "Child reply."}]),
               "anthropic": ([[tool_use("agent", 1, **args)], [text("Done.")]], [[text("Child reply.")]])}
    parent, child = scripts[provider]

    def prompt_of(body):
        if provider == "openai-responses":
            return body["instructions"]
        if provider == "openai-chat":
            return body["messages"][0]["content"]
        return body["system"]

    def answer(body):
        return (child if "You are a subagent" in prompt_of(body) else parent).pop(0)

    srv = {"openai-responses": FakeResponses, "openai-chat": FakeChat, "anthropic": FakeAnthropic}[provider](
        [answer] * 3)          # parent, subagent, parent again: the fakes choose an entry per request
    try:
        a = make_agent(tmp_path, srv, provider)
        a.items = [a.provider.user([{"type": "input_text", "text": "<context>\nCTXBLOCK\n</context>\n\nPARENTONLY"}])]
        a.save_transcript()
        seen = []
        a.observer = lambda kind, data: seen.append((kind, data))
        assert a.submit("go") == ("replied", "Done.")
    finally:
        srv.close()
    result = next(d["result"] for k, d in seen if k == "tool_end")
    assert result.startswith("Child reply.\n\n[agent finished · 1 model calls · 0 bash calls · ")
    names = lambda r: [t.get("function", t)["name"] for t in r["tools"]]
    assert names(srv.requests[0]) == ["bash", "agent"]
    sub = next(r for r in srv.requests if "You are a subagent" in prompt_of(r))
    assert names(sub) == ["bash"]                                  # a subagent cannot start agents
    sent = json.dumps(sub)
    assert "CTXBLOCK" in sent and "Look around." in sent and "PARENTONLY" not in sent
    m = meta(a.h)
    assert (m["model_calls"], m["tool_calls"], m["agent_calls"], m["bash_calls"]) == (3, 1, 1, 0)
    assert len(list((a.h / "agents").iterdir())) == 1
