from __future__ import annotations

import io
import json

import pytest
from rich.console import Console

from asclii.application import App
from asclii.common import ASTRA, Problem
from asclii.meter import dollars, inherit_budget, limits, measure, set_budget
from asclii.state import Session
from asclii.ui import UI


def completed(*output, model=ASTRA, n=1000, rid="resp_A"):
    return {
        "id": rid,
        "status": "completed",
        "model": model,
        "service_tier": "default",
        "usage": {
            "input_tokens": n,
            "output_tokens": 500,
            "input_tokens_details": {"cache_write_tokens": 0, "cached_tokens": 0},
            "output_tokens_details": {"reasoning_tokens": 300},
        },
        "output": list(
            output
            or (
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "ok"}],
                },
            )
        ),
    }


def work(idx=0):
    return {
        "type": "function_call",
        "name": "list_files",
        "call_id": f"id_{idx}",
        "arguments": json.dumps({"folder": ".", "pattern": "*"}),
    }


def payload(env, n=-1):
    return json.loads(env.requests[n].content)


@pytest.fixture
def app(env):
    ui = UI(env.store.config, interactive=False, console=Console(file=io.StringIO(), color_system=None))
    a = App(env.store, ui, env.s, client=env.client)
    yield a
    a.close()


def test_cache_prices_exclusive_and_reasoning_subset():
    data = {
        "input_tokens": 12000,
        "output_tokens": 600,
        "input_tokens_details": {
            "cached_tokens": 4000,
            "cache_write_tokens": 7000,
            "cache_write_tokens_details": {"ttl_30m_tokens": 5000, "ttl_12h_tokens": 2000},
        },
        "output_tokens_details": {"reasoning_tokens": 450},
    }
    r = measure(data, ASTRA)
    assert r["nanousd"] == 123600000
    assert r["reasoning"] == 450 and r["output"] == 600
    assert measure(data, ASTRA, tier="fast")["nanousd"] == 247200000
    assert measure(data, ASTRA, tools={"web_search": {"num_requests": 2}})["nanousd"] == 143600000
    assert dollars(r["nanousd"]) == "0,12360 $"


@pytest.mark.parametrize(
    "model,amount",
    [(ASTRA, 28000000), ("gpt-6.2-sol", 7000000), ("gpt-6.1-terra", 3500000), ("gpt-6-luna", 350000)],
)
def test_standard_tariff(model, amount):
    usage = {"input_tokens": 1000, "output_tokens": 500}
    assert measure(usage, model)["nanousd"] == amount
    assert measure(usage, model, window="2h")["nanousd"] == round(amount * 0.7)
    assert measure(usage, model, window="8h")["nanousd"] == round(amount * 0.6)


def test_long_rates_apply_to_whole_request_and_unknown_is_not_free():
    assert (
        measure({"input_tokens": 272001, "output_tokens": 10}, ASTRA)["nanousd"] == 272001 * 16000 + 600000
    )
    assert (
        measure({"input_tokens": 272000, "output_tokens": 10}, ASTRA)["nanousd"] == 272000 * 8000 + 400000
    )
    assert measure({"input_tokens": 100, "output_tokens": 20}, "custom-model")["unpriced"] == 1
    assert measure(None, ASTRA)["unpriced"] == 1
    assert (
        measure({"input_tokens": 0, "input_tokens_details": {"cached_tokens": 3}}, ASTRA)["unpriced"] == 1
    )


def test_counter_legacy_record(env):
    u = env.s.usage
    u.update(input=60, output=5, requests=1)
    env.s.account({"input_tokens": 20, "output_tokens": 10})
    assert env.s.usage_total()["unpriced"] == 1
    assert env.s.usage_total()["input"] == 80


def test_one_turn_cost_limit_resumes_without_replaying_tools(app, env):
    app.execute("/budget usd 0.02")
    env.replies.extend([completed(work()), completed()])
    with pytest.raises(Problem, match="Seuil de coût"):
        app.ask("Observe le projet.")
    assert len(env.requests) == 1 and env.s.pending["stage"] == "send"
    app.switch_session(env.store.get(env.s.id))
    with pytest.raises(Problem):
        app.execute("/continue")
    assert len(env.requests) == 1
    app.execute("/budget usd 0,10")
    assert app.execute("/continue") == "ok"
    assert (
        len(env.requests) == 2
        and len([m for m in payload(env)["input"] if m.get("type") == "function_call_output"]) == 1
    )
    assert limits(app.s)["nanousd"] == 72000000
    app.execute("/usage")
    assert "0,05600 $" in app.ui.console.file.getvalue()
    app.execute("/budget off")
    assert not app.s.caps


def test_token_limit_across_turns(env, app):
    env.replies.extend([completed(), completed()])
    app.execute("/budget tokens 1400")
    app.ask("test")
    with pytest.raises(Problem, match="Seuil de tokens"):
        app.ask("suite")
    assert len(env.requests) == 1 and not app.s.pending
    app.execute("/budget tokens 5000")
    assert app.ask("suite") == "ok"
    assert limits(app.s)["tokens"] == 3500
    assert app.s.usage_total()["requests"] == 2
    assert app.s.usage_total()["reasoning"] == 600


