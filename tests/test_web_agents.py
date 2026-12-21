"""Subagents in the browser interface, in a real browser without model requests: each agent is a step of its own
while several run, a finished one shows its reply as Markdown, and the turn's line follows them."""
from __future__ import annotations

import json

import browser_ui as ui
import test_web_timeline as timeline

page = timeline.page
STEPS = "[...document.querySelectorAll('[data-kind=tool]')]"

def start(page, *agents):
    calls = "".join(f"show({{type:'tool_start',name:'agent',call:{n},args:{{task:'t',description:{json.dumps(d)}}}}});"
                    f"show({{type:'agent_event',call:{n},event:'model_call',data:{{}}}});"
                    for n, d in agents)
    page.eval("setState({busy:true,model:'fake',project:null}); show({type:'user',text:'Look around',n:0}); "
              "show({type:'model_call'}); " + calls)

def test_each_agent_is_a_step_that_says_what_it_is_at_and_opens_on_its_reply(page):
    start(page, (1, "Search the tests"), (2, "Check the docs"))
    assert page.eval(f"{STEPS}.length") == 2
    assert page.eval(f"{STEPS}.map(n => n.querySelector('summary .cmd').textContent)") == \
        ["AgentSearch the tests", "AgentCheck the docs"]
    assert page.eval("document.querySelector('.turn.live > summary .shimmer').textContent") == "Running 2 agents"
    page.eval("show({type:'agent_event',call:2,event:'tool_start',data:{name:'bash',args:{command:'ls'}}}); tick()")
    assert page.eval(f"{STEPS}.map(n => n.querySelector('.status').textContent.replace(/ · .*/, ''))") == \
        ["thinking", "running a command"]
    assert page.eval("document.querySelector('.turn.live > summary .shimmer').textContent") == "Running 2 agents"
    # one finishes while the other goes on: it opens on its reply, rendered as Markdown. The server sends the
    # reply alone (the status line the model reads is not part of it).
    page.eval("show({type:'tool_end',name:'agent',call:2,args:{task:'t',description:'Check the docs'},ok:true,"
              "status:'reply',output:'Docs are **fine**.'})")
    assert page.eval(f"{STEPS}.length") == 2 and page.eval("view.agents.size") == 1
    assert page.eval(f"{STEPS}[1].open") and page.eval(f"{STEPS}[1].classList.contains('running')") is False
    assert page.eval(f"{STEPS}[1].querySelector('.tool-output strong').textContent") == "fine"
    assert page.eval(f"{STEPS}[1].querySelector('.status').textContent") == "reply"
    assert page.eval("document.querySelector('.turn.live > summary .shimmer').textContent") == "Running 1 agent"
    page.eval("show({type:'tool_end',name:'agent',call:1,args:{task:'t',description:'Search the tests'},ok:true,"
              "status:'reply',output:'Found 3 **tests**.'})")
    assert page.eval("view.agents.size") == 0
    assert page.eval(f"{STEPS}[0].open")
    assert page.eval(f"{STEPS}[0].querySelector('.tool-output strong').textContent") == "tests"
    assert page.eval("document.querySelector('.turn.live > summary .shimmer').textContent") != "Running 1 agent"

def test_an_agent_that_did_not_finish_or_was_stopped_says_so_and_a_late_result_is_not_shown_twice(page):
    start(page, (1, "Long job"), (2, "Slow job"))
    page.eval("show({type:'tool_end',name:'agent',call:1,args:{task:'t',description:'Long job'},ok:false,"
              "status:'unfinished',output:'max_turns=2 reached'})")
    assert page.eval(f"{STEPS}[0].classList.contains('failed')") and page.eval(f"{STEPS}[0].open")
    assert page.eval(f"{STEPS}[0].querySelector('.status').textContent") == "unfinished"
    # Esc: the running one is shown stopped at once, and stays closed on the nothing it has
    page.eval("show({type:'turn_end',status:'interrupted'})")
    assert page.eval(f"{STEPS}[1].classList.contains('stopped')") and not page.eval(f"{STEPS}[1].open")
    assert page.eval(f"{STEPS}[1].querySelector('.status').textContent") == "stopped"
    assert page.eval(f"{STEPS}.length") == 2
    page.eval("show({type:'tool_end',name:'agent',call:2,args:{task:'t',description:'Slow job'},ok:false,"
              "status:'stopped',output:''})")
    assert page.eval(f"{STEPS}.length") == 2 and "Slow job" in page.eval("log.textContent")
    # the next model response numbers its calls from 1 again: this one is a new agent, not the stopped one
    page.eval("setState({busy:true,model:'fake',project:null}); show({type:'user',text:'Again',n:1}); "
              "show({type:'model_call'}); show({type:'tool_start',name:'agent',call:1,"
              "args:{task:'t',description:'New job'}})")
    assert page.eval("view.agents.size") == 1 and page.eval("view.agents.get(1).box.classList.contains('running')")
    assert "New job" in page.eval("log.textContent")

def test_history_shows_finished_and_stopped_agents_and_a_running_one_when_opened_mid_turn(page):
    def agent(call, description, **extra):
        return {"type": "tool", "name": "agent", "call": call, "args": {"task": "t", "description": description},
                **extra}
    events = [{"type": "user", "text": "Look around", "n": 0},
              agent(1, "Finished one", done=True, ok=True, status="3.0s", output="Child **reply**."),
              agent(2, "Stopped one", done=False, ok=False, status="stopped", output=""),
              {"type": "turn_end", "status": "replied", "summary": ""},
              {"type": "user", "text": "And again", "n": 1},
              agent(1, "Running one", done=False, ok=False, status="no result", output="")]
    # the session is at rest: the last agent never got a result, and is shown as a step that failed
    page.eval(f"drawHistory({json.dumps(events)})")
    ui.click(page, ".turn > summary")
    assert page.eval(f"{STEPS}.map(n => n.querySelector('summary .cmd').textContent)") == \
        ["AgentFinished one", "AgentStopped one", "AgentRunning one"]
    assert page.eval(f"{STEPS}[0].open")
    assert page.eval(f"{STEPS}[0].querySelector('.tool-output strong').textContent") == "reply"
    assert not page.eval(f"{STEPS}[1].open")
    assert page.eval(f"{STEPS}[1].querySelector('.status').textContent") == "stopped"
    assert page.eval(f"{STEPS}[2].classList.contains('failed')") and page.eval("view.agents.size") == 0
    # opened while the second turn runs: the agent without a result is shown as running, not as one that failed
    page.eval(f"drawHistory({json.dumps(events)}, true)")
    assert page.eval("view.agents.size") == 1 and page.eval("view.agents.get(1).box.classList.contains('running')")
    assert page.eval(f"{STEPS}[2].classList.contains('running')")
    assert not page.eval(f"{STEPS}[2].classList.contains('failed')")
    assert page.eval("document.querySelector('.turn.live > summary .shimmer').textContent") == "Running 1 agent"
    # a result for an agent whose start was missed is shown all the same
    page.eval("show({type:'tool_end',name:'agent',call:1,args:{task:'t',description:'Running one'},ok:true,"
              "status:'reply',output:'Late reply.'})")
    assert page.eval("view.agents.size") == 0 and "Late reply." in page.eval("log.textContent")
