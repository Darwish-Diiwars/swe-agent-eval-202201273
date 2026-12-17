import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import middleware as mw  # noqa: E402


def tc(name, **args):
    import json
    return {"role": "assistant", "content": None,
            "tool_calls": [{"id": "x", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


def tool(txt):
    return {"role": "tool", "tool_call_id": "x", "content": txt}


def test_truncate_keeps_head_and_tail():
    s = "A" * 5000 + "B" * 5000
    out = mw.truncate_text(s, 1000)
    assert len(out) < 1100 and out.startswith("A") and out.endswith("B") and "truncated" in out


def test_truncate_skips_first_user_and_assistant():
    msgs = [{"role": "system", "content": "s" * 9000},
            {"role": "user", "content": "task" * 3000},
            {"role": "assistant", "content": "a" * 9000},
            tool("t" * 9000)]
    n = mw.truncate_observations(msgs, 1000)
    assert n == 1
    assert len(msgs[1]["content"]) == 12000 and len(msgs[2]["content"]) == 9000
    assert len(msgs[3]["content"]) < 1100


def test_loop_period1():
    m = [{"role": "user", "content": "t"}]
    for _ in range(3):
        m += [tc("bash", cmd="pytest"), tool("fail")]
    assert mw.detect_loop(m, 3) == 1


def test_loop_arg_order_insensitive():
    a = {"role": "assistant", "tool_calls": [{"function": {"name": "e", "arguments": '{"a":1,"b":2}'}}]}
    b = {"role": "assistant", "tool_calls": [{"function": {"name": "e", "arguments": '{"b":2,"a":1}'}}]}
    assert mw.action_signature(a) == mw.action_signature(b)


def test_loop_period2():
    m = []
    for i in range(4):
        m += [tc("edit", f="a.py") if i % 2 == 0 else tc("bash", cmd="pytest"), tool("x")]
    assert mw.detect_loop(m, 3) == 2


def test_no_false_positive():
    m = [tc("bash", cmd=str(i)) for i in range(6)]
    assert mw.detect_loop(m, 3) == 0


def test_process_injects_into_last_tool_msg_and_does_not_mutate_input():
    m = [{"role": "user", "content": "t"}]
    for _ in range(3):
        m += [tc("bash", cmd="pytest"), tool("fail")]
    orig = str(m)
    out, ev = mw.process(m, mw.Config(enable_loop=True, enable_trunc=True))
    assert ev["loop_period"] == 1 and "PROXY NOTICE" in out[-1]["content"]
    assert str(m) == orig


def test_baseline_is_passthrough():
    m = [{"role": "user", "content": "t"}, tool("z" * 20000)]
    out, ev = mw.process(m, mw.Config())
    assert out == m and ev == {"truncated": 0, "loop_period": 0}