def test_no_budget_multiplication_in_children(app, env):
    app.execute("/budget tokens 3000")
    child = Session(env.s.cwd)
    inherit_budget(env.s, child, 2)
    assert limits(child)["tokens"] == 1500
    env.replies.extend([completed(), completed()])
    app.execute("/parallel review,review,plan Vérifie les fichiers")
    assert app.s.usage_total()["input"] == 2000
    assert app.s.usage_total()["nanousd"] == 56000000
    assert len(app.s.child_usage) == 2
    with pytest.raises(Problem):
        app.execute("/spawn explore examen")
    assert len(env.requests) == 2
    app.execute("/usage all")
    assert "0,05600 $" in app.ui.console.file.getvalue()


def test_deferred_window_uses_one_id_and_standard(env, app):
    env.replies.extend([completed(work()), completed(rid="resp_B")])
    app.execute("/window 8h")
    with pytest.raises(Problem):
        app.execute("/fast on")
    assert app.ask("vérifie") == "ok"
    first, second = [payload(env, i) for i in range(2)]
    assert first["background_options"] == second["background_options"]
    assert first["background_options"]["completion_window"] == "8h"
    assert first["background_options"]["continuation_id"]
    assert first["service_tier"] == "default" and "stream" not in first
    assert second["previous_response_id"] == "resp_A" and len(second["input"]) == 1
    assert env.s.usage_total()["nanousd"] == 33600000
    app.execute("/window soonest")
    assert app.s.completion_window == "soonest"


def test_eco_opt_in_preserves_selected_model_explicit_effort_and_persistent(env, app):
    app.execute("/eco on")
    env.replies.extend([completed(), completed(), completed()])
    app.ask("analyse")
    assert payload(env)["model"] == ASTRA and payload(env)["reasoning"]["effort"] == "low"
    assert payload(env)["text"]["verbosity"] == "low"
    assert payload(env)["context_management"][0]["compact_threshold"] == 64000
    app.execute("/effort high")
    app.ask("analyse")
    assert payload(env)["reasoning"]["effort"] == "high"
    app.execute("/persistent on")
    app.ask("analyse")
    assert payload(env)["reasoning"] == {"experimental": {"persistent": {"deadline": "24h"}}}
    assert {"type": "clock"} in payload(env)["tools"]
    assert "background_options" not in payload(env)


def test_default_no_artificial_output_cutoff_and_manual_cap(env, app):
    env.replies.extend([completed(), completed()])
    app.ask("analyse")
    assert not {"max_output_tokens", "background_options", "reasoning", "text"} & payload(env).keys()
    app.execute("/config max_output_tokens 4096")
    app.ask("analyse")
    assert payload(env)["max_output_tokens"] == 4096


def test_unknown_rate_pauses_without_request(env, app):
    app.execute("/budget usd 1")
    app.execute("/model model-unknown")
    with pytest.raises(Problem, match="tarif local"):
        app.ask("hello")
    assert env.requests == []


@pytest.mark.parametrize("value", ["nan", "-1", "1e9999", "Infinity", "0", "toto"])
def test_invalid_amount(env, value):
    with pytest.raises(Problem):
        set_budget(env.s, "usd", value)
    assert not env.s.caps


def test_key_meter_separates_keys_in_one_session_and_forks(app, env):
    first_key = app.client.key
    first = app.client.usage_id
    env.replies.extend([completed(), completed(n=2000)])
    app.ask("Premier appel")
    app.client.key = "new-local-token-001"
    second = app.client.usage_id
    app.ask("Deuxième appel")
    assert first != second
    env.store.save(app.s.fork())
    totals, legacy = env.store.key_usage_index()
    assert not legacy
    assert totals[first]["input"] == 1000 and totals[second]["input"] == 2000
    assert totals[first]["requests"] == totals[second]["requests"] == 1
    app.execute("/usage keys")
    app.execute("/usage key " + first)
    app.execute("/usage key")
    text = app.ui.console.file.getvalue()
    assert first in text and second in text
    assert first_key not in text and app.client.key not in text
    assert first_key not in str(env.store.get(app.s.id).usage_by_key)
    with pytest.raises(Problem, match="Identifiant local"):
        app.execute("/usage key unknown")
    assert len(env.requests) == 2


def test_key_meter_old_usage_not_attributed_to_current_key(app, env):
    app.s.account({"input_tokens": 55, "output_tokens": 22})
    env.replies.append(completed())
    app.ask("ma question")
    totals, old = env.store.key_usage_index()
    assert old["openai"] == {"input": 55, "output": 22, "requests": 1}
    assert totals[app.client.usage_id]["input"] == 1000
    app.execute("/usage key")
    assert "77 tokens" in app.ui.console.file.getvalue()


def test_key_meter_counts_children_once(app, env):
    env.replies.extend([completed(), completed()])
    app.execute("/parallel review,plan Vérifie les fichiers")
    totals, old = env.store.key_usage_index()
    assert not old
    assert totals[app.client.usage_id]["requests"] == 2
    assert totals[app.client.usage_id]["input"] == 2000


@pytest.mark.parametrize(
    "usage",
    [
        {"input_tokens": 10},
        {"input_tokens": 10, "output_tokens": None},
        {"input_tokens": 10, "output_tokens": -100},
        {"input_tokens": "n/a", "output_tokens": 8},
    ],
)
def test_invalid_token_totals_pause_before_next_request(app, env, usage):
    app.execute("/budget tokens 1000")
    env.replies.append({**completed(), "usage": usage})
    assert app.ask("première réponse") == "ok"
    assert app.s.usage["missing_usage"] == app.s.usage["unpriced"] == 1
    assert app.s.usage["input"] >= 0 and app.s.usage["output"] >= 0
    with pytest.raises(Problem, match="compteur manquant"):
        app.ask("suite")
    assert len(env.requests) == 1
