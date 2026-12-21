"""What an agent call looks like outside the model: the journal's entries, the events an interface gets, the
terminal, the JSON stream, ACP, and the exports. No model is called here; the runtime's own tests are in
test_agents.py."""
from __future__ import annotations

import io
import json
import threading

from rich.console import Console

from fakes import call, say
from repl_driver import Driver, wait_until
from test_agents import Routed, script
from test_progress_updates import agent as make_agent
from test_server import Client
from dwicode import control, export, session, ui

ARGS = {"task": "Look around.", "description": "Look around"}
DONE = "Child reply.\n\n[agent finished · 2 model calls · 1 bash calls · 3.2s · transcript: /x/y]"


def journal(*events):
    return list(events)


def call_event(tool, k, turn=2, **args):
    return {"kind": "tool_call", "tool": tool, "call": k, "turn": turn, "args": json.dumps(args), "ts": k}


def result_event(tool, k, turn=2, **fields):
    return {"kind": "tool_result", "tool": tool, "call": k, "turn": turn, "ts": 10 + k, **fields}


# ---- the journal --------------------------------------------------------------------------------------------------- #
def test_results_find_their_call_by_number_when_calls_run_side_by_side(tmp_path):
    out = tmp_path / "reply.txt"
    out.write_text("Child reply.", encoding="utf-8")
    events = journal({"kind": "user", "text": "go", "ts": 1, "turn": 1},
                     call_event("bash", 1, command="echo a"),
                     call_event("agent", 2, **ARGS),
                     call_event("agent", 3, task="Other.", description="Other"),
                     call_event("bash", 4, command="echo b"),
                     result_event("agent", 3, status="done", duration_s=4.0, output=str(out)),
                     result_event("bash", 1, exit_code=0, duration_s=0.1, output="/nonexistent"),
                     result_event("agent", 2, status="cancelled", duration_s=1.0, output=str(out)),
                     result_event("bash", 4, exit_code=0, duration_s=0.1, output="/nonexistent"),
                     {"kind": "assistant", "text": "ok", "ts": 20, "turn": 3},
                     {"kind": "turn_end", "status": "replied", "ts": 21, "turn": 3})
    entries = list(export.timeline(tmp_path, events))
    assert [(e["kind"], (e.get("args") or {}).get("description") or (e.get("args") or {}).get("command"))
            for e in entries if e["kind"] in ("bash", "agent")] == [
        ("agent", "Other"), ("bash", "echo a"), ("agent", "Look around"), ("bash", "echo b")]
    assert [e["result"]["call"] for e in entries if e["kind"] in ("bash", "agent")] == [3, 1, 2, 4]
    assert all(e["result"] for e in entries if e["kind"] in ("bash", "agent"))

def test_a_queued_message_does_not_end_the_agents_of_the_running_turn(tmp_path):
    out = tmp_path / "reply.txt"
    out.write_text("Child reply.", encoding="utf-8")
    events = journal({"kind": "user", "text": "go", "ts": 1, "turn": 1},
                     call_event("agent", 1, **ARGS),
                     {"kind": "user", "text": "also this", "queued": True, "ts": 3, "turn": 2},
                     result_event("agent", 1, status="done", duration_s=4.0, output=str(out)),
                     {"kind": "assistant", "text": "ok", "ts": 20, "turn": 3})
    entries = list(export.timeline(tmp_path, events))
    assert [(e["kind"], e.get("text"), bool(e.get("result"))) for e in entries] == [
        ("user", "go", False), ("user", "also this", False), ("agent", None, True), ("assistant", "ok", False)]

def test_an_agent_that_never_got_a_result_is_stopped_or_unfinished(tmp_path):
    events = journal({"kind": "user", "text": "go", "ts": 1, "turn": 1},
                     call_event("agent", 1, **ARGS), call_event("agent", 2, task="b", description="B"),
                     {"kind": "interrupt", "ts": 5, "turn": 2})
    entries = [e for e in export.timeline(tmp_path, events) if e["kind"] == "agent"]
    assert [(e["args"]["description"], e["result"], e["stopped"]) for e in entries] == [
        ("Look around", None, True), ("B", None, True)]
    assert export.agent_parts(export.agent_result(entries[0])) == ("", "stopped")
    # the turn simply ended (a crash): there is no result, and nothing says it was stopped
    events[3] = {"kind": "turn_end", "status": "error", "summary": "boom", "ts": 5, "turn": 2}
    entries = [e for e in export.timeline(tmp_path, events) if e["kind"] == "agent"]
    assert [(e["args"]["description"], e.get("stopped")) for e in entries] == [("Look around", None), ("B", None)]
    assert export.agent_parts(export.agent_result(entries[0])) == ("agent: the tool call did not run", "failed")

def test_an_old_journal_without_call_numbers_still_pairs_calls_and_results():
    events = journal({"kind": "user", "text": "go", "ts": 1},
                     {"kind": "tool_call", "tool": "bash", "args": '{"command": "a"}', "ts": 2},
                     {"kind": "tool_call", "tool": "bash", "args": '{"command": "b"}', "ts": 3},
                     {"kind": "tool_result", "tool": "bash", "exit_code": 0, "ts": 4},
                     {"kind": "tool_call", "tool": "bash", "args": '{"command": "c"}', "ts": 5},
                     {"kind": "assistant", "text": "ok", "ts": 6})
    entries = [e for e in export.timeline(None, events) if e["kind"] == "bash"]
    assert [(e["args"]["command"], bool(e["result"])) for e in entries] == [("a", False), ("b", True), ("c", False)]

def test_agent_result_reads_the_reply_file_and_the_verdict_from_the_journal(tmp_path):
    out = tmp_path / "reply.txt"
    out.write_text("Child reply.\n", encoding="utf-8")
    done = {"result": {"status": "done", "duration_s": 3.2, "output": str(out)}}
    assert export.agent_parts(export.agent_result(done)) == ("Child reply.", "finished")
    assert export.agent_parts(export.agent_result({"result": {"status": "cancelled", "output": str(out)}})) == \
        ("", "stopped")
    assert export.agent_parts(export.agent_result({"result": {"status": "stopped_max_turns", "output": str(out)}})) == \
        ("Child reply.", "unfinished")
    # the call itself failed: the journal says so, and there is no file
    failed = {"result": {"kind": "tool_error", "tool": "agent", "error": "agent: the tool call failed (OSError: x)"}}
    assert export.agent_parts(export.agent_result(failed)) == ("agent: the tool call failed (OSError: x)", "failed")
    assert export.agent_parts(export.agent_result({"result": {"status": "done", "output": "/nonexistent"}})) == \
        ("(the reply was not kept)", "finished")
    # what the model reads keeps its status line; a text that only looks like one is left alone
    assert export.agent_parts(DONE) == ("Child reply.", "finished")
    assert export.agent_parts("a [agent finished · 1 model calls] b") == \
        ("a [agent finished · 1 model calls] b", "failed")


# ---- what an interface gets ---------------------------------------------------------------------------------------- #
def write_journal(d, *events):
    (d / "log").mkdir(exist_ok=True)
    with (d / "log" / "journal.jsonl").open("a", encoding="utf-8") as stream:
        for event in events:
            stream.write(json.dumps(event) + "\n")

def test_history_tells_finished_running_and_stopped_agents_apart(tmp_path):
    d = session.create(tmp_path, interactive=True)
    reply = d / "reply.txt"
    reply.write_text("Child reply.", encoding="utf-8")
    write_journal(d, {"kind": "user", "text": "go", "ts": 1, "turn": 1},
                  call_event("agent", 1, task="a", description="Finished one"),
                  call_event("agent", 2, task="b", description="Running one"),
                  result_event("agent", 1, status="done", duration_s=3.0, output=str(reply)))
    done, running = [e for e in control.history(d) if e["type"] == "tool"]
    write_journal(d, {"kind": "interrupt", "ts": 20, "turn": 2})      # Esc while the second one runs
    stopped = [e for e in control.history(d) if e["type"] == "tool"][-1]
    assert (done["name"], done["call"], done["done"], done["ok"], done["status"], done["output"]) == \
        ("agent", 1, True, True, "3.0s", "Child reply.")
    assert (running["call"], running["done"], running["ok"], running["status"], running["output"]) == \
        (2, False, False, "no result", "")
    assert (stopped["call"], stopped["done"], stopped["ok"], stopped["status"], stopped["output"]) == \
        (2, False, False, "stopped", "")
    assert [e["args"]["description"] for e in (done, running, stopped)] == \
        ["Finished one", "Running one", "Running one"]

def test_the_exports_show_what_an_agent_said_and_what_became_of_it(tmp_path):
    d = session.create(tmp_path, interactive=True)
    reply = d / "reply.txt"
    reply.write_text("Child **reply**.", encoding="utf-8")
    write_journal(d, {"kind": "user", "text": "go", "ts": 1, "turn": 1},
                  call_event("agent", 1, **ARGS),
                  result_event("agent", 1, status="done", duration_s=3.0, output=str(reply)),
                  call_event("agent", 2, task="b", description="Unfinished one"),
                  result_event("agent", 2, status="stopped_max_turns", duration_s=9.0, output=str(reply)),
                  call_event("agent", 3, task="c", description="Stopped one"),
                  {"kind": "interrupt", "ts": 30, "turn": 2})
    html = export.export_html(d)
    assert "Agent" in html and "Look around" in html and "<strong>reply</strong>" in html
    assert "3.0s" in html and "9.0s · unfinished" in html and "interrupted · stopped" in html
    assert html.count("Child <strong>reply</strong>.") == 2
    md = session.export_markdown(d)
    assert "> ◈ Agent: Look around" in md and "**Agent's reply** (finished)" in md
    assert "**Agent's reply** (unfinished)" in md and "Child **reply**." in md


# ---- the terminal -------------------------------------------------------------------------------------------------- #
def renderer():
    buf = io.StringIO()
    return ui.Renderer(Console(file=buf, width=100), draw_spinner=False), buf

def test_the_terminal_shows_each_agent_by_its_description_and_its_reply(tmp_path):
    r, buf = renderer()
    r("model_call", {"turn": 1})
    for k, description in ((1, "Look around"), (2, "Check the tests")):
        r("tool_start", {"name": "agent", "args": {"task": "t", "description": description}, "call": k})
    r("agent_event", {"agent": 1, "event": "model_call", "data": {}})
    r("agent_event", {"agent": 2, "event": "tool_start", "data": {"name": "bash", "args": {"command": "ls"}}})
    assert r.doing() == "Running 2 agents"
    assert [a["step"] for a in r.agents.values()] == ["thinking", "running a command"]
    r("tool_end", {"name": "agent", "args": {"task": "t", "description": "Check the tests"}, "call": 2,
                   "result": "Tests pass.\n\n[agent finished · 2 model calls · 0 bash calls · 5.0s · "
                             "transcript: /x]"})
    assert r.doing() == "Running 1 agent" and list(r.agents) == [1]          # one ended, the other goes on
    r("tool_end", {"name": "agent", "args": {"task": "t", "description": "Look around"}, "call": 1,
                   "result": "Found **three** files.\n\n[agent finished · 1 model calls · 1 bash calls · 2.0s · "
                             "transcript: /y]"})
    assert r.agents == {} and r.doing() != "Running 1 agent"
    out = buf.getvalue()
    assert out.count("Agent ") == 2 and "Look around" in out and "Check the tests" in out
    assert "Tests pass." in out and "three" in out and "Found " in out        # the reply, as Markdown
    assert "transcript:" not in out and "model calls" not in out             # the status line is not shown
    assert "agent finished" not in out and "Agent  " not in out

def test_an_agent_that_did_not_finish_is_shown_as_such_and_a_stopped_one_only_once():
    r, buf = renderer()
    r("tool_start", {"name": "agent", "args": {"task": "t", "description": "Long job"}, "call": 1})
    r("tool_end", {"name": "agent", "args": {"task": "t", "description": "Long job"}, "call": 1,
                   "result": "max_turns=2 reached\n\n[agent did not finish: max_turns=2 reached · 2 model calls · "
                             "2 bash calls · 5.0s · transcript: /x]"})
    r("tool_start", {"name": "agent", "args": {"task": "t", "description": "Slow job"}, "call": 2})
    r.interrupted()                                     # Esc: shown stopped at once
    r("tool_end", {"name": "agent", "args": {"task": "t", "description": "Slow job"}, "call": 2,
                   "result": "[agent did not finish: stopped by the user]"})   # it ends afterwards: not again
    out = buf.getvalue()
    assert "unfinished" in out and "max_turns=2 reached" in out
    assert out.count("Slow job") == 1 and "stopped" in out and out.count("stopped by the user") == 0
    assert r.agents == {}

def test_the_terminal_replay_shows_an_agent_as_it_ended(tmp_path):
    reply = tmp_path / "reply.txt"
    reply.write_text("Child reply.", encoding="utf-8")
    r, buf = renderer()
    r.replay({"kind": "agent", "args": ARGS,
              "result": {"status": "done", "duration_s": 65.0, "output": str(reply)}})
    r.replay({"kind": "agent", "args": {"task": "b", "description": "Stopped one"}, "result": None, "stopped": True})
    out = buf.getvalue()
    assert "Look around" in out and "Child reply." in out and "1m 05s" in out
    assert "Stopped one" in out and "stopped" in out and "reply was not kept" not in out

def test_a_call_that_cannot_run_is_shown_and_journalled_with_its_reason(tmp_path):
    srv = Routed(script([[call("agent", 1, task="  ", description="Nothing"),
                          call("bash", 2, command="echo after", description="Print after")], [say("Done.")]]))
    try:
        session.save_setting("api_base", srv.url)
        drv = Driver(session.create(tmp_path, interactive=True), tmp_path)
        drv.turn("start nothing")
        drv.wait_idle()
        drv.quit()
    finally:
        srv.close()
    out = drv.out
    assert "Nothing" in out and "task must not be empty" in out and "Ran 1 shell command" in out
    entries = [e for e in export.timeline(drv.app.dir) if e["kind"] in ("agent", "bash")]
    assert [e["kind"] for e in entries] == ["agent", "bash"] and all(e["result"] for e in entries)
    assert export.agent_parts(export.agent_result(entries[0])) == \
        ("agent: task must not be empty; nothing was started", "failed")

def test_a_live_turn_in_the_terminal_shows_agents_and_their_replies(tmp_path):
    srv = Routed(script([[call("agent", 1, **ARGS), call("agent", 2, task="Other.", description="Other")],
                         [say("Both done.")]], [[say("Child reply.")], [say("Other reply.")]]))
    try:
        session.save_setting("api_base", srv.url)
        drv = Driver(session.create(tmp_path, interactive=True), tmp_path)
        drv.turn("look around twice")
        drv.wait_idle()
        drv.quit()
    finally:
        srv.close()
    out = drv.out
    assert "Look around" in out and "Other" in out and "Child reply." in out and "Other reply." in out
    assert "Both done." in out and "transcript:" not in out
    assert [e for e in export.timeline(drv.app.dir) if e["kind"] == "agent" and e["result"]] == \
        [e for e in export.timeline(drv.app.dir) if e["kind"] == "agent"]


# ---- the JSON stream ----------------------------------------------------------------------------------------------- #
def test_the_json_stream_reports_agent_calls_with_their_numbers(tmp_path):
    class Sink:
        def __init__(self):
            self.seen = []

        def __call__(self, kind, data):
            if kind in ("tool_start", "tool_end", "agent_event"):
                self.seen.append((kind, data))

    srv = Routed(script([[call("agent", 1, **ARGS), call("bash", 2, command="echo after", description="Print after")],
                         [say("Done.")]], [[say("Child reply.")]]))
    try:
        a = make_agent(tmp_path, srv)
        sink = Sink()
        a.observer = sink
        assert a.submit("go") == ("replied", "Done.")
        ends = [d for kind, d in sink.seen if kind == "tool_end"]
        assert ends[0]["name"] == "agent" and ends[0]["call"] == 1
        assert ends[0]["result"].startswith("Child reply.\n\n[agent finished")
        assert ends[1]["name"] == "bash" and "call" not in ends[1] and "after" in ends[1]["result"]
        assert [(d["name"], d.get("call")) for kind, d in sink.seen if kind == "tool_start"] == \
            [("agent", 1), ("bash", None)]
        assert [d["event"] for kind, d in sink.seen if kind == "agent_event"] == ["model_call"]
    finally:
        srv.close()
    buf = io.StringIO()
    events = ui.JsonEvents(buf)
    events("tool_start", {"name": "agent", "args": ARGS, "call": 1})
    events("agent_event", {"agent": 1, "event": "model_call", "data": {"turn": 1}})
    events("tool_end", {"name": "agent", "args": ARGS, "result": DONE, "call": 1})
    lines = [json.loads(line) for line in buf.getvalue().splitlines()]
    assert [(l["type"], l["call"]) for l in lines] == [("tool_start", 1), ("agent_event", 1), ("tool_end", 1)]
    assert lines[1]["event"] == "model_call"
    buf = io.StringIO()
    ui.JsonEvents(buf)("tool_end", {"name": "bash", "args": {"command": "ls"}, "result": "a"})
    assert json.loads(buf.getvalue()) == {"type": "tool_end", "name": "bash", "result": "a"}   # as it always was


# ---- ACP ----------------------------------------------------------------------------------------------------------- #
def test_acp_shows_every_agent_as_a_tool_call_of_its_own():
    from dwicode import acp
    sent = []
    conv = acp.Conversation.__new__(acp.Conversation)          # no controller: only the event handling is exercised
    conv.lock, conv.active, conv.agents, conv.tool, conv.output = threading.RLock(), True, {}, None, ""
    conv.update = lambda **update: sent.append(update)
    conv.event({"type": "tool_start", "name": "agent", "args": ARGS, "call": 1})
    conv.event({"type": "tool_start", "name": "agent", "args": {"task": "b", "description": "Other"}, "call": 2})
    conv.event({"type": "tool_start", "name": "bash", "args": {"command": "echo x", "description": "Print x"}})
    conv.event({"type": "agent_event", "call": 1, "event": "tool_start",
                "data": {"name": "bash", "args": {"command": "ls", "description": "List files"}}})
    conv.event({"type": "tool_end", "name": "agent", "args": ARGS, "call": 1, "ok": True, "output": "Child reply."})
    conv.event({"type": "tool_end", "name": "bash", "args": {"command": "echo x", "description": "Print x"},
                "ok": True, "output": "x"})
    conv.event({"type": "tool_end", "name": "agent", "args": {"task": "b", "description": "Other"}, "call": 2,
                "ok": False, "output": ""})
    starts = [u for u in sent if u["sessionUpdate"] == "tool_call"]
    ends = {u["toolCallId"]: u for u in sent if u["sessionUpdate"] == "tool_call_update"}
    assert [(u["title"], u["kind"]) for u in starts] == \
        [("Look around", "other"), ("Other", "other"), ("Print x", "execute")]
    assert len({u["toolCallId"] for u in starts}) == 3
    first, second, bash = (u["toolCallId"] for u in starts)
    assert ends[first]["status"] == "completed" and ends[first]["content"][0]["content"]["text"] == "Child reply."
    assert ends[second]["status"] == "failed"
    assert ends[bash]["status"] == "completed" and conv.tool is None and conv.agents == {}


# ---- the web server's events --------------------------------------------------------------------------------------- #
def test_the_server_relays_agent_events_with_what_an_agent_said(tmp_path):
    client = Client(tmp_path)
    srv = Routed(script([[call("agent", 1, **ARGS)], [say("Done.")]], [[say("Child reply.")]]))
    try:
        session.save_setting("api_base", srv.url)
        session.set_trust(tmp_path, True)
        status, made = client.request("/api/sessions", {})
        assert status == 200
        seen = []
        client.events(made["id"], seen)
        assert client.request(f"/api/sessions/{made['id']}/message", {"text": "look around"}) == \
            (200, {"result": "started"})
        wait_until(lambda: any(e["type"] == "idle" for e in seen), what="the turn to end")
    finally:
        srv.close()
        client.close()
    starts = [e for e in seen if e["type"] == "tool_start"]
    ends = [e for e in seen if e["type"] == "tool_end"]
    steps = [e for e in seen if e["type"] == "agent_event"]
    assert [(e["name"], e["call"]) for e in starts] == [("agent", 1)]
    assert [(e["name"], e["call"], e["ok"], e["output"], e["status"]) for e in ends] == \
        [("agent", 1, True, "Child reply.", "reply")]
    assert [(e["call"], e["event"]) for e in steps] == [(1, "model_call")]
    assert [e["seq"] for e in seen[1:]] == sorted(e["seq"] for e in seen[1:])
