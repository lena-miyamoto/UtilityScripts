"""pytest suite for the tool-permissions hook.

Imports the real ``main`` module — no re-pasted copies — so the suite stays
green as the implementation drifts.
"""

import json
import os
import re
import subprocess
from pathlib import Path

import main
import pytest
import rable

# Resolve the real home dir at runtime so the suite never hard-codes a
# user-specific path (mirrors the hook's own `os.path.expanduser("~")`).
HOME = os.path.expanduser("~")
HOME_RE = re.escape(HOME)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def src(allow=None, ask=None, deny=None):
    """Build a single policy source with already-expanded tool keys."""
    return {"allow": allow or {}, "ask": ask or {}, "deny": deny or {}}


def ev(cmd, *sources, tool="Bash"):
    """Evaluate a Bash (or other) command against synthetic sources."""
    return main.evaluate(cmd, list(sources), tool)


def decide_decision(capsys, sources, tool_name, tool_input):
    """Run ``decide`` and return the parsed permissionDecision from stdout."""
    main.decide(sources, tool_name, tool_input)
    payload = json.loads(capsys.readouterr().out)
    return payload["hookSpecificOutput"]["permissionDecision"]


# ---------------------------------------------------------------------------
# 1. read_sexp
# ---------------------------------------------------------------------------


def test_read_sexp_word_escapes():
    assert main.read_sexp(r'(word "a\"b")') == ["word", 'a"b']
    assert main.read_sexp(r'(word "a\\b")') == ["word", "a\\b"]
    assert main.read_sexp(r'(word "line\nbreak")') == ["word", "line\nbreak"]
    assert main.read_sexp(r'(word "tab\there")') == ["word", "tab\there"]


def test_read_sexp_verbatim_redirect_target():
    # rable writes redirect targets verbatim (no escaping) inside delim quotes.
    assert main.read_sexp(r'(redirect ">" ""my file.txt"")') == [
        "redirect",
        ">",
        '"my file.txt"',
    ]


def test_read_sexp_heredoc_real_newline():
    assert main.read_sexp('(redirect "<<" "hello $(date)\n")') == [
        "redirect",
        "<<",
        "hello $(date)\n",
    ]


def test_read_sexp_ints_symbols_empty_roundtrip():
    assert main.read_sexp('(redirect ">&" 1)') == ["redirect", ">&", 1]
    assert main.read_sexp("(command)") == ["command"]
    assert main.read_sexp('(word "")') == ["word", ""]
    assert main.read_sexp('(command (word "cat") (word "file with spaces.txt"))') == [
        "command",
        ["word", "cat"],
        ["word", "file with spaces.txt"],
    ]
    # cond-term is verbatim, so the raw quotes survive.
    assert main.read_sexp(r'(cond (cond-unary "-z" (cond-term ""$x"")))') == [
        "cond",
        ["cond-unary", "-z", ["cond-term", '"$x"']],
    ]


# ---------------------------------------------------------------------------
# 2. Fail-closed unparseable input
# ---------------------------------------------------------------------------


def test_fail_closed_unparseable():
    for bad in ["(echo hi", "done", "fi", "if", "case", "esac", "while", "for"]:
        assert ev(bad).decision == "ask", bad


def test_unclosed_quote_fails_closed():
    # rable raises MatchedPairError; main.py maps ParseError/MatchedPairError to
    # UnparseableCommand and returns ask with the raw source echoed.
    with pytest.raises(rable.MatchedPairError):
        rable.parse('echo "unclosed')
    r = ev('echo "unclosed')
    assert r.decision == "ask"
    assert r.cmds == ['echo "unclosed']


def test_bare_flow_keywords_fail_closed():
    # rable 0.2.2 fails closed on a bare flow keyword instead of parsing it empty.
    for kw in ["do", "then", "else", "elif"]:
        assert ev(kw).decision == "ask", kw


def test_ambiguous_heredoc_fails_closed():
    # rable writes heredoc bodies verbatim, so an embedded `")` ends the
    # target early. The remainder must not be misread as shell syntax that
    # hides a command substitution from `unsafe_construct`; fail closed.
    for bad in [
        'cat <<EOF\nfoo") $(evil)\nEOF',
        'cat <<EOF\nfoo") ($(evil))\nEOF',
        'cat <<EOF\nPath("x.csv").open()\nEOF',
    ]:
        assert ev(bad).decision == "ask", bad


def test_multi_redirect_not_downgraded():
    # Restricting verbatim targets to the last element of the whole s-expression
    # rejected every command with two redirects and downgraded its decision to
    # ask. The structural node-shape guard must accept the canonical shape.
    s = src(deny={"Read": [f"^{HOME_RE}/\\.ssh/.*$"]})
    assert ev("cat ~/.ssh/id_rsa > /tmp/x", s).decision == "deny"
    assert ev("cat ~/.ssh/id_rsa > /tmp/x 2>&1", s).decision == "deny"
    allow = src(allow={"Bash": ["^echo"]})
    single = ev("echo hi > /tmp/a", allow)
    double = ev("echo hi > /tmp/a > /tmp/b", allow)
    assert single.decision == "allow"
    assert double.decision == single.decision


def test_multi_term_cond_not_downgraded():
    # A two-term `[[ ]]` is a canonical cond-and tree (nested 3-child nodes);
    # the whole-text rest check used to reject it and downgrade the deny to ask.
    s = src(deny={"Read": [f"^{HOME_RE}/\\.ssh/.*$"]})
    assert ev("[[ -f ~/.ssh/id_rsa && -f /tmp/x ]]", s).decision == "deny"


def test_stray_close_paren_fails_closed():
    # A `)` where an atom is expected used to yield an empty symbol without
    # advancing, spinning forever and exhausting memory.
    with pytest.raises(main.UnparseableCommand):
        main.read_sexp("(command))")
    with pytest.raises(main.UnparseableCommand):
        main.read_sexp(")")


# ---------------------------------------------------------------------------
# 3. Empty handling
# ---------------------------------------------------------------------------


def test_empty_handling():
    assert ev("").decision == "ask"
    assert ev("").cmds == ["(empty)"]
    assert ev("# comment").cmds == ["(empty)"]
    assert ev(";").decision == "ask"


# ---------------------------------------------------------------------------
# 4. Compound-list aggregation
# ---------------------------------------------------------------------------


def test_aggregation_first_deny_wins():
    r = ev("git status; git push; git log", src(deny={"Bash": ["^git push"]}))
    assert r.decision == "deny"
    assert r.pattern == "^git push"
    assert r.cmds == ["git push"]


def test_aggregation_all_asks_listed():
    r = ev("echo hi & echo bye")
    assert r.decision == "ask"
    assert r.cmds == ["echo hi", "echo bye"]


def test_aggregation_pipe_bare_redirect_child():
    # `|&` becomes a bare `(redirect ">&" 1)` pipe child on the left command.
    r = ev("echo hi |& git")
    assert r.decision == "ask"
    assert "echo hi >& 1" in r.cmds
    assert "git" in r.cmds


def test_aggregation_unsafe_sibling_filtered():
    # allow `echo`; the `$(cmd)` sibling's inner command is unknown -> ask names it.
    r = ev("echo hi; echo $(cmd)", src(allow={"Bash": ["^echo"]}))
    assert r.decision == "ask"
    assert r.cmds == ["cmd"]


# ---------------------------------------------------------------------------
# 5. Flow control (full evaluation)
# ---------------------------------------------------------------------------


def test_flow_if_elif_else():
    s = src(deny={"Bash": ["^ssh"]})
    assert ev("if ssh host; then echo ok; fi", s).decision == "deny"
    assert (
        ev("if false; then echo a; elif ssh host; then echo b; else echo c; fi", s).decision
        == "deny"
    )


def test_flow_while_until():
    s = src(deny={"Bash": ["^ssh"]})
    assert ev("while ssh host; do echo x; done", s).decision == "deny"
    assert ev("until ssh host; do echo x; done", s).decision == "deny"


def test_flow_for_path_arg():
    s = src(deny={"Read": [f"^{HOME_RE}/\\.ssh/.*$"]})
    r = ev("for f in ~/.ssh/*; do cat $f; done", s)
    assert r.decision == "deny"


def test_flow_for_dollar_at_noop():
    r = ev('for x in "$@"; do echo $x; done')
    assert r.decision == "ask"
    assert r.cmds == ["echo $x"]


def test_flow_select_empty_in():
    r = ev("select x in; do echo $x; done")
    assert r.decision == "ask"


def test_flow_arith_for():
    r = ev("for ((i=0; i<3; i++)); do echo $i; done")
    assert r.decision == "ask"


def test_flow_case_all_bodies():
    s = src(deny={"Bash": ["^ssh"]})
    r = ev("case $x in a) ssh host;; b) echo ok;; esac", s)
    assert r.decision == "deny"


def test_flow_case_empty_body():
    r = ev("case $x in a);; b) echo ok;; esac")
    assert r.decision == "ask"
    assert r.cmds == ["echo ok"]


def test_flow_case_pattern_path_arg():
    s = src(deny={"Read": [f"^{HOME_RE}/\\.ssh/.*$"]})
    r = ev("case $x in ~/.ssh/*) echo secret;; esac", s)
    assert r.decision == "deny"


def test_flow_cond_term_path_arg():
    s = src(deny={"Read": [f"^{HOME_RE}/\\.ssh/.*$"]})
    assert ev("[[ -f ~/.ssh/id_rsa ]]", s).decision == "deny"


def test_flow_cond_term_unsafe():
    assert ev('[[ -n "$(cmd)" ]]').decision == "ask"


def test_flow_function():
    assert ev("foo() { ssh host; }", src(deny={"Bash": ["^ssh"]})).decision == "deny"


def test_flow_function_call_allowed():
    # A call to a declared function is not a tool call: its body was already
    # vetted, so it should not fall through to the unknown-command "ask".
    s = src(allow={"Bash": ["^echo\\b"]})
    assert ev("greet() { echo hi; }; greet world", s).decision == "allow"
    assert ev("greet() { echo hi; }; greet world", s).cmds is None


def test_flow_function_call_body_still_vetted():
    # The declaration walks the body, so a denied body still denies the whole
    # command even though the call itself would be auto-allowed.
    s = src(allow={"Bash": ["^echo\\b"]}, deny={"Bash": ["^ssh"]})
    assert ev("f() { ssh host; }; f", s).decision == "deny"
    assert ev("f() { echo hi; }; f() { ssh host; }; f", s).decision == "deny"


def test_flow_function_call_unsafe_arg():
    # Auto-allow does not bypass the structural guard on the call's arguments.
    s = src(allow={"Bash": ["^echo\\b"]})
    assert ev("f() { echo hi; }; f $(rm -rf ~)", s).decision == "ask"


def test_flow_function_call_deny_name_wins():
    # A deny rule on the call itself still beats the implicit function-call allow.
    s = src(allow={"Bash": ["^echo\\b"]}, deny={"Bash": ["^evil$"]})
    assert ev("evil() { echo hi; }; evil", s).decision == "deny"


def test_flow_function_call_wrapper_not_bare():
    # `command f` runs an external command, not the function — no auto-allow.
    s = src(allow={"Bash": ["^echo\\b"]})
    assert ev("f() { echo hi; }; command f", s).decision == "ask"


def test_flow_function_call_path_arg_guard():
    # The call's arguments still get path-argument checking.
    s = src(allow={"Bash": ["^echo\\b"]}, deny={"Read": [f"^{HOME_RE}/\\.ssh/.*$"]})
    assert ev("f() { echo hi; }; f ~/.ssh/id_rsa", s).decision == "deny"


def test_flow_function_nested_and_recursive():
    s = src(allow={"Bash": ["^echo\\b"]})
    assert ev("outer() { inner() { echo hi; }; inner; }; outer", s).decision == "allow"
    assert ev("f() { echo hi; f; }", s).decision == "allow"


def test_flow_function_call_before_def_asks():
    # Source order matters: a call before the declaration is not a function call.
    s = src(allow={"Bash": ["^echo\\b"]})
    assert ev("f; f() { echo hi; }", s).decision == "ask"


def test_flow_coproc():
    assert ev("coproc x { ssh host; }", src(deny={"Bash": ["^ssh"]})).decision == "deny"


def test_flow_arith_ask():
    assert ev("((1+2))").decision == "ask"


def test_flow_time():
    s = src(deny={"Bash": ["^ssh"]})
    assert ev("time ssh host", s).decision == "deny"
    assert ev("time -p ssh host", s).decision == "deny"


def test_flow_negation():
    assert ev("! ssh host", src(deny={"Bash": ["^ssh"]})).decision == "deny"
    # negation is dropped by rable: `! ! true` == `true`.
    assert ev("! ! true").decision == "ask"
    assert ev("! ! true").cmds == ["true"]


# ---------------------------------------------------------------------------
# 6. Structural allow guard (unsafe_construct)
# ---------------------------------------------------------------------------


def test_unsafe_construct_words():
    assert main.unsafe_construct(["echo", "$(cmd)"], []) is True
    assert main.unsafe_construct(["echo", "$((1+2))"], []) is False
    assert main.unsafe_construct(["echo", "$((x + $(cmd)))"], []) is True
    assert main.unsafe_construct(["echo", "`cmd`"], []) is True
    assert main.unsafe_construct(["echo", "${x@P}"], []) is True
    assert main.unsafe_construct(["cat", "<(x)"], []) is True
    assert main.unsafe_construct(["cat", ">(x)"], []) is True
    assert main.unsafe_construct(["echo", "'$(cmd)'"], []) is False


def test_unsafe_construct_prompt_expansion():
    # ${var@P} prompt-string expansion is flagged for any parameter-name length.
    assert main.unsafe_construct(["echo", "${x@P}"], []) is True
    assert main.unsafe_construct(["echo", "${foo@P}"], []) is True
    assert main.unsafe_construct(["echo", "${PATH@P}"], []) is True
    # other parameter transforms are not command-execution vectors.
    assert main.unsafe_construct(["echo", "${x@Q}"], []) is False


def test_unsafe_construct_write_redirects():
    for op in (">", ">>", ">|", "&>", "&>>"):
        assert main.unsafe_construct(["echo"], [(op, "file")]) is True, op
    # string-target fd dup is a write; int target is safe.
    assert main.unsafe_construct(["echo"], [(">&", "output.log")]) is True
    assert main.unsafe_construct(["echo"], [(">&", 1)]) is False
    assert main.unsafe_construct(["echo"], [(">&-", 0)]) is False


def test_unsafe_construct_safe_targets():
    assert main.unsafe_construct(["echo"], [(">", "/dev/null")]) is False
    assert main.unsafe_construct(["echo"], [(">", "/tmp/x")]) is False
    assert main.unsafe_construct(["echo"], [("<<<", "hi")]) is False


def test_unsafe_construct_heredoc_body():
    assert main.unsafe_construct(["cat"], [("<<", "hello $(date)\n")]) is True


# ---------------------------------------------------------------------------
# 7. Word normalization
# ---------------------------------------------------------------------------


def test_normalize_assignments_and_wrappers():
    assert main.normalize_words(["X=1", "rm", "-rf", "~"]) == ["rm", "-rf", "~"]
    assert main.normalize_words(["command", "rm", "-rf", "~"]) == ["rm", "-rf", "~"]
    assert main.normalize_words(["exec", "rm"]) == ["rm"]
    assert main.normalize_words(["builtin", "echo", "x"]) == ["echo", "x"]
    # `eval` re-parses its args as shell code — NOT a transparent wrapper, so
    # it must be left intact for the evaluator to fail closed.
    assert main.normalize_words(["eval", "echo", "x"]) == ["eval", "echo", "x"]
    assert main.normalize_words(["nohup", "rm"]) == ["rm"]


def test_normalize_command_flags():
    assert main.normalize_words(["command", "-v", "ls"]) == ["command", "-v", "ls"]
    assert main.normalize_words(["command", "-V", "ls"]) == ["command", "-V", "ls"]
    assert main.normalize_words(["command", "-p", "rm"]) == ["rm"]
    assert main.normalize_words(["command", "-P", "rm"]) == ["rm"]
    assert main.normalize_words(["command"]) == ["command"]


def test_normalize_quoted_command_name():
    assert main.normalize_words(['"rm"', "-rf"]) == ["rm", "-rf"]
    assert main.normalize_words(["\\rm", "-rf"]) == ["rm", "-rf"]


def test_normalize_timeout():
    assert main.normalize_words(["timeout", "5", "xargs", "-n", "4", "rg", "p"]) == [
        "xargs",
        "-n",
        "4",
        "rg",
        "p",
    ]
    assert main.normalize_words(["timeout", "-s", "KILL", "5", "rm"]) == ["rm"]


def test_normalize_env():
    assert main.normalize_words(["env", "ssh", "host"]) == ["ssh", "host"]
    assert main.normalize_words(["env", "FOO=1", "BAR=2", "ssh", "host"]) == ["ssh", "host"]
    assert main.normalize_words(["env", "-i", "FOO=1", "rm", "-rf"]) == ["rm", "-rf"]
    assert main.normalize_words(["env", "-u", "FOO", "ssh"]) == ["ssh"]
    assert main.normalize_words(["env", "--unset=FOO", "ssh"]) == ["ssh"]
    assert main.normalize_words(["env", "--", "ssh", "host"]) == ["ssh", "host"]
    assert main.normalize_words(["env", "-", "ssh", "host"]) == ["ssh", "host"]
    # `-S`/`--split-string` merge their split words with the trailing args, and
    # `-C`/`--chdir` rebase relative paths — both make the inner command opaque,
    # so the wrapper must be left intact (fail-closed)
    assert main.normalize_words(["env", "-S", "FOO=1", "ssh"]) == ["env", "-S", "FOO=1", "ssh"]
    assert main.normalize_words(["env", "-S", "ssh", "host"]) == ["env", "-S", "ssh", "host"]
    assert main.normalize_words(["env", "--split-string=ssh host"]) == [
        "env",
        "--split-string=ssh host",
    ]
    assert main.normalize_words(["env", "-C", "~/.ssh", "cat", "id_rsa"]) == [
        "env",
        "-C",
        "~/.ssh",
        "cat",
        "id_rsa",
    ]
    assert main.normalize_words(["env", "--chdir=~/.ssh", "ls"]) == ["env", "--chdir=~/.ssh", "ls"]
    # glued short forms are just as opaque -> left intact (fail-closed)
    assert main.normalize_words(["env", "-C~/.ssh", "cat", "id_rsa"]) == [
        "env",
        "-C~/.ssh",
        "cat",
        "id_rsa",
    ]
    assert main.normalize_words(["env", "-Sssh", "host"]) == ["env", "-Sssh", "host"]
    # assignment-shaped arg after the command is preserved, not stripped
    assert main.normalize_words(["env", "grep", "a=b"]) == ["grep", "a=b"]
    # bare env (no inner command) strips to nothing
    assert main.normalize_words(["env"]) == []


def test_normalize_crlf():
    assert main.normalize_words(["rm", "-rf\r"]) == ["rm", "-rf"]


# ---------------------------------------------------------------------------
# 8. Assignment-substitution recursion
# ---------------------------------------------------------------------------


def test_extract_assignment_substitutions():
    assert main.extract_assignment_substitutions(["X=$(git push)"]) == "git push"
    assert main.extract_assignment_substitutions(["A=$(a)", "B=$(b)"]) == "a; b"
    assert main.extract_assignment_substitutions(["export", "X=$(git push)"]) == "git push"
    assert main.extract_assignment_substitutions(["local", "-a", "X=$(git push)"]) == "git push"
    assert main.extract_assignment_substitutions(["declare", "-r", "X=$(git push)"]) == "git push"
    assert main.extract_assignment_substitutions(["readonly", "X=$(git push)"]) == "git push"
    assert main.extract_assignment_substitutions(["typeset", "X=$(git push)"]) == "git push"
    # not a $(...) RHS -> no recursion
    assert main.extract_assignment_substitutions(["X=foo"]) is None
    # trailing material after the single substitution -> no recursion
    assert main.extract_assignment_substitutions(["X=$(a)$(b)"]) is None


def test_assignment_recursion_deny():
    s = src(deny={"Bash": ["^git push"]})
    assert ev("X=$(git push)", s).decision == "deny"
    assert ev("A=$(git status) B=$(git push)", s).decision == "deny"
    assert ev("export X=$(git push)", s).decision == "deny"
    assert ev("local -a X=$(git push)", s).decision == "deny"


def test_assignment_recursion_no_redirect():
    # a redirect on the assignment word disables recursion (normal eval path).
    assert ev("X=$(git push) > /dev/null", src(deny={"Bash": ["^git push"]})).decision == "ask"


def test_is_assignment_only():
    assert main._is_assignment_only(['ids="$1"'])
    assert main._is_assignment_only(["X=1"])
    assert main._is_assignment_only(["export", "X=1"])
    assert main._is_assignment_only(["local", "-a", "X=1"])
    # a real command name (even a wrapper) is not assignment-only
    assert not main._is_assignment_only(["env"])
    assert not main._is_assignment_only(["env", "FOO=1"])
    assert not main._is_assignment_only(["rm", "-rf", "~"])
    # a bare modifier prints the environment -> not assignment-only
    assert not main._is_assignment_only(["export"])
    assert not main._is_assignment_only([])


def test_assignment_only_allowed():
    # a bare assignment runs nothing external -> allow, and never emits an
    # empty match line in the ask prompt.
    assert ev('ids="$1"').decision == "allow"
    assert ev("X=1").decision == "allow"
    assert ev("export X=1").decision == "allow"
    # a quoted command substitution still fails closed to ask.
    assert ev('X="$(foo)"').decision == "ask"
    # a write redirect on an otherwise assignment-only command is still a write.
    assert ev("X=1 > file").decision == "ask"
    # a safe redirect target stays allow.
    assert ev("X=1 > /dev/null").decision == "allow"


def test_bare_wrapper_named_not_blank():
    # A wrapper stripped to nothing (`env`, `env FOO=1`, bare `timeout`) leaves no
    # command name, so the match string was blank; the ask prompt must instead
    # name the command. `env` still asks (it prints the environment).
    r = ev("env")
    assert r.decision == "ask"
    assert r.cmds == ["env"]
    assert ev("env FOO=1").cmds == ["env FOO=1"]
    assert ev("timeout 5").cmds == ["timeout 5"]


def test_wrapper_in_pipeline_no_blank_prompt():
    # `env` as a pipeline head used to normalize to an empty command and surface
    # as a blank "" line in the ask prompt (the git sub-command is unknown here).
    r = ev("env | git status")
    assert r.decision == "ask"
    assert r.cmds == ["env", "git status"]


def test_lone_allowed_substitution_named_not_blank():
    # `$(echo hi)` recurses into `echo hi` (allowed), leaving the outer command
    # with no name; the ask must show the original command, not a blank line.
    r = ev("$(echo hi)", src(allow={"Bash": [r"^echo(\s|$)"]}))
    assert r.decision == "ask"
    assert r.cmds == ["$(echo hi)"]


def test_assignment_line_not_in_prompt():
    # Regression: the assignment `ids="$1"` inside a function body used to
    # normalize to an empty command and surface as a blank "" line in the ask
    # prompt. It must be dropped, leaving only the real sub-commands. (`jq -r .`
    # is now implicitly allowed as a read-only command, so it drops out of the
    # ask prompt.)
    cmd = 'fetch() { ids="$1"; curl -s "https://example.com/?id=$ids" | jq -r .; }\n'
    cmd += 'echo "=== X ==="; fetch "1"'
    r = ev(cmd)
    assert "" not in r.cmds
    assert r.cmds == [
        'curl -s "https://example.com/?id=$ids"',
        'echo "=== X ==="',
    ]


# ---------------------------------------------------------------------------
# 8b. Process-substitution recursion
# ---------------------------------------------------------------------------


def test_extract_procsubs_single():
    assert main.extract_procsubs("<(echo hi)") == ("", ["echo hi"])
    assert main.extract_procsubs(">(echo hi)") == ("", ["echo hi"])


def test_extract_procsubs_embedded_and_multiple():
    assert main.extract_procsubs("x<(date)y") == ("xy", ["date"])
    assert main.extract_procsubs("<(a)<(b)") == ("", ["a", "b"])
    assert main.extract_procsubs("pre<(a)mid>(b)post") == ("premidpost", ["a", "b"])


def test_extract_procsubs_balanced_parens():
    assert main.extract_procsubs("<(echo $(date))") == ("", ["echo $(date)"])
    assert main.extract_procsubs('<(echo "a)b")') == ("", ['echo "a)b"'])


def test_extract_procsubs_quotes_are_literal():
    assert main.extract_procsubs("'<(date)'") == ("'<(date)'", [])
    assert main.extract_procsubs('"<(date)"') == ('"<(date)"', [])


def test_extract_procsubs_unbalanced():
    assert main.extract_procsubs("<(echo hi") is None
    assert main.extract_procsubs("echo <(a") is None


def test_strip_procsubs_unbalanced():
    # strip_procsubs fails closed (None) on an unbalanced `<(`/`>(` marker, so
    # evaluate_command's step-1b guard asks rather than recursing into a
    # half-parsed body. rable never reaches that guard — a spaced `<(` is split
    # off into words, an attached `<(` raises UnparseableCommand (→ ask) — so
    # the contract is asserted here at the function level.
    assert main.strip_procsubs(["x<(y"], []) is None
    assert main.strip_procsubs([], [("<", "<(echo hi")]) is None


def test_strip_procsubs_words_and_redirects():
    w, r, b = main.strip_procsubs(["diff", "<(tr a b)", "<(tr c d)"], [])
    assert w == ["diff"]
    assert r == []
    assert b == ["tr a b", "tr c d"]


def test_strip_procsubs_redirect_target():
    w, r, b = main.strip_procsubs(["cat"], [("<", "<(echo hi)")])
    assert w == ["cat"]
    assert r == []  # the FIFO-only redirect is dropped
    assert b == ["echo hi"]


def test_procsub_recursion_allow():
    # `tr` is allow-listed and `/tmp/` is a safe read target, so recursing into
    # both `<(...)` bodies makes the whole `diff` auto-allowed.
    s = src(allow={"Bash": [r"^diff(\s|$)", r"^tr\s"]})
    assert ev("diff <(tr -s x ' ' < /tmp/a) <(tr -s y ' ' < /tmp/b)", s).decision == "allow"


def test_procsub_recursion_deny():
    # deny propagates out of the subshell — the outer `diff` allow never masks it.
    s = src(allow={"Bash": [r"^diff(\s|$)"]}, deny={"Bash": ["^ssh host"]})
    r = ev("diff <(ssh host)", s)
    assert r.decision == "deny"
    assert r.cmds == ["ssh host"]


def test_procsub_recursion_ask():
    # ask propagates out of the subshell, and the prompt names the inner command.
    s = src(allow={"Bash": [r"^diff(\s|$)"]})
    r = ev("diff <(git push)", s)
    assert r.decision == "ask"
    assert r.cmds == ["git push"]


def test_procsub_recursion_quoted_not_recursed():
    # a quoted `<(` is literal text, not a substitution — `echo` stays allow.
    s = src(allow={"Bash": [r"^echo\s"]})
    assert ev("echo '<(rm -rf ~)'", s).decision == "allow"


def test_procsub_recursion_nested():
    s = src(allow={"Bash": [r"^diff(\s|$)", r"^cat(\s|$)", r"^echo(\s|$)"]})
    assert ev("diff <(cat <(echo hi))", s).decision == "allow"


def test_procsub_recursion_declared_function():
    # a procsub body may call a function declared earlier in the same source;
    # the function's own body is still vetted at its declaration site.
    s = src(allow={"Bash": [r"^diff(\s|$)", r"^tr(\s|$)"]})
    cmd = "f() { tr a b < /tmp/in; }\ndiff <(f) <(f)"
    assert ev(cmd, s).decision == "allow"


# ---------------------------------------------------------------------------
# 8c. Command-substitution recursion
# ---------------------------------------------------------------------------


def test_cmdsub_recursion_allow():
    # `$()` executes inside double quotes, so the allow-listed `dirname` is
    # recursed into and the whole `basename …` is auto-allowed.
    s = src(allow={"Bash": [r"^(basename|dirname)\s"]})
    assert ev('basename "$(dirname "$f")"', s).decision == "allow"


def test_cmdsub_recursion_deny():
    # deny propagates out of the substitution — the outer `echo` allow never
    # masks it, and the prompt names the inner command.
    s = src(allow={"Bash": [r"^echo(\s|$)"]}, deny={"Bash": ["^ssh host"]})
    r = ev('echo "$(ssh host)"', s)
    assert r.decision == "deny"
    assert r.cmds == ["ssh host"]


def test_cmdsub_recursion_ask():
    # ask propagates out of the substitution, and the prompt names the inner command.
    s = src(allow={"Bash": [r"^echo(\s|$)"]})
    r = ev('echo "$(git push)"', s)
    assert r.decision == "ask"
    assert r.cmds == ["git push"]


def test_cmdsub_recursion_nested():
    # nested `$()` — the inner substitution is inside double quotes within the
    # outer body, and both layers are recursed into.
    s = src(allow={"Bash": [r"^echo(\s|$)", r"^date(\s|$)"]})
    assert ev('echo "$(date "$(date)")"', s).decision == "allow"


def test_cmdsub_recursion_unbalanced_ask():
    assert ev('echo "$(cmd"').decision == "ask"


def test_cmdsub_recursion_single_quoted_literal():
    # a single-quoted `$(` is literal text, not a substitution — `echo` stays allow.
    s = src(allow={"Bash": [r"^echo(\s|$)"]})
    assert ev("echo '$(rm -rf ~)'", s).decision == "allow"


def test_cmdsub_redirect_target_ask():
    # `$()` in a redirect target is not recursed (only command words are); the
    # substitution runs and names the file, so the target is unverifiable and
    # must fail closed — for read targets too, not just writes.
    s = src(allow={"Bash": [r"^cat(\s|$)", r"^echo(\s|$)"]})
    assert ev("cat < $(echo foo)", s).decision == "ask"
    assert ev("cat < $(rm -rf /tmp/x)", s).decision == "ask"
    # a `/tmp/`-prefixed write target with a substitution is also unverifiable:
    # `echo` is allow-listed, so only the redirect-target substitution guard can
    # produce the ask here.
    assert ev("echo hi > /tmp/$(date +%s)", s).decision == "ask"


# ---------------------------------------------------------------------------
# 8d. Safe builtins + compound-node redirects
# ---------------------------------------------------------------------------


def test_safe_builtins_allowed():
    for c in ["continue", "continue 2", "break", "return", "exit", "exit 1", "shift", ":"]:
        assert ev(c).decision == "allow"
    # `read` runs nothing external; its stdin comes via a redirect, which the
    # redirect path-check still vets.
    assert ev('read -ra parts <<< "$x"').decision == "allow"


def test_safe_builtin_read_guard():
    # auto-allowing `read` must not open a read bypass: a redirect target is
    # still checked against Read rules.
    s = src(deny={"Read": [f"^{HOME_RE}/\\.ssh/.*$"]})
    assert ev("read x < ~/.ssh/id_rsa", s).decision == "deny"


def test_compound_redirect_write():
    # a write redirect on a compound node is no longer silently allowed: the
    # structural guard downgrades to ask for a non-safe target…
    s = src(allow={"Bash": [r"^echo(\s|$)"]})
    assert ev("{ echo hi; } > ~/.bashrc", s).decision == "ask"
    # …and a safe-prefix target still reaches the mutating deny rules.
    s2 = src(allow={"Bash": [r"^echo(\s|$)"]}, deny={"Edit": ["^/tmp/secret$"]})
    assert ev("{ echo hi; } > /tmp/secret", s2).decision == "deny"


def test_compound_redirect_read():
    # a read redirect on a loop is checked against Read rules (would have been
    # silently allowed before the compound-redirect fix).
    s = src(allow={"Bash": [r"^echo(\s|$)"]}, deny={"Read": [f"^{HOME_RE}/\\.ssh/.*$"]})
    assert ev("while read x; do echo $x; done < ~/.ssh/id_rsa", s).decision == "deny"


def test_xargs_still_asks():
    # bare `xargs` is deliberately kept ask (documented + explicit ask bucket).
    assert ev("xargs").decision == "ask"
    assert ev("xargs -n1").decision == "ask"


# ---------------------------------------------------------------------------
# 9. Canonical match strings
# ---------------------------------------------------------------------------


def test_match_string_quotes_preserved():
    assert main.render_match_string(["git", "-C", '"dir"', "status"], []) == 'git -C "dir" status'


def test_match_string_canonical_spacing():
    s = src(allow={"Bash": ["^git status"]})
    assert ev("git  status", s).decision == "allow"


def test_match_string_quoted_arg_allows():
    s = src(allow={"Bash": ["^git -C ['\\\"]?\\S+['\\\"]? status$"]})
    assert ev('git -C "dir" status', s).decision == "allow"


# ---------------------------------------------------------------------------
# 10. xargs delegation
# ---------------------------------------------------------------------------


def test_xargs_inner():
    assert main.extract_xargs_inner(["xargs", "-n", "4", "rg", "p"]) == ["rg", "p"]
    assert main.extract_xargs_inner(["xargs", "-I{}", "echo"]) == ["echo"]
    assert main.extract_xargs_inner(["xargs", "-I", "{}", "echo"]) == ["echo"]
    # quirk fix: long value-flags with a separate token
    assert main.extract_xargs_inner(["xargs", "--max-args", "4", "rg", "p"]) == ["rg", "p"]
    assert main.extract_xargs_inner(["xargs", "--max-args=4", "rg", "p"]) == ["rg", "p"]
    # bare -> None
    assert main.extract_xargs_inner(["xargs"]) is None
    # bare stdin consumer gets the synthetic placeholder
    assert main.extract_xargs_inner(["xargs", "rg"]) == ["rg", "__xargs_input__"]
    assert main.extract_xargs_inner(["xargs", "grep", "p"]) == ["grep", "p"]


def test_xargs_deny_first():
    s = src(deny={"Bash": ["^xargs"]})
    assert ev("xargs -n 4 rg pattern", s).decision == "deny"


def test_xargs_unsafe_on_original():
    assert ev("xargs -n 4 echo $(cmd)").decision == "ask"


def test_xargs_timeout_composition():
    # normalize strips `timeout 5`; xargs delegates to the unknown `git status`,
    # so the ask must come from the delegation (the outer `xargs` is allowed).
    s = src(allow={"Bash": [r"^xargs(\s|$)"]})
    assert ev("timeout 5 xargs git status", s).decision == "ask"


def test_xargs_arg_file_path_protected():
    # `xargs -a FILE` (and `< FILE`) read FILE as the item source; delegating to
    # the inner command drops that path, so the read-path protection must re-fire.
    home = re.escape(os.path.expanduser("~"))
    s = src(allow={"Bash": ["^echo(\\s|$)"]}, deny={"Read": [f"^{home}/\\.ssh/.*$"]})
    assert ev("xargs -a ~/.ssh/id_rsa echo", s).decision == "deny"
    assert ev("xargs --arg-file ~/.ssh/id_rsa echo", s).decision == "deny"
    assert ev("xargs --arg-file=~/.ssh/id_rsa echo", s).decision == "deny"
    assert ev("xargs echo < ~/.ssh/id_rsa", s).decision == "deny"
    # a value-flag with a separate token BEFORE `-a` must not hide the arg-file
    assert ev("xargs -n 4 -a ~/.ssh/id_rsa echo", s).decision == "deny"
    assert ev("xargs --max-args 4 -a ~/.ssh/id_rsa echo", s).decision == "deny"
    assert ev("xargs -I {} -a ~/.ssh/id_rsa echo", s).decision == "deny"
    # a benign arg-file still delegates to the (allow-listed) inner command
    assert ev("xargs -a /tmp/list.txt echo", s).decision == "allow"


# ---------------------------------------------------------------------------
# 10b. env delegation (command wrapper)
# ---------------------------------------------------------------------------


def test_env_subcommand_evaluated_separately():
    s = src(deny={"Bash": ["^ssh"]})
    assert ev("env ssh host", s).decision == "deny"
    assert ev("env FOO=1 ssh host", s).decision == "deny"
    assert ev("env -i FOO=1 ssh host", s).decision == "deny"


def test_env_allow_subcommand():
    s = src(allow={"Bash": ["^git status"]})
    assert ev("env FOO=1 git status", s).decision == "allow"


def test_env_unsafe_on_original():
    # the structural allow guard runs on the original `env …` words.
    assert ev("env FOO=1 echo $(cmd)", src(allow={"Bash": ["^echo"]})).decision == "ask"


def test_env_bare_asks():
    assert ev("env").decision == "ask"


def test_wrappers_evaluate_subcommand_separately():
    # every wrapper resolves to its inner command, so a deny on the inner name
    # fires regardless of the dressing.
    s = src(deny={"Bash": ["^ssh"]})
    for cmd in [
        "time ssh host",
        "timeout 5 ssh host",
        "nohup ssh host",
        "env ssh host",
        "xargs ssh host",
    ]:
        assert ev(cmd, s).decision == "deny", cmd


def test_wrapper_path_forms_delegate():
    # `/usr/bin/env`, `/bin/timeout`, `/usr/bin/nohup` resolve to their basename
    # and delegate the same as the bare names (deny on the inner name still fires).
    s = src(deny={"Bash": ["^ssh"]}, allow={"Bash": ["^git status"]})
    for cmd in [
        "/usr/bin/env ssh host",
        "/bin/env ssh host",
        "/usr/bin/timeout 5 ssh host",
        "/usr/bin/nohup ssh host",
        "command /usr/bin/env ssh host",
    ]:
        assert ev(cmd, s).decision == "deny", cmd
    assert ev("/usr/bin/env git status", s).decision == "allow"
    assert ev("/usr/bin/nohup git status", s).decision == "allow"


def test_env_opaque_flags_not_delegated():
    # `env -S 'ssh' host x` actually runs `ssh host x` (split words merge with the
    # trailing args); `env -C ~/.ssh cat id_rsa` chdirs so `id_rsa` is the key.
    # Both make the inner command opaque — the wrapper must stay intact -> ask.
    s = src(allow={"Bash": ["^host\\s", "^cat(\\s|$)", "^ls(\\s|$)"]}, deny={"Bash": ["^ssh"]})
    assert ev("env -S ssh host example.com", s).decision == "ask"
    assert ev("env --split-string ssh host example.com", s).decision == "ask"
    assert ev("env --split-string=ssh host", s).decision == "ask"
    assert ev("env -C ~/.ssh cat id_rsa", s).decision == "ask"
    assert ev("env --chdir ~/.ssh ls", s).decision == "ask"
    assert ev("env --chdir=~/.ssh ls", s).decision == "ask"
    # glued short forms must not slip through the opaque-flag guard
    assert ev("env -C~/.ssh cat id_rsa", s).decision == "ask"
    assert ev("env -Sssh host example.com", s).decision == "ask"


def test_eval_fails_closed():
    # `eval` re-parses its argument string as shell code, so `eval "echo; ssh"`
    # actually runs BOTH `echo` and `ssh`; stripping would match `^echo` and
    # silently pass `ssh`. It must fail closed to ask (like `sh -c`).
    s = src(allow={"Bash": ["^echo(\\s|$)", "^host\\s"]}, deny={"Bash": ["^ssh"]})
    assert ev('eval "echo hi; ssh host"', s).decision == "ask"
    assert ev("eval 'ssh host'", s).decision == "ask"
    assert ev("eval ssh host", s).decision == "ask"
    assert ev("builtin eval 'ssh host'", s).decision == "ask"
    assert ev("command eval 'ssh host'", s).decision == "ask"


# ---------------------------------------------------------------------------
# 11. sed safety
# ---------------------------------------------------------------------------


def test_sed_safe_forms():
    assert main.is_safe_sed(["sed", "s/a/b/"]) is True
    assert main.is_safe_sed(["sed", "s/a/b/", "f"]) is True
    assert main.is_safe_sed(["sed", "-n", "s/a/b/p"]) is True
    assert main.is_safe_sed(["sed", "s/a/b/e"]) is False
    assert main.is_safe_sed(["sed", "s/a/b/w"]) is False
    assert main.is_safe_sed(["sed", "-i", "s/a/b/", "f"]) is False
    assert main.is_safe_sed(["sed", "-f", "scr", "f"]) is False


def test_sed_script():
    assert main.is_safe_sed_script("s/a/b/g") is True
    assert main.is_safe_sed_script("5d") is True
    assert main.is_safe_sed_script("1,5s/x/y/") is True
    assert main.is_safe_sed_script("2~3p") is True
    assert main.is_safe_sed_script("/re/p") is True
    assert main.is_safe_sed_script("s/a/b/e") is False
    assert main.is_safe_sed_script("y/a/b/") is False


def test_sed_expression_flag():
    assert main.sed_expression_script(
        "--expression=s/a/b/", ["sed", "--expression=s/a/b/", "f"], 1
    ) == ("s/a/b/", 2)
    assert main.is_safe_sed(["sed", "--expression=s/a/b/", "f"]) is True


def test_sed_script_escaped_delimiter_preserved():
    # `unquote_word` collapses `\/` to `/`, corrupting an escaped delimiter in a
    # quoted script; the script must be validated with backslashes preserved.
    assert main.is_safe_sed(["sed", "-n", r"'/<body/,/<\/body>/p'", "f"]) is True
    assert main.is_safe_sed(["sed", r"'s/a\/b/x/'"]) is True
    # …and still fails closed on the exec/write flags.
    assert main.is_safe_sed(["sed", r"'s/a\/b/x/e'"]) is False


def test_sed_escaped_delimiter_e2e():
    assert ev(r"sed -n '/<body/,/<\/body>/p' README.md").decision == "allow"


def test_unquote_script_same_quote_concat_falls_back():
    # `'a'b'c'` starts and ends with the same quote but is concat-quoted (four
    # quotes, not a surrounding pair); stripping only the outer pair would yield
    # `a'b'c'`, so it must fall back to shell-level unescaping → `abc`.
    assert main.unquote_script("'a'b'c'") == "abc"
    # A real surrounding pair still strips cleanly and preserves backslashes.
    assert main.unquote_script(r"'s/a\/b/x/'") == r"s/a\/b/x/"
    assert main.unquote_script('"s/a/b/"') == "s/a/b/"


def test_sed_stdin_only():
    assert main.is_safe_sed_stdin_only(["sed", "s/a/b/"]) is True
    assert main.is_safe_sed_stdin_only(["sed", "s/a/b/", "f"]) is False


def test_sed_in_place_edit_rule():
    edit_deny = [src(deny={"Edit": [f"^{HOME_RE}/\\.ssh/.*$"]})]
    assert (
        main.is_safe_sed_in_place(["sed", "-i", "s/a/b/", f"{HOME}/.ssh/id_rsa"], edit_deny)
        is False
    )
    assert main.is_safe_sed_in_place(["sed", "-i", "s/a/b/", "/tmp/ok"], edit_deny) is True
    # `..` traversal resolves to the protected path.
    assert (
        main.is_safe_sed_in_place(
            ["sed", "-i", "s/a/b/", f"{HOME}/decoy/../.ssh/id_rsa"], edit_deny
        )
        is False
    )


def test_sed_in_place_implicit_pipeline():
    edit_deny = [src(deny={"Edit": [f"^{HOME_RE}/\\.ssh/.*$"]})]
    assert ev(f"sed -i 's/a/b/' {HOME}/.ssh/id_rsa", *edit_deny).decision == "ask"
    assert ev("sed -i 's/a/b/' /tmp/ok", *edit_deny).decision == "allow"


# ---------------------------------------------------------------------------
# 12. awk safety
# ---------------------------------------------------------------------------


def test_awk_safe_forms():
    assert main.is_safe_awk(["awk", "'{print $1}'", "f"]) is True
    assert main.is_safe_awk(["awk", "'NR==FNR'", "a", "b"]) is True
    assert main.is_safe_awk(["awk", "'/foo|bar/'", "f"]) is True
    assert main.is_safe_awk(["awk", "'$3 > 100'", "f"]) is True
    assert main.is_safe_awk(["awk", "'if (x > y)'", "f"]) is True
    assert main.is_safe_awk(["awk", "'$3 >= 100'", "f"]) is True
    assert main.is_safe_awk(["awk", "'$3 <= 100'", "f"]) is True
    assert main.is_safe_awk(["awk", "'print x >= 5'", "f"]) is True
    assert main.is_safe_awk(["awk", "'{print \"a|b\"}'", "f"]) is True


def test_awk_division():
    for prog in [
        "$2/$1",
        "1/2",
        "a++ / 2",
        "++a / 2",
        "(a+b)/c",
        "$0/2",
        "a[1]/2",
        '"s"/2',
        "a /= 2",
    ]:
        assert main.is_safe_awk_program(prog) is True


def test_awk_regex_starts():
    for prog in ["x = /re/", "print /re/", "~ /re/", "//", "/system/"]:
        assert main.is_safe_awk_program(prog) is True


def test_awk_getline_plain():
    assert main.is_safe_awk_program("getline") is True
    assert main.is_safe_awk_program("getline x") is True
    assert main.is_safe_awk_program("while ((getline x) > 0)") is True


def test_awk_flags_and_binaries():
    assert main.is_safe_awk(["awk", "-F:", "'{print $1}'", "f"]) is True
    assert main.is_safe_awk(["awk", "-v", "x=1", "'{print}'", "f"]) is True
    assert main.is_safe_awk(["awk", "-vx=1", "'{print}'", "f"]) is True
    assert main.is_safe_awk(["awk", "--version"]) is True
    assert main.is_safe_awk(["mawk", "'{print}'", "f"]) is True
    assert main.is_safe_awk(["nawk", "'{print}'", "f"]) is True
    assert main.is_safe_awk(["/usr/bin/awk", "'{print}'", "f"]) is True


def test_awk_unsafe_constructs():
    assert main.is_safe_awk_program("system(") is False
    assert main.is_safe_awk_program('"cmd" | getline') is False
    assert main.is_safe_awk_program('print x | "cmd"') is False
    assert main.is_safe_awk_program("print x |& cmd") is False
    assert main.is_safe_awk_program('getline < "f"') is False
    assert main.is_safe_awk_program('while ((getline x < "f") > 0)') is False
    assert main.is_safe_awk_program('getline a[1] < "f"') is False
    assert main.is_safe_awk_program('print x > "f"') is False
    assert main.is_safe_awk_program('print x >> "f"') is False
    assert main.is_safe_awk_program("print x>y") is False
    assert main.is_safe_awk_program('print (a) > "f"') is False
    assert main.is_safe_awk_program('printf("%s",x) > "f"') is False
    assert main.is_safe_awk_program('print a?b:c > "f"') is False
    assert main.is_safe_awk_program('print x \\\n > "f"') is False
    assert main.is_safe_awk_program('"/inet/tcp/0/127.0.0.1/80"') is False
    assert main.is_safe_awk_program("@load") is False
    assert main.is_safe_awk_program("@include") is False
    assert main.is_safe_awk_program('f="system"; @f("id")') is False
    assert main.is_safe_awk_program("SYMTAB") is False
    assert main.is_safe_awk_program("FUNCTAB") is False
    assert main.is_safe_awk_program("dbmopen") is False


def test_awk_unsafe_flags():
    assert main.is_safe_awk(["awk", "-i", "inplace", "'{print}'", "f"]) is False
    assert main.is_safe_awk(["awk", "-l", "lib", "'{print}'", "f"]) is False
    assert main.is_safe_awk(["awk", "-E", "'{print}'", "f"]) is False
    assert main.is_safe_awk(["awk", "-f", "file", "f"]) is False
    assert main.is_safe_awk(["awk", "-W", "compat", "'{print}'", "f"]) is False
    assert main.is_safe_awk(["awk", "-d", "'{print}'", "f"]) is False
    assert main.is_safe_awk(["awk", "-p", "'{print}'", "f"]) is False
    assert main.is_safe_awk(["awk", "-o", "'{print}'", "f"]) is False
    assert main.is_safe_awk(["awk", "--profile", "'{print}'", "f"]) is False
    assert main.is_safe_awk(["awk", "-x", "'{print}'", "f"]) is False


def test_awk_no_or_bad_program():
    assert main.is_safe_awk(["awk"]) is False
    assert main.is_safe_awk(["awk", "''"]) is False
    assert main.is_safe_awk(["awk", '"{print}"', "f"]) is False
    assert main.is_safe_awk(["awk", "{print}", "f"]) is False
    assert main.is_safe_awk(["awk", '"$x"', "f"]) is False


def test_awk_unclosed_fail_closed():
    assert main.is_safe_awk_program('{print "unclosed') is False
    assert main.is_safe_awk_program("{print") is False
    assert main.is_safe_awk_program("x = /re") is False
    assert main.is_safe_awk_program("(x") is False
    assert main.is_safe_awk_program("print x }") is False


# ---------------------------------------------------------------------------
# 13. Path-argument checking
# ---------------------------------------------------------------------------


def test_path_arg_credential_deny():
    s = src(allow={"Bash": ["^cat"]}, deny={"Read": [f"^{HOME_RE}/\\.ssh/.*$"]})
    assert ev("cat ~/.ssh/id_rsa", s).decision == "deny"


def test_path_arg_traversal():
    s = src(allow={"Bash": ["^cat"]}, deny={"Read": [f"^{HOME_RE}/\\.ssh/.*$"]})
    assert ev("cat ~/decoy/../.ssh/id_rsa", s).decision == "deny"


def test_path_arg_embedded_quote():
    s = src(allow={"Bash": ["^cat"]}, deny={"Read": [f"^{HOME_RE}/\\.ssh/.*$"]})
    assert ev(f'cat "{HOME}/.ssh/id_rsa"', s).decision == "deny"


def test_path_arg_read_allow_override():
    cat_allow = src(allow={"Bash": ["^cat"], "Read": [f"^{HOME_RE}/\\.ssh/id_rsa$"]})
    cred = src(deny={"Read": [f"^{HOME_RE}/\\.ssh/.*$"]})
    assert ev(f"cat {HOME}/.ssh/id_rsa", cat_allow, cred).decision == "allow"
    assert ev(f"cat {HOME}/.ssh/id_rsa", src(allow={"Bash": ["^cat"]}), cred).decision == "deny"


def test_path_arg_trailing_slash():
    s = src(allow={"Bash": ["^cat"]}, deny={"Read": [f"^{HOME_RE}/\\.ssh/$"]})
    assert ev(f"cat {HOME}/.ssh", s).decision == "deny"


def test_path_arg_redirect_target():
    s = src(allow={"Bash": ["^cat"]}, deny={"Read": [f"^{HOME_RE}/\\.ssh/.*$"]})
    # read-redirect to a credential is caught (was silently allowed).
    assert ev("cat < ~/.ssh/id_rsa", s).decision == "deny"
    assert ev(f"cat < {HOME}/.ssh/config", s).decision == "deny"
    # heredoc delimiter / here-string content are literal strings, not file paths.
    assert ev("cat <<EOF\nhello\nEOF", s).decision == "allow"
    assert ev(f"cat <<< {HOME}/.ssh/id_rsa", s).decision == "allow"


def test_operand_roles_table():
    # Destination-last commands: sources are inputs, the last operand is output.
    assert main._operand_roles("cp", ["a", "b"], None) == [(True, False), (False, True)]
    assert main._operand_roles("install", ["a", "b"], None) == [(True, False), (False, True)]
    assert main._operand_roles("ln", ["a", "b"], None) == [(True, False), (False, True)]
    assert main._operand_roles("rsync", ["a", "b", "c"], None) == [
        (True, False),
        (True, False),
        (False, True),
    ]
    # mv sources are read *and* removed; -t moves the destination index.
    assert main._operand_roles("mv", ["a", "b"], None) == [(True, True), (False, True)]
    assert main._operand_roles("mv", ["dest", "src"], 0) == [(False, True), (True, True)]
    # All-output commands (write/create/delete): every operand is output.
    for name in ("rm", "rmdir", "unlink", "truncate", "shred", "mkdir"):
        assert main._operand_roles(name, ["a", "b"], None) == [(False, True), (False, True)], name
    # Output-via-flag commands: the flag value is the output, the rest inputs.
    for name in ("pandoc", "mutool", "yt-dlp", "unzip"):
        assert main._operand_roles(name, ["in", "out"], None) == [(True, False), (True, False)], (
            name
        )
        assert main._operand_roles(name, ["in", "out"], 1) == [(True, False), (False, True)], name
    # First-input-second-output commands.
    assert main._operand_roles("pdftotext", ["in"], None) == [(True, False)]
    assert main._operand_roles("pdftotext", ["in", "out"], None) == [(True, False), (False, True)]
    assert main._operand_roles("tesseract", ["in", "out"], None) == [(True, False), (False, True)]
    # Read-only default, and sed -i flips operands to output.
    assert main._operand_roles("grep", ["a", "b"], None) == [(True, False), (True, False)]
    assert main._operand_roles("sed", ["a"], None) == [(True, False)]
    assert main._operand_roles("sed", ["a"], None, sed_in_place=True) == [(False, True)]


def test_io_path_writer_operand_classification(monkeypatch):
    # E2: `sort -o`/`--output` writes its flag value; `xxd IN OUT` and
    # `uniq IN OUT` write their second positional operand.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    inputs, outputs = main._io_paths("sort", ["sort", "-o", "out", "in"], [])
    assert inputs == [main._resolve_path("in")]
    assert outputs == [main._resolve_path("out")]
    inputs, outputs = main._io_paths("sort", ["sort", "--output=out", "in"], [])
    assert inputs == [main._resolve_path("in")]
    assert outputs == [main._resolve_path("out")]
    inputs, outputs = main._io_paths("sort", ["sort", "--out=out", "in"], [])
    assert inputs == [main._resolve_path("in")]
    assert outputs == [main._resolve_path("out")]
    inputs, outputs = main._io_paths("sort", ["sort", "--out", "out", "in"], [])
    assert inputs == [main._resolve_path("in")]
    assert outputs == [main._resolve_path("out")]
    inputs, outputs = main._io_paths("sort", ["sort", "-no", "out", "in"], [])
    assert inputs == [main._resolve_path("in")]
    assert outputs == [main._resolve_path("out")]
    inputs, outputs = main._io_paths("xxd", ["xxd", "in", "out"], [])
    assert inputs == [main._resolve_path("in")]
    assert outputs == [main._resolve_path("out")]
    inputs, outputs = main._io_paths("uniq", ["uniq", "in", "out"], [])
    assert inputs == [main._resolve_path("in")]
    assert outputs == [main._resolve_path("out")]


def test_io_path_sort_separator_value_not_output(monkeypatch):
    # F14: in `sort -to in`, the `o` is -t's separator value, not `-o`, so `in`
    # stays an input. A bundled `-no` still marks its value as an output.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    inputs, outputs = main._io_paths("sort", ["sort", "-to", "in"], [])
    assert inputs == [main._resolve_path("in")]
    assert outputs == []
    inputs, outputs = main._io_paths("sort", ["sort", "-no", "out", "in"], [])
    assert inputs == [main._resolve_path("in")]
    assert outputs == [main._resolve_path("out")]


def test_io_path_xxd_uniq_output_protected(monkeypatch):
    # E2 end-to-end: the second operand of xxd/uniq is a write, so writing a
    # protected policy file must hit the self-protection ask (not allow).
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(allow={"Bash": ["^xxd", "^uniq"]})
    assert ev("xxd in.txt .claude/permissions.json", s).decision == "ask"
    assert ev("uniq in.txt .claude/permissions.json", s).decision == "ask"


def test_io_path_sort_abbrev_output_protected(monkeypatch):
    # Residual fix: `sort --out=FILE`/`--out FILE`/`-no FILE` name an output via
    # abbreviation/bundling, so a protected target must still be caught under an
    # explicit broad `^sort` allow (the implicit-allow gate does not apply here).
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(allow={"Bash": ["^sort"]})
    assert ev("sort --out=.claude/permissions.json in.txt", s).decision == "ask"
    assert ev("sort --out .claude/permissions.json in.txt", s).decision == "ask"
    assert ev("sort -no .claude/permissions.json in.txt", s).decision == "ask"


def test_io_path_cp_dest_mutating_deny(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(allow={"Bash": ["^cp"]}, deny={"Edit": [f"^{HOME_RE}/dest$"]})
    assert ev(f"cp {HOME}/src {HOME}/dest", s).decision == "deny"


def test_io_path_cp_dest_read_deny_noop(monkeypatch):
    # Writing to a path is not reading it: a Read deny on the destination does
    # not block the copy.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(allow={"Bash": ["^cp"]}, deny={"Read": [f"^{HOME_RE}/dest$"]})
    assert ev(f"cp {HOME}/src {HOME}/dest", s).decision == "allow"


def test_io_path_cp_source_read_deny(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(allow={"Bash": ["^cp"]}, deny={"Read": [f"^{HOME_RE}/src$"]})
    assert ev(f"cp {HOME}/src {HOME}/dest", s).decision == "deny"


def test_io_path_mv_source_mutating_deny(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(allow={"Bash": ["^mv"]}, deny={"Edit": [f"^{HOME_RE}/src$"]})
    assert ev(f"mv {HOME}/src {HOME}/dest", s).decision == "deny"


def test_io_path_rm_mutating_deny(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(allow={"Bash": ["^rm"]}, deny={"Edit": [f"^{HOME_RE}/foo$"]})
    assert ev(f"rm {HOME}/foo", s).decision == "deny"


def test_io_path_rm_read_deny_noop(monkeypatch):
    # Deleting a file is a mutation; a Read deny alone does not block it.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(allow={"Bash": ["^rm"]}, deny={"Read": [f"^{HOME_RE}/foo$"]})
    assert ev(f"rm {HOME}/foo", s).decision == "allow"


def test_io_path_sed_in_place_mutating_deny(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(allow={"Bash": ["^sed"]}, deny={"Edit": [f"^{HOME_RE}/foo$"]})
    assert ev(f"sed -i 's/a/b/' {HOME}/foo", s).decision == "deny"


def test_io_path_write_redirect_mutating_deny(monkeypatch):
    # A write redirect to a safe path is governed by mutating rules.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(allow={"Bash": ["^cat"]}, deny={"Edit": ["^/tmp/out$"]})
    assert ev("cat /etc/hostname > /tmp/out", s).decision == "deny"


def test_io_path_fd_dup_redirect_not_a_path(monkeypatch):
    # Numeric fd dups (`2>&1`, `0<&1`) and fd closes (`>&-`) are file descriptors,
    # not file paths: a broad mutating/read deny must not fire on `/cwd/1`/`/cwd/0`.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    mut = src(allow={"Bash": ["^cat"]}, deny={"Edit": [".*"]})
    assert ev("cat foo 2>&1", mut).decision == "allow"
    assert ev("cat foo 0<&1", mut).decision == "allow"
    echo = src(allow={"Bash": ["^echo"]}, deny={"Edit": [".*"]})
    assert ev("echo hi >&1", echo).decision == "allow"
    assert ev("echo hi >&-", echo).decision == "allow"
    read = src(allow={"Bash": ["^cat"]}, deny={"Read": [".*"]})
    assert ev("cat 0<&1", read).decision == "allow"


def test_io_path_unknown_tool_read_only(monkeypatch):
    # Unknown commands keep the conservative default: operands are inputs (Read).
    # (`mycmd` is genuinely unknown; `file` is in READ_ONLY_COMMANDS.)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    edit = src(allow={"Bash": ["^mycmd"]}, deny={"Edit": [f"^{HOME_RE}/foo$"]})
    read = src(allow={"Bash": ["^mycmd"]}, deny={"Read": [f"^{HOME_RE}/foo$"]})
    assert ev(f"mycmd {HOME}/foo", edit).decision == "allow"
    assert ev(f"mycmd {HOME}/foo", read).decision == "deny"


def test_io_path_mkdir_mutating_deny(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(allow={"Bash": ["^mkdir"]}, deny={"Edit": [f"^{HOME_RE}/newdir$"]})
    assert ev(f"mkdir {HOME}/newdir", s).decision == "deny"


def test_io_path_mkdir_read_deny_noop(monkeypatch):
    # Creating a directory is a mutation; a Read deny alone does not block it.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(allow={"Bash": ["^mkdir"]}, deny={"Read": [f"^{HOME_RE}/newdir$"]})
    assert ev(f"mkdir {HOME}/newdir", s).decision == "allow"


def test_io_path_pandoc_output_flag(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    edit = src(allow={"Bash": ["^pandoc"]}, deny={"Edit": [f"^{HOME_RE}/out\\.html$"]})
    read = src(allow={"Bash": ["^pandoc"]}, deny={"Read": [f"^{HOME_RE}/in\\.md$"]})
    # The -o/--output value is the output (mutating); the input is read.
    assert ev(f"pandoc {HOME}/in.md -o {HOME}/out.html", edit).decision == "deny"
    assert ev(f"pandoc {HOME}/in.md --output={HOME}/out.html", edit).decision == "deny"
    assert ev(f"pandoc {HOME}/in.md --output {HOME}/out.html", edit).decision == "deny"
    assert ev(f"pandoc {HOME}/in.md -o {HOME}/out.html", read).decision == "deny"
    # A Read deny on the output does not block (the output is not read).
    ro = src(allow={"Bash": ["^pandoc"]}, deny={"Read": [f"^{HOME_RE}/out\\.html$"]})
    assert ev(f"pandoc {HOME}/in.md -o {HOME}/out.html", ro).decision == "allow"
    assert ev(f"pandoc {HOME}/in.md --output {HOME}/out.html", ro).decision == "allow"


def test_io_path_unzip_directory_flag(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(allow={"Bash": ["^unzip"]}, deny={"Edit": [f"^{HOME_RE}/extract$"]})
    assert ev(f"unzip {HOME}/a.zip -d {HOME}/extract", s).decision == "deny"


def test_io_path_mutool_output_flag(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(allow={"Bash": ["^mutool"]}, deny={"Edit": [f"^{HOME_RE}/out\\.pdf$"]})
    assert ev(f"mutool convert -o {HOME}/out.pdf {HOME}/in.pdf", s).decision == "deny"


def test_io_path_pdftotext_second_output(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    # Second positional is the output; a lone PDF is read-only.
    edit = src(allow={"Bash": ["^pdftotext"]}, deny={"Edit": [f"^{HOME_RE}/out\\.txt$"]})
    assert ev(f"pdftotext {HOME}/in.pdf {HOME}/out.txt", edit).decision == "deny"
    assert (
        ev(
            f"pdftotext {HOME}/in.pdf",
            src(allow={"Bash": ["^pdftotext"]}, deny={"Edit": [f"^{HOME_RE}/in\\.pdf$"]}),
        ).decision
        == "allow"
    )
    assert (
        ev(
            f"pdftotext {HOME}/in.pdf",
            src(allow={"Bash": ["^pdftotext"]}, deny={"Read": [f"^{HOME_RE}/in\\.pdf$"]}),
        ).decision
        == "deny"
    )


def test_io_path_tesseract_second_output(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(allow={"Bash": ["^tesseract"]}, deny={"Edit": [f"^{HOME_RE}/outbase$"]})
    assert ev(f"tesseract {HOME}/in.png {HOME}/outbase", s).decision == "deny"


def test_io_path_yt_dlp_output_flag(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(allow={"Bash": ["^yt-dlp"]}, deny={"Edit": [f"^{HOME_RE}/dl/vid\\.mp4$"]})
    assert ev(f"yt-dlp -o {HOME}/dl/vid.mp4 https://example.com", s).decision == "deny"


# ---------------------------------------------------------------------------
# 14. Project file ops
# ---------------------------------------------------------------------------

PROJ = f"{HOME}/proj"


def test_project_file_op_inside_outside(monkeypatch):
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: True)
    assert main.evaluate_project_file_op(["rm", PROJ + "/foo"], [src()], PROJ).decision == "allow"
    assert main.evaluate_project_file_op(["rm", f"{HOME}/other/foo"], [src()], PROJ) is None
    assert main.evaluate_project_file_op(["rm", PROJ + "/.claude/foo"], [src()], PROJ) is None
    assert main.evaluate_project_file_op(["rm", PROJ + "/.git/foo"], [src()], PROJ) is None


def test_project_file_op_target_dir_forms(monkeypatch):
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: True)
    assert (
        main.evaluate_project_file_op(
            ["cp", "-t", PROJ + "/d", PROJ + "/a"], [src()], PROJ
        ).decision
        == "allow"
    )
    assert (
        main.evaluate_project_file_op(
            ["cp", "-t" + PROJ + "/d", PROJ + "/a"], [src()], PROJ
        ).decision
        == "allow"
    )
    assert (
        main.evaluate_project_file_op(
            ["cp", "-rt" + PROJ + "/d", PROJ + "/a"], [src()], PROJ
        ).decision
        == "allow"
    )
    assert (
        main.evaluate_project_file_op(
            ["cp", "--target-directory=" + PROJ + "/d", PROJ + "/a"], [src()], PROJ
        ).decision
        == "allow"
    )


def test_project_file_op_gio_trash(monkeypatch):
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: True)
    assert (
        main.evaluate_project_file_op(["gio", "trash", PROJ + "/foo"], [src()], PROJ).decision
        == "allow"
    )
    assert main.evaluate_project_file_op(["gio", "list", PROJ + "/foo"], [src()], PROJ) is None


def test_project_file_op_policy_wins(monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", PROJ)
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: True)
    assert ev("rm " + PROJ + "/foo", src(deny={"Bash": ["^rm"]})).decision == "deny"
    assert ev("rm " + PROJ + "/foo").decision == "allow"


def test_project_file_op_no_project_dir(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    assert ev("rm " + PROJ + "/foo").decision == "ask"


def test_project_file_op_outside_mutation_allowlisted(monkeypatch):
    # A Bash file op against a target mutation-allow-listed outside the project
    # (the global `^/tmp/` allow) is auto-allowed instead of asking.
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", PROJ)
    s = src(allow={"Edit": ["^/tmp/"]})
    assert main.evaluate_project_file_op(["cp", "/tmp/a", "/tmp/b"], [s], PROJ).decision == "allow"
    assert main.evaluate_project_file_op(["mv", "/tmp/a", "/tmp/b"], [s], PROJ).decision == "allow"
    assert main.evaluate_project_file_op(["rm", "/tmp/x"], [s], PROJ).decision == "allow"
    # Outside the project and NOT mutation-allow-listed: still asks.
    assert main.evaluate_project_file_op(["cp", "/tmp/a", "/etc/b"], [s], PROJ) is None
    assert main.evaluate_project_file_op(["cp", HOME + "/x", "/tmp/b"], [s], PROJ) is None


def test_cp_tmp_allowlisted_end_to_end(monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", PROJ)
    s = src(allow={"Edit": ["^/tmp/"]})
    assert ev("cp /tmp/orig.md /tmp/copy.md", s).decision == "allow"


def test_project_file_op_sensitive_dir_allowlisted(monkeypatch):
    # A `.claude`/`.git` path is normally un-vettable in bulk and asks, but a
    # specific path mutation-allow-listed (e.g. `.claude/**/*.md`) is trusted.
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: False)
    s = src(allow={"Edit": [r"^/work/\.claude/.*\.md$"]})
    assert (
        main.evaluate_project_file_op(["rm", "/work/.claude/foo.md"], [s], "/work").decision
        == "allow"
    )
    # The allow-listed destination is trusted, but an untracked non-allow-listed
    # source still gates the copy.
    assert (
        main.evaluate_project_file_op(["cp", "/work/a.md", "/work/.claude/b.md"], [s], "/work")
        is None
    )
    # Non-.md and non-allow-listed paths in the sensitive dir still ask.
    assert main.evaluate_project_file_op(["rm", "/work/.claude/foo.txt"], [s], "/work") is None
    assert (
        main.evaluate_project_file_op(["rm", "/work/.claude/settings.json"], [s], "/work") is None
    )
    assert main.evaluate_project_file_op(["rm", "/work/.git/config"], [s], "/work") is None


def test_project_file_op_tee_allowlisted_end_to_end(monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/work")
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: False)
    s = src(allow={"Edit": [r"^/work/\.claude/.*\.md$"]})
    assert ev("tee .claude/foo.md < /tmp/a.md", s).decision == "allow"
    assert ev("tee .claude/foo.txt < /tmp/a.md", s).decision == "ask"
    assert ev("tee -a .claude/notes/x.md < /tmp/a.md", s).decision == "allow"


def test_redirect_to_mutation_allowlisted_target(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(
        allow={"Bash": [r"^echo(\s|$)"], "Edit": [r"^/work/\.claude/.*\.md$"]},
    )
    assert ev("echo hi > /work/.claude/foo.md", s).decision == "allow"
    assert ev("echo hi >> /work/.claude/notes/foo.md", s).decision == "allow"
    # A target that is not mutation-allow-listed still asks.
    assert ev("echo hi > /work/.claude/foo.txt", s).decision == "ask"
    assert ev("echo hi > /work/other/foo.md", s).decision == "ask"
    # A substitution in the write target still fails closed.
    assert ev("echo hi > /work/.claude/$(x).md", s).decision == "ask"


def test_redirect_allowlisted_target_deny_blocks_allow(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    global_allow = src(allow={"Bash": [r"^echo(\s|$)"], "Edit": [r"^/work/\.claude/.*\.md$"]})
    project_deny = src(deny={"Edit": [r"^/work/\.claude/secret\.md$"]})
    # A higher-priority deny on the target blocks the auto-allow; the redirect
    # targets a non-safe path, so it fails closed to ask rather than deny.
    assert ev("echo hi > /work/.claude/secret.md", project_deny, global_allow).decision == "ask"


def test_project_file_op_untracked_asks(monkeypatch):
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: False)
    assert main.evaluate_project_file_op(["rm", PROJ + "/foo"], [src()], PROJ) is None


def test_project_file_op_mutating_allowlist_carves_out_untracked(monkeypatch):
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: False)
    s = src(allow={"Edit": [f"^{re.escape(PROJ)}/foo$"]})
    assert main.evaluate_project_file_op(["rm", PROJ + "/foo"], [s], PROJ).decision == "allow"


def test_project_file_op_read_allowlist_does_not_carve_out(monkeypatch):
    # A Read allow authorizes read-only access, not deletion — the untracked
    # file still falls through to ask.
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: False)
    s = src(allow={"Read": [f"^{re.escape(PROJ)}/foo$"]})
    assert main.evaluate_project_file_op(["rm", PROJ + "/foo"], [s], PROJ) is None


def test_project_file_op_allowlist_does_not_cover_other_path(monkeypatch):
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: False)
    s = src(allow={"Edit": [f"^{re.escape(PROJ)}/foo$"]})
    # `foo` is mutating-allow-listed (exempt); `bar` is not -> still asks.
    assert main.evaluate_project_file_op(["rm", PROJ + "/foo", PROJ + "/bar"], [s], PROJ) is None


def test_project_file_op_deny_beats_allowlist(monkeypatch):
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: False)
    path = f"^{re.escape(PROJ)}/foo$"
    deny_src = src(deny={"Edit": [path]})
    allow_src = src(allow={"Edit": [path]})
    # A mutating allowlist alone exempts `rm`, so this call consults `allow_src`
    # (remove it from the list and the result drops to ask, failing here).
    assert (
        main.evaluate_project_file_op(["rm", PROJ + "/foo"], [allow_src], PROJ).decision == "allow"
    )
    # Same source: allow outranks deny, so the collapsed allow wins.
    s = src(allow={"Edit": [path]}, deny={"Edit": [path]})
    assert main.evaluate_project_file_op(["rm", PROJ + "/foo"], [s], PROJ).decision == "allow"
    # rm deletes `foo`; the higher-priority mutating deny beats the allowlist.
    assert (
        main.evaluate_project_file_op(["rm", PROJ + "/foo"], [deny_src, allow_src], PROJ).decision
        == "deny"
    )


def test_project_file_op_root_delete_denied(monkeypatch):
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: True)
    assert main.evaluate_project_file_op(["rm", PROJ], [src()], PROJ).decision == "deny"
    assert main.evaluate_project_file_op(["rmdir", PROJ], [src()], PROJ).decision == "deny"
    assert main.evaluate_project_file_op(["gio", "trash", PROJ], [src()], PROJ).decision == "deny"
    assert (
        main.evaluate_project_file_op(["mv", PROJ, PROJ + "/x"], [src()], PROJ).decision == "deny"
    )
    # cp never removes the project root, so a root operand is not a hard deny
    # (git-tracking is stubbed true here, so it auto-allows rather than asking
    # on the untracked "backup" destination — either way, not a deny).
    assert (
        main.evaluate_project_file_op(["cp", PROJ, PROJ + "/backup"], [src()], PROJ).decision
        != "deny"
    )


def test_project_file_op_mv_target_dir_dest(monkeypatch):
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: True)
    # A -t/--target-directory destination is not a removed source, so moving a
    # file *into* the project root is not a false "project root removal".
    assert (
        main.evaluate_project_file_op(["mv", "-t", PROJ, PROJ + "/a"], [src()], PROJ).decision
        == "allow"
    )
    assert (
        main.evaluate_project_file_op(["mv", "-t" + PROJ, PROJ + "/a"], [src()], PROJ).decision
        == "allow"
    )
    assert (
        main.evaluate_project_file_op(
            ["mv", "--target-directory=" + PROJ, PROJ + "/a"], [src()], PROJ
        ).decision
        == "allow"
    )
    assert (
        main.evaluate_project_file_op(
            ["mv", "--target-directory", PROJ, PROJ + "/a"], [src()], PROJ
        ).decision
        == "allow"
    )
    # Destination index is found regardless of where the -t flag sits.
    assert (
        main.evaluate_project_file_op(["mv", PROJ + "/a", "-t", PROJ], [src()], PROJ).decision
        == "allow"
    )
    # But moving the project root as a -t SOURCE is still a root removal.
    assert (
        main.evaluate_project_file_op(["mv", "-t", PROJ + "/sub", PROJ], [src()], PROJ).decision
        == "deny"
    )


def test_resolve_path_unit(monkeypatch):
    base = "/work"
    assert main._resolve_path("/abs/path", base) == "/abs/path"
    assert main._resolve_path("/a/./b/../c", base) == "/a/c"
    assert main._resolve_path("~/x", base) == HOME + "/x"
    assert main._resolve_path("foo", base) == "/work/foo"
    assert main._resolve_path("./foo", base) == "/work/foo"
    assert main._resolve_path(".", base) == "/work"
    assert main._resolve_path("..", base) == "/"
    assert main._resolve_path("../foo", base) == "/foo"
    # `~user` is delegated to expanduser (fixes the old literal-relative mis-resolve
    # for users that exist); unknown users fall back to the base dir like before.
    user = os.path.basename(HOME)
    if os.path.expanduser("~" + user) != "~" + user:
        assert main._resolve_path("~" + user + "/x", base) == HOME + "/x"
    # Without base_dir, relative paths resolve against $CLAUDE_PROJECT_DIR.
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", base)
    assert main._resolve_path("bar") == "/work/bar"
    # `file:` URLs resolve to the local path they address, so they can't dodge
    # the path guards.
    assert main._resolve_path("file:///etc/shadow", base) == "/etc/shadow"
    assert main._resolve_path("file://localhost/etc/shadow", base) == "/etc/shadow"
    assert main._resolve_path("file:/etc/shadow", base) == "/etc/shadow"
    assert main._resolve_path("file:///etc/sha%64ow", base) == "/etc/shadow"
    assert main._resolve_path("FILE:///etc/shadow", base) == "/etc/shadow"
    # Leading slash runs collapse to one — POSIX treats `/etc` and `//etc` as
    # the same file, so `//` must not evade an anchored deny rule.
    assert main._resolve_path("//etc/shadow", base) == "/etc/shadow"
    assert main._resolve_path("file:////etc/shadow", base) == "/etc/shadow"


def test_extract_path_args_resolves_relative(monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/work")
    assert main.extract_path_args(["foo", "-flag", "./x", "..", ".", "/abs", "~/y"]) == [
        "/work/foo",
        "/work/x",
        "/",
        "/work",
        "/abs",
        HOME + "/y",
    ]


def test_io_path_relative_operand_deny(monkeypatch):
    # Bare relative operands (`.ssh/id_rsa`) resolve against the project dir and
    # are checked, instead of being silently dropped.
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", HOME)
    read = src(allow={"Bash": ["^cat"]}, deny={"Read": [f"^{HOME_RE}/\\.ssh/"]})
    assert ev("cat .ssh/id_rsa", read).decision == "deny"
    edit = src(allow={"Bash": ["^mkdir"]}, deny={"Edit": [f"^{HOME_RE}/\\.ssh/"]})
    assert ev("mkdir .ssh/newdir", edit).decision == "deny"


def test_io_path_relative_redirect_deny(monkeypatch):
    # A relative input-redirect target resolves and is read-checked.
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", HOME)
    read = src(allow={"Bash": ["^cat"]}, deny={"Read": [f"^{HOME_RE}/\\.ssh/"]})
    assert ev("cat < .ssh/id_rsa", read).decision == "deny"


def test_io_path_url_operand_not_read_as_path(monkeypatch):
    # A URL operand is not a filesystem path: a fetch whose URL ends in `.env`
    # must not resolve to `<cwd>/https:/…/.env` and hit the `.env` deny.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(allow={"Bash": ["^yt-dlp"]}, deny={"Read": [r"/?\.env[^/]*$"]})
    assert ev("yt-dlp -o /tmp/v.mp4 https://example.com/.env", s).decision == "allow"


def test_io_path_url_operand_broad_read_deny_noop(monkeypatch):
    # A broad Read deny still must not fire on the URL operand.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(allow={"Bash": ["^yt-dlp"]}, deny={"Read": [".*"]})
    assert ev("yt-dlp -o /tmp/v.mp4 https://example.com", s).decision == "allow"


def test_io_path_wget_url_env_suffix_not_denied(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(allow={"Bash": ["^wget"]}, deny={"Read": [r"/?\.env[^/]*$"]})
    assert ev("wget -O /tmp/x https://example.com/.env", s).decision == "allow"


def test_io_path_sed_script_not_a_path(monkeypatch):
    # The sed script (`s/a/b/`) is not a file path: a Read deny on the project
    # dir must not resolve it to `<cwd>/s/a/b/` and deny the command.
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/work")
    s = src(allow={"Bash": ["^sed"]}, deny={"Read": ["^/work/"]})
    assert ev("sed 's/a/b/' /tmp/f", s).decision == "allow"


def test_io_path_sed_file_still_read_checked(monkeypatch):
    # Skipping the script must not skip the real file operand.
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/work")
    s = src(allow={"Bash": ["^sed"]}, deny={"Read": ["^/tmp/f$"]})
    assert ev("sed 's/a/b/' /tmp/f", s).decision == "deny"


def test_io_path_awk_program_not_a_path(monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/work")
    s = src(allow={"Bash": ["^awk"]}, deny={"Read": ["^/work/"]})
    assert ev("awk '{print $1}' /tmp/f", s).decision == "allow"


def test_io_path_stdin_dash_not_a_path(monkeypatch):
    # `-` is stdin, not a path.
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/work")
    s = src(allow={"Bash": ["^cat"]}, deny={"Read": ["^/work/"]})
    assert ev("cat -", s).decision == "allow"


def test_extract_path_args_skips_url(monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/work")
    assert main.extract_path_args(["https://example.com", "/abs", "rel"]) == [
        "/abs",
        "/work/rel",
    ]


def test_io_path_file_url_resolved_and_checked(monkeypatch):
    # `file://` is a local path, not a remote URL: it must be resolved and the
    # deny rules applied, not skipped like an http(s) URL.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    for cmd in ("curl file:///etc/shadow", "wget file:///etc/shadow", "yt-dlp file:///etc/shadow"):
        s = src(allow={"Bash": [f"^{cmd.split()[0]}"]}, deny={"Read": ["^/etc/shadow$"]})
        assert ev(cmd, s).decision == "deny", cmd


def test_io_path_file_url_forms_and_encoding(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    deny = {"Read": ["^/etc/shadow$"]}
    for url in (
        "file://localhost/etc/shadow",
        "file:/etc/shadow",
        "file:///etc/sha%64ow",
        "FILE:///etc/shadow",
    ):
        s = src(allow={"Bash": ["^curl"]}, deny=deny)
        assert ev(f"curl {url}", s).decision == "deny", url


def test_io_path_file_url_output_checked(monkeypatch):
    # A `file://` destination is a write to a local path: it must hit mutating
    # rules, not be skipped as a URL.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(allow={"Bash": ["^wget"]}, deny={"Edit": ["^/etc/shadow$"]})
    assert ev("wget -O file:///etc/shadow https://example.com", s).decision == "deny"


def test_io_path_remote_url_still_skipped(monkeypatch):
    # A remote scheme is still not a path: the `.env`-suffixed http URL is not
    # read-checked, while `file://` to the same path is.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    deny = {"Read": [r"/?\.env[^/]*$"]}
    remote = src(allow={"Bash": ["^curl"]}, deny=deny)
    assert ev("curl https://example.com/.env", remote).decision == "allow"
    local = src(allow={"Bash": ["^curl"]}, deny=deny)
    assert ev("curl file:///etc/.env", local).decision == "deny"


def test_io_path_double_slash_path_checked(monkeypatch):
    # `//etc/shadow` addresses the same file as `/etc/shadow` on POSIX; a
    # leading-slash run must not evade an anchored deny rule.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(allow={"Bash": ["^cat"]}, deny={"Read": ["^/etc/shadow$"]})
    assert ev("cat //etc/shadow", s).decision == "deny"


def test_project_file_op_relative(monkeypatch):
    # `.`/`..`/bare relative operands resolve against the project dir.
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: True)
    assert main.evaluate_project_file_op(["rm", "."], [src()], PROJ).decision == "deny"
    assert main.evaluate_project_file_op(["rm", ".."], [src()], PROJ) is None
    assert main.evaluate_project_file_op(["rm", "foo"], [src()], PROJ).decision == "allow"
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: False)
    assert main.evaluate_project_file_op(["rm", "foo"], [src()], PROJ) is None


def test_file_tool_relative_path_resolved(monkeypatch):
    # File-tool paths (`file_path`/`notebook_path`) are resolved before matching,
    # so a relative path hits the same absolute-path rules as an absolute one.
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", HOME)
    read = src(deny={"Read": [f"^{HOME_RE}/\\.ssh/"]})
    assert main._eval_non_bash([read], "Read", ".ssh/id_rsa").decision == "deny"
    edit = src(deny={"Edit": [f"^{HOME_RE}/\\.ssh/"]})
    assert main._eval_non_bash([edit], "Edit", ".ssh/new").decision == "deny"


def test_git_paths_tracked(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / "tracked.txt").write_text("x")
    (repo / "café.txt").write_text("x")
    (repo / ".gitignore").write_text("ignored.txt\n")
    (repo / "ignored.txt").write_text("x")
    (repo / "sub").mkdir()
    (repo / "sub" / "inner.txt").write_text("x")
    subprocess.run(
        ["git", "add", "tracked.txt", "café.txt", ".gitignore", "sub"], cwd=repo, check=True
    )
    subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "init"],
        cwd=repo,
        check=True,
    )
    (repo / "untracked.txt").write_text("x")
    empty = repo / "empty"
    empty.mkdir()

    assert main._git_paths_tracked(str(repo), [str(repo / "tracked.txt")]) is True
    assert main._git_paths_tracked(str(repo), [str(repo / "café.txt")]) is True
    assert main._git_paths_tracked(str(repo), [str(repo)]) is True  # root holds tracked files
    assert main._git_paths_tracked(str(repo), [str(repo / "untracked.txt")]) is False
    assert main._git_paths_tracked(str(repo), [str(repo / "ignored.txt")]) is False
    assert main._git_paths_tracked(str(repo), [str(repo / "sub")]) is True
    assert main._git_paths_tracked(str(repo), [str(empty)]) is False
    assert main._git_paths_tracked(str(tmp_path), [str(tmp_path / "x")]) is False


# ---------------------------------------------------------------------------
# 15. Self-protection guard
# ---------------------------------------------------------------------------


PROTECTED = [
    f"{HOME}/.claude/permissions.json",
    f"{HOME}/.claude/permissions.local.json",
    f"{HOME}/.claude/settings.json",
    f"{HOME}/.claude/settings.local.json",
    f"{HOME}/.claude/hooks/tool-permissions/main.py",
    f"{HOME}/.claude/hooks/tool-permissions/pyproject.toml",
    f"{HOME}/.claude/hooks/tool-permissions/uv.lock",
    f"{HOME}/.claude/hooks/tool-permissions/permissions.schema.json",
    f"{HOME}/.claude/hooks/hooks.json",
    f"{HOME}/.claude/hooks/run-hook.sh",
    # plugin-installed copy under ~/.claude/plugins/cache/<marketplace>/<plugin>/<version>/
    f"{HOME}/.claude/plugins/cache/lena-miyamoto/tool-permissions/0.1.0/hooks/tool-permissions/main.py",
    f"{HOME}/.claude/plugins/cache/lena-miyamoto/tool-permissions/0.1.0/hooks/tool-permissions/pyproject.toml",
    f"{HOME}/.claude/plugins/cache/lena-miyamoto/tool-permissions/0.1.0/hooks/tool-permissions/uv.lock",
    f"{HOME}/.claude/plugins/cache/lena-miyamoto/tool-permissions/0.1.0/hooks/tool-permissions/permissions.schema.json",
    f"{HOME}/.claude/plugins/cache/lena-miyamoto/tool-permissions/0.11.7/hooks/hooks.json",
    f"{HOME}/.claude/plugins/cache/lena-miyamoto/tool-permissions/0.11.7/hooks/run-hook.sh",
]


def test_self_protection_matches():
    for p in PROTECTED:
        assert main.edits_protected_file("Edit", p) is True, p
    # Read is not a mutating tool; Bash is handled by bash_edits_protected_file.
    assert main.edits_protected_file("Read", PROTECTED[0]) is False
    assert main.edits_protected_file("Bash", PROTECTED[0]) is False


def test_self_protection_non_matches():
    assert main.edits_protected_file("Edit", f"{HOME}/.claude/settings.json.bak") is False
    assert (
        main.edits_protected_file("Edit", f"{HOME}/.claude/agent-templates/settings.json") is False
    )


def test_self_protection_allow_to_ask():
    s = [src(allow={"Edit": [f"{HOME_RE}/\\.claude/.*"]})]
    assert main._eval_non_bash(s, "Edit", PROTECTED[2]).decision == "ask"


def test_self_protection_deny_intact():
    s = [src(deny={"Edit": [f"{HOME_RE}/\\.claude/.*"]})]
    assert main._eval_non_bash(s, "Edit", PROTECTED[2]).decision == "deny"


def test_self_protection_bash_redirect_write():
    s = src(allow={"Bash": ["^echo"]})
    r = ev(f"echo hi > {HOME}/.claude/settings.json", s)
    assert r.decision == "ask"


def test_self_protection_bash_read_only_mention_allowed():
    # A read-only command that merely *mentions* a protected policy file is not
    # an edit. The Bash self-protection guard keys on write targets, so a
    # project-level `git diff`/`grep` of `.claude/permissions.json` /
    # `.claude/settings.local.json` stays allow-listed instead of flipping to
    # ask on the file name alone.
    s = src(allow={"Bash": ["^git diff", "^grep"]})
    assert ev("git diff -- .claude/permissions.json", s).decision == "allow"
    assert ev("git diff --cached -- .claude/permissions.json", s).decision == "allow"
    assert ev("grep -n x .claude/settings.local.json > /dev/null", s).decision == "allow"


def test_bash_edits_protected_file_outputs_only():
    # The Bash guard distinguishes writes from mere mentions: only output
    # operands and write-redirect targets trigger the self-protection ask.
    assert (
        main.bash_edits_protected_file("git", ["git", "diff", "--", ".claude/permissions.json"], [])
        is False
    )
    assert (
        main.bash_edits_protected_file(
            "echo", ["echo", "hi"], [(">", f"{HOME}/.claude/settings.json")]
        )
        is True
    )
    assert (
        main.bash_edits_protected_file(
            "sed", ["sed", "-i", "s/a/b/", ".claude/permissions.json"], []
        )
        is True
    )
    assert main.bash_edits_protected_file("cp", ["cp", "a", ".claude/permissions.json"], []) is True


def test_bash_edits_protected_file_reference_writers():
    # E5: writers whose target `_io_paths` cannot model are caught by scanning
    # the raw command, while read-only mentions of the same file stay allowed.
    assert (
        main.bash_edits_protected_file(
            "git", ["git", "checkout", "--", ".claude/permissions.json"], []
        )
        is True
    )
    assert (
        main.bash_edits_protected_file("git", ["git", "restore", ".claude/settings.local.json"], [])
        is True
    )
    assert (
        main.bash_edits_protected_file("touch", ["touch", ".claude/permissions.json"], []) is True
    )
    assert (
        main.bash_edits_protected_file("patch", ["patch", "-p1", ".claude/permissions.json"], [])
        is True
    )
    assert (
        main.bash_edits_protected_file(
            "perl", ["perl", "-pi", "-e", "s/a/b/", ".claude/permissions.json"], []
        )
        is True
    )
    # perl without -i is not an in-place writer.
    assert (
        main.bash_edits_protected_file(
            "perl", ["perl", "-e", "print 1", ".claude/permissions.json"], []
        )
        is False
    )
    assert (
        main.bash_edits_protected_file("git", ["git", "diff", "--", ".claude/permissions.json"], [])
        is False
    )


def test_bash_edits_protected_file_extended_writers():
    # F12: worktree-writing git subcommands and unmodeled reference writers are
    # caught by the raw-command scan, while a read-only `git diff` stays False.
    assert (
        main.bash_edits_protected_file(
            "git", ["git", "cherry-pick", "abc", ".claude/permissions.json"], []
        )
        is True
    )
    assert (
        main.bash_edits_protected_file("tar", ["tar", "-cf", ".claude/permissions.json", "in"], [])
        is True
    )
    assert (
        main.bash_edits_protected_file("git", ["git", "diff", "--", ".claude/permissions.json"], [])
        is False
    )


def test_bash_protected_reference_writer_asks(monkeypatch):
    # E5 end-to-end: broad Bash allows must not let these writers edit the hook's
    # own policy/config files.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(allow={"Bash": ["^git checkout", "^touch", "^perl -pi"]})
    assert ev("git checkout -- .claude/permissions.json", s).decision == "ask"
    assert ev("touch .claude/settings.json", s).decision == "ask"
    assert ev("perl -pi -e 's/a/b/' .claude/permissions.json", s).decision == "ask"
    # A read-only mention remains allowed.
    s = src(allow={"Bash": ["^git diff"]})
    assert ev("git diff -- .claude/permissions.json", s).decision == "allow"


def test_read_only_command_implicit_allow(monkeypatch):
    # Read-only text/file accessors are implicitly allowed to read, mirroring the
    # Read file tool, without an explicit Bash allow-list entry.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    for cmd in (
        "cat foo.txt",
        "bat foo.txt",
        "head -5 foo.txt",
        "tail -5 foo.txt",
        "less foo.txt",
        "grep -n x foo.txt",
        "egrep x foo.txt",
        "rg x foo.txt",
        "ag x foo.txt",
        "cut -d, -f1 foo.csv",
        "sort foo.txt",
        "uniq foo.txt",
        "wc -l foo.txt",
        "diff a b",
        "cmp a b",
        "jq '.' foo.json",
        "xq '.' foo.xml",
        "file foo.txt",
        "stat foo.txt",
        "xxd foo.txt",
        "od foo.txt",
        "strings foo.txt",
        "sha256sum foo.txt",
    ):
        assert ev(cmd).decision == "allow", cmd


def test_read_only_command_unsafe_flag_not_implicitly_allowed(monkeypatch):
    # A flag that turns a read-only command into a writer or executor must fall
    # through to the default ask, never the implicit allow.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    assert ev("sort -o /tmp/out foo.txt").decision == "ask"
    assert ev("sort --output=/tmp/out foo.txt").decision == "ask"
    assert ev("sort --compress-program=gzip foo.txt").decision == "ask"
    assert ev("sort --files0-from=list.txt").decision == "ask"
    assert ev("yq -i '.a=1' file.yaml").decision == "ask"
    assert ev("yq --inplace '.a=1' file.yaml").decision == "ask"
    assert ev("xq -i '.a=1' file.xml").decision == "ask"
    assert ev("rg --pre 'echo hi' x foo.txt").decision == "ask"
    assert ev("rg --pre-glob '*.c' x foo.txt").decision == "ask"
    # Bundled / abbreviated / post-value `--` forms must not slip through.
    assert ev("sort -no /tmp/out foo.txt").decision == "ask"
    assert ev("sort --out=/tmp/out foo.txt").decision == "ask"
    assert ev("rg -e -- --pre 'echo hi' x foo.txt").decision == "ask"
    assert ev("less -o /tmp/log foo.txt").decision == "ask"
    assert ev("less -O /tmp/log foo.txt").decision == "ask"
    assert ev("less --log-file /tmp/log foo.txt").decision == "ask"


def test_read_only_pager_env_and_flag_not_implicitly_allowed(monkeypatch):
    # F5: a viewer that runs a pager/input-preprocessor named by an environment
    # variable or --pager/--paging executes arbitrary commands, so it must fall
    # through to the default ask.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    assert ev("LESSOPEN='|sh -c \"id\"' less f").decision == "ask"
    assert ev("bat --pager='sh -c \"id\"' file").decision == "ask"
    # Plain invocations keep the implicit allow.
    assert ev("less -N f").decision == "allow"
    assert ev("bat f").decision == "allow"


def test_read_only_command_read_deny_still_guarded(monkeypatch):
    # The implicit allow is a seed, not a bypass: an explicit Read deny on the
    # operand still blocks the read.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    s = src(deny={"Read": [f"^{HOME_RE}/\\.ssh/.*$"]})
    assert ev(f"cat {HOME}/.ssh/id_rsa", s).decision == "deny"
    assert ev(f"grep -n x {HOME}/.ssh/id_rsa", s).decision == "deny"


def test_read_only_command_ambiguous_read_operand_asks(monkeypatch):
    # E4: `.`/`..`, glob, and `$VAR` operands (and a pathless rg/ag cwd scan)
    # resolve to no single concrete path, so a Read deny/ask must not be bypassed
    # by the implicit allow.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    deny = src(deny={"Read": [f"^{HOME_RE}/\\.ssh/.*$"]})
    assert ev("cat .", deny).decision == "ask"
    assert ev("cat *.txt", deny).decision == "ask"
    assert ev("cat {a,b}.txt", deny).decision == "ask"
    assert ev("cat file{1,2}.log", deny).decision == "ask"
    assert ev("cat $SECRET", deny).decision == "ask"
    assert ev("cat < .", deny).decision == "ask"
    assert ev("rg pattern", deny).decision == "ask"
    assert ev("ag pattern", deny).decision == "ask"
    # A concrete operand is still rule-checked and the implicit allow stands.
    assert ev("cat foo.txt", deny).decision == "allow"
    # Read ask rules downgrade the same way; a Read *allow* does not.
    assert ev("cat .", src(ask={"Read": [".*"]})).decision == "ask"
    assert ev("cat .", src(allow={"Read": [".*"]})).decision == "allow"


def test_read_only_recursive_grep_asks(monkeypatch):
    # F13: grep recurses only with -r/-R (or the long forms); a pathless
    # recursive scan can reach a Read-protected file, so it asks. A plain
    # `grep pattern` reads stdin and keeps the implicit allow.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    deny = src(deny={"Read": [f"^{HOME_RE}/\\.ssh/.*$"]})
    assert ev("grep -r pattern", deny).decision == "ask"
    assert ev("grep -R pattern", deny).decision == "ask"
    assert ev("grep -rn pattern", deny).decision == "ask"
    assert ev("grep --recursive pattern", deny).decision == "ask"
    assert ev("grep --dereference-recursive pattern", deny).decision == "ask"
    assert ev("grep pattern", deny).decision == "allow"


def test_has_unsafe_read_flag():
    assert main._has_unsafe_read_flag("sort", ["sort", "-o", "out"]) is True
    assert main._has_unsafe_read_flag("sort", ["sort", "--output=out", "in"]) is True
    assert main._has_unsafe_read_flag("sort", ["sort", "-n", "in"]) is False
    assert main._has_unsafe_read_flag("sort", ["sort", "--", "-o"]) is False
    # Bundled short cluster: `-no` still carries the writer flag `-o`.
    assert main._has_unsafe_read_flag("sort", ["sort", "-no", "out", "in"]) is True
    # GNU long-option abbreviation: `--out` is an unambiguous prefix of `--output`.
    assert main._has_unsafe_read_flag("sort", ["sort", "--out=out", "in"]) is True
    # `--` consumed as `-e`'s value is not the end-of-options marker; `--pre` after
    # it is still an option.
    assert main._has_unsafe_read_flag("rg", ["rg", "-e", "--", "--pre", "CMD", "x", "f"]) is True
    assert main._has_unsafe_read_flag("less", ["less", "-o", "log", "f"]) is True
    assert main._has_unsafe_read_flag("less", ["less", "-O", "log", "f"]) is True
    assert main._has_unsafe_read_flag("less", ["less", "--log-file", "log", "f"]) is True
    assert main._has_unsafe_read_flag("less", ["less", "-N", "f"]) is False
    assert main._has_unsafe_read_flag("yq", ["yq", "-i", ".a=1", "f.yaml"]) is True
    assert main._has_unsafe_read_flag("yq", ["yq", ".a=1", "f.yaml"]) is False
    assert main._has_unsafe_read_flag("xq", ["xq", "--in-place", ".", "f"]) is True
    assert main._has_unsafe_read_flag("rg", ["rg", "--pre", "x", "f"]) is True
    assert main._has_unsafe_read_flag("rg", ["rg", "-n", "x", "f"]) is False
    assert main._has_unsafe_read_flag("cat", ["cat", "f"]) is False


# ---------------------------------------------------------------------------
# 16. Source precedence + expansion
# ---------------------------------------------------------------------------


def test_source_allow_over_deny():
    s = src(allow={"Bash": ["^git"]}, deny={"Bash": ["^git push"]})
    assert ev("git push", s).decision == "allow"


def test_source_higher_wins():
    higher = src(allow={"Bash": ["^git push"]})
    lower = src(deny={"Bash": ["^git push"]})
    assert ev("git push", higher, lower).decision == "allow"
    assert ev("git push", lower, higher).decision == "deny"


def test_expand_grouped_keys():
    # Deprecated mutating aliases collapse into `Edit`.
    assert main.expand_grouped_keys({"Read|Write": ["p"]}) == {
        "Read": ["p"],
        "Edit": ["p"],
    }
    assert main.expand_grouped_keys({"MultiEdit": ["p"]}) == {"Edit": ["p"]}
    assert main.expand_grouped_keys({"NotebookEdit": ["p"]}) == {"Edit": ["p"]}


def test_expand_tilde_bucket():
    home = os.path.expanduser("~")
    assert main.expand_tilde_bucket({"Read": ["^~/\\.ssh/"]}) == {
        "Read": ["^" + home + "/\\.ssh/"],
    }


def test_expand_placeholders():
    # `{project-dir}` and `{global-conf-dir}` anchor rules to escaped absolute
    # paths, so regex metacharacters in the path stay literal.
    assert main.expand_placeholders(
        {"Read": ["^{project-dir}/.*\\.csv$", "^{global-conf-dir}/x$"]},
        "/home/user/a.b/proj",
        "/home/user/.claude",
    ) == {
        "Read": [
            "^/home/user/a\\.b/proj/.*\\.csv$",
            "^/home/user/\\.claude/x$",
        ]
    }


def test_global_permissions_project_anchor(monkeypatch, tmp_path):
    # A `{project-dir}` rule in the global file resolves to the current project,
    # so one global rule applies to every checkout (each anchored to that
    # checkout).
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "permissions.json").write_text(
        json.dumps({"deny": {"Read": ["^{project-dir}/secret\\.txt$"]}})
    )
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/work/proj")
    sources = main.load_permissions()
    # Project-scoped files don't exist under /work/proj, so global is the only
    # source, and its `{project-dir}` is anchored to the current project.
    assert sources[0]["deny"]["Read"] == ["^/work/proj/secret\\.txt$"]


def test_global_conf_dir_anchor(monkeypatch, tmp_path):
    # `{global-conf-dir}` in any file resolves to the config dir, anchoring a
    # rule to config-dir paths portably.
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "permissions.json").write_text(
        json.dumps({"allow": {"Read": ["^{global-conf-dir}/plans/.*\\.md$"]}})
    )
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    sources = main.load_permissions()
    assert sources[0]["allow"]["Read"] == ["^" + re.escape(str(cfg)) + "/plans/.*\\.md$"]


def test_prioritized_opinion_bucket_order():
    s = src(ask={"Bash": ["^git"]}, deny={"Bash": ["^git push"]})
    # ask > deny within a source, so `git push` matches the broader ask.
    assert main.prioritized_opinion([s], "Bash", "git push").decision == "ask"


def test_read_rule_opinion_two_pass():
    s = src(deny={"Read": [f"^{HOME_RE}/\\.ssh/.*$"]}, ask={"Read": [f"^{HOME_RE}/ok$"]})
    assert main.read_rule_opinion_for_paths([s], [f"{HOME}/.ssh/x"]).decision == "deny"
    assert main.read_rule_opinion_for_paths([s], [f"{HOME}/ok"]).decision == "ask"


# ---------------------------------------------------------------------------
# 17. WebFetch URL delegation for wget/curl
# ---------------------------------------------------------------------------


ANTHROPIC = "^https://([a-zA-Z0-9-]+\\.)*anthropic\\.com(:\\d+)?(/|$)"
MARXISTS = "^https://www\\.marxists\\.org(/|$)"


def test_web_fetch_wget_stdout_allow():
    s = src(allow={"WebFetch": [MARXISTS]})
    cmd = 'wget -qO- --timeout=60 --user-agent="Mozilla/5.0" "https://www.marxists.org/subject/africa/fanon/index.htm"'
    assert ev(cmd, s).decision == "allow"


def test_web_fetch_curl_allow():
    assert (
        ev("curl https://anthropic.com/docs", src(allow={"WebFetch": [ANTHROPIC]})).decision
        == "allow"
    )


def test_web_fetch_no_url_ask():
    # no URL -> falls through to the blanket curl/wget ask.
    assert ev("curl x").decision == "ask"


def test_web_fetch_off_list_ask():
    s = src(allow={"WebFetch": [MARXISTS]})
    assert ev("wget https://example.com/", s).decision == "ask"


def test_web_fetch_body_ask():
    s = src(allow={"WebFetch": [ANTHROPIC]})
    assert ev("curl -d 'x' https://anthropic.com", s).decision == "ask"


def test_web_fetch_method_override():
    s = src(allow={"WebFetch": [ANTHROPIC]})
    assert ev("curl -X POST https://anthropic.com", s).decision == "ask"
    assert ev("curl -X GET https://anthropic.com", s).decision == "allow"


def test_web_fetch_output_allowed_path():
    s = src(allow={"WebFetch": [ANTHROPIC]})
    assert ev("wget -O /tmp/x https://anthropic.com", s).decision == "allow"


def test_web_fetch_output_read_deny_noop():
    # Writing the output is not reading it: a Read deny on the output path does
    # not block the fetch (mutating rules govern `-O`/`-o`).
    s = src(allow={"WebFetch": [ANTHROPIC]}, deny={"Read": [f"^{HOME_RE}/\\.ssh/.*$"]})
    assert ev("wget -O ~/.ssh/id_rsa https://anthropic.com", s).decision == "allow"
    assert ev("curl -o ~/.ssh/id_rsa https://anthropic.com", s).decision == "allow"


def test_web_fetch_output_mutating_deny():
    # wget/curl output paths are governed by mutating (Edit) rules.
    s = src(allow={"WebFetch": [ANTHROPIC]}, deny={"Edit": [f"^{HOME_RE}/\\.ssh/.*$"]})
    assert ev("wget -O ~/.ssh/id_rsa https://anthropic.com", s).decision == "deny"
    assert ev("curl -o ~/.ssh/id_rsa https://anthropic.com", s).decision == "deny"


def test_web_fetch_curl_remote_name_ask():
    # implicit output path (-O/--remote-name) can't be protected -> ask.
    s = src(allow={"WebFetch": [ANTHROPIC]})
    assert ev("curl -O https://anthropic.com", s).decision == "ask"


def test_web_fetch_webfetch_deny_crosses_over():
    s = src(deny={"WebFetch": ["^https://evil\\.com(/|$)"]})
    assert ev("wget https://evil.com/x", s).decision == "deny"


def test_web_fetch_bash_deny_wins():
    s = src(allow={"WebFetch": [ANTHROPIC]}, deny={"Bash": ["^curl"]})
    assert ev("curl https://anthropic.com", s).decision == "deny"


# ---------------------------------------------------------------------------
# 18. Defaults, WebFetch anchoring, Fetch alias, invalid regex
# ---------------------------------------------------------------------------


def test_defaults_non_bash():
    # File tools default to ask outside the project and config dir; non-file
    # tools keep their old defaults.
    assert main._eval_non_bash([], "Read", "/x").decision == "ask"
    assert main._eval_non_bash([], "WebSearch", "q").decision == "allow"
    assert main._eval_non_bash([], "WebFetch", "u").decision == "allow"
    # tool with a non-empty allow-list that doesn't match -> ask
    assert main._eval_non_bash([src(allow={"Skill": ["x"]})], "Skill", "y").decision == "ask"


def test_default_file_allow_config_dir_read(monkeypatch):
    # Read is allowed for everything under the config dir (default ~/.claude),
    # not just .md files.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    for p in (
        HOME + "/.claude/notes.md",
        HOME + "/.claude/settings.json",
        HOME + "/.claude/plans/plan.md",
    ):
        assert main._eval_non_bash([], "Read", p).decision == "allow", p


def test_default_file_allow_config_dir_plans_write(monkeypatch):
    # Mutating tools may write `*.md` files under {config}/plans/.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    for tool in ("Write", "Edit", "NotebookEdit"):
        assert main._eval_non_bash([], tool, HOME + "/.claude/plans/plan.md").decision == "allow", (
            tool
        )
        assert (
            main._eval_non_bash([], tool, HOME + "/.claude/plans/sub/foo.md").decision == "allow"
        ), tool


def test_default_file_allow_config_dir_write_asks(monkeypatch):
    # Mutating tools elsewhere in the config dir (and non-.md under plans/)
    # still fall through to ask.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    for tool in ("Write", "Edit", "NotebookEdit"):
        assert main._eval_non_bash([], tool, HOME + "/.claude/settings.json").decision == "ask", (
            tool
        )
        assert main._eval_non_bash([], tool, HOME + "/.claude/notes.md").decision == "ask", tool
        assert main._eval_non_bash([], tool, HOME + "/.claude/plans/plan.txt").decision == "ask", (
            tool
        )


def test_default_file_allow_config_dir_override(monkeypatch):
    # The config dir is resolved dynamically from CLAUDE_CONFIG_DIR.
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/custom/cfg")
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    assert main._eval_non_bash([], "Read", "/custom/cfg/foo.md").decision == "allow"
    assert main._eval_non_bash([], "Edit", "/custom/cfg/plans/plan.md").decision == "allow"
    # the default ~/.claude is no longer treated as the config dir.
    assert main._eval_non_bash([], "Read", HOME + "/.claude/foo.md").decision == "ask"


def test_default_file_allow_project_tracked(monkeypatch):
    # Any git-tracked file inside the project allows read + write, regardless
    # of extension.
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/work/proj")
    monkeypatch.setattr(os.path, "exists", lambda p: True)
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: True)
    for tool in ("Read", "Edit", "Write", "NotebookEdit"):
        assert main._eval_non_bash([], tool, "/work/proj/src/app.ts").decision == "allow", tool
        assert main._eval_non_bash([], tool, "/work/proj/README.md").decision == "allow", tool
        assert main._eval_non_bash([], tool, "/work/proj/.claude/CLAUDE.md").decision == "allow", (
            tool
        )


def test_default_file_allow_project_untracked_existing(monkeypatch):
    # An existing untracked file inside the project: Read is allowed, mutating
    # tools fall through to ask (no version-control safety net).
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/work/proj")
    monkeypatch.setattr(os.path, "exists", lambda p: True)
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: False)
    assert main._eval_non_bash([], "Read", "/work/proj/src/new.ts").decision == "allow"
    for tool in ("Edit", "Write", "NotebookEdit"):
        assert main._eval_non_bash([], tool, "/work/proj/src/new.ts").decision == "ask", tool


def test_default_file_allow_project_new_file(monkeypatch):
    # A non-existent file inside the project is a pure create: `Edit` (and
    # Write/NotebookEdit, which match as Edit) auto-allows without a
    # version-control gate.
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/work/proj")
    monkeypatch.setattr(os.path, "exists", lambda p: False)
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: False)
    for tool in ("Edit", "Write", "NotebookEdit"):
        assert main._eval_non_bash([], tool, "/work/proj/src/fresh.ts").decision == "allow", tool


def test_default_file_allow_backup_files(monkeypatch):
    # `~`-prefixed `*.md`/`*.txt` are auto-allowed (read + write) inside the
    # project even when untracked. No version-control gate.
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/work/proj")
    monkeypatch.setattr(os.path, "exists", lambda p: True)
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: False)
    for tool in ("Read", "Edit", "Write", "NotebookEdit"):
        assert main._eval_non_bash([], tool, "/work/proj/~notes.md").decision == "allow", tool
        assert main._eval_non_bash([], tool, "/work/proj/sub/~my-file.txt").decision == "allow", (
            tool
        )
    # other `~`-prefixed extensions fall through to the git-tracked gate.
    assert main._eval_non_bash([], "Edit", "/work/proj/~backup.bak").decision == "ask"
    assert main._eval_non_bash([], "Edit", "/work/proj/~script.py").decision == "ask"


def test_default_file_allow_backup_outside_project(monkeypatch):
    # `~`-prefixed backups outside the current project are not auto-allowed.
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/work/proj")
    assert main._eval_non_bash([], "Edit", "/other/~notes.md").decision == "ask"
    assert main._eval_non_bash([], "Edit", HOME + "/~notes.txt").decision == "ask"


def test_default_file_allow_backup_no_project(monkeypatch):
    # No project -> no directory to scope the `~` rule to -> ask.
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    assert main._eval_non_bash([], "Edit", "/work/proj/~notes.md").decision == "ask"


def test_default_file_allow_outside_project_and_config(monkeypatch):
    # Anything outside both the project and config dir asks, read and write.
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/work/proj")
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: True)
    for tool in ("Read", "Edit", "Write"):
        assert main._eval_non_bash([], tool, "/etc/passwd").decision == "ask", tool
        assert main._eval_non_bash([], tool, "/other/file.md").decision == "ask", tool


def test_default_file_allow_protected_file_still_asks(monkeypatch):
    # The self-protection guard still bumps a git-tracked protected file to ask.
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/work/proj")
    monkeypatch.setattr(os.path, "exists", lambda p: True)
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: True)
    assert main._eval_non_bash([], "Edit", "/work/proj/.claude/permissions.json").decision == "ask"


def test_default_file_allow_explicit_rule_wins(monkeypatch):
    # An explicit deny in permissions still beats the implicit default allow.
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/work/proj")
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: True)
    s = [src(deny={"Edit": ["^/work/proj/.*"]})]
    assert main._eval_non_bash(s, "Edit", "/work/proj/src/app.ts").decision == "deny"


def test_webfetch_anchoring():
    wf = [src(allow={"WebFetch": ["^https://([a-zA-Z0-9-]+\\.)*anthropic\\.com(:\\d+)?(/|$)"]})]
    assert main._eval_non_bash(wf, "WebFetch", "https://anthropic.com/docs").decision == "allow"
    # spoofed suffix / userinfo are rejected -> restricted default ask
    assert main._eval_non_bash(wf, "WebFetch", "https://anthropic.com.evil.com").decision == "ask"
    assert main._eval_non_bash(wf, "WebFetch", "https://anthropic.com@evil.com").decision == "ask"


def test_fetch_alias(capsys):
    wf = [src(allow={"WebFetch": ["^https://([a-zA-Z0-9-]+\\.)*anthropic\\.com(:\\d+)?(/|$)"]})]
    assert decide_decision(capsys, wf, "Fetch", {"url": "https://anthropic.com/docs"}) == "allow"
    assert decide_decision(capsys, wf, "Fetch", {"url": "https://anthropic.com.evil.com"}) == "ask"


def test_invalid_regex_warns(capsys):
    assert main.test_pattern("(", "anything") is False
    assert "invalid regex" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# 19. End-to-end decide() against the real global policy
# ---------------------------------------------------------------------------


@pytest.fixture
def global_sources(monkeypatch, tmp_path):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    if not TEMPLATE.is_file():
        pytest.skip(f"repo template not checked out: {TEMPLATE}")
    cfg = tmp_path / "claude"
    cfg.mkdir()
    (cfg / "permissions.json").write_text(TEMPLATE.read_text(encoding="utf-8"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    return main.load_permissions()


def test_e2e_git_status_allow(capsys, global_sources):
    assert decide_decision(capsys, global_sources, "Bash", {"command": "git status"}) == "allow"


def test_e2e_git_push_ask(capsys, global_sources):
    assert decide_decision(capsys, global_sources, "Bash", {"command": "git push"}) == "ask"


def test_e2e_rm_rf_ask(capsys, global_sources):
    # no `rm` deny rule -> default Bash ask (plan's "deny" note is stale).
    assert decide_decision(capsys, global_sources, "Bash", {"command": "rm -rf ~"}) == "ask"


def test_e2e_npm_install_deny(capsys, global_sources):
    assert decide_decision(capsys, global_sources, "Bash", {"command": "npm install"}) == "deny"


def test_e2e_sed_allow(capsys, global_sources):
    assert decide_decision(capsys, global_sources, "Bash", {"command": "sed 's/a/b/' f"}) == "allow"


def test_e2e_awk_allow(capsys, global_sources):
    assert (
        decide_decision(capsys, global_sources, "Bash", {"command": "awk '{print $1}' f"})
        == "allow"
    )


def test_e2e_awk_system_ask(capsys, global_sources):
    assert (
        decide_decision(capsys, global_sources, "Bash", {"command": "awk 'BEGIN{system(\"id\")}'"})
        == "ask"
    )


def test_e2e_awk_redirect_ask(capsys, global_sources):
    assert (
        decide_decision(capsys, global_sources, "Bash", {"command": "awk '{print $1 > \"out\"}'"})
        == "ask"
    )


def test_e2e_gawk_inplace_ask(capsys, global_sources):
    assert (
        decide_decision(capsys, global_sources, "Bash", {"command": "gawk -i inplace '{print}' f"})
        == "ask"
    )


def test_e2e_gawk_print_allow(capsys, global_sources):
    assert decide_decision(capsys, global_sources, "Bash", {"command": "gawk '{print}'"}) == "allow"


def test_e2e_curl_ask(capsys, global_sources):
    assert decide_decision(capsys, global_sources, "Bash", {"command": "curl x"}) == "ask"


def test_e2e_curl_webfetch_allowed(capsys, global_sources):
    # anthropic.com is WebFetch-allowed in the global policy, so a plain curl
    # fetch of it is auto-allowed despite the blanket curl ask rule.
    assert (
        decide_decision(
            capsys, global_sources, "Bash", {"command": "curl https://anthropic.com/docs"}
        )
        == "allow"
    )


def test_e2e_uv_run_sync_ask(capsys, global_sources):
    # `uv run`/`uv sync` moved to the ask bucket (can exec arbitrary code), so they prompt.
    assert decide_decision(capsys, global_sources, "Bash", {"command": "uv run pytest"}) == "ask"
    assert decide_decision(capsys, global_sources, "Bash", {"command": "uv sync"}) == "ask"


def test_e2e_uv_install_deny(capsys, global_sources):
    # the remaining `uv` subcommands stay deny-listed.
    assert decide_decision(capsys, global_sources, "Bash", {"command": "uv add requests"}) == "deny"
    assert (
        decide_decision(capsys, global_sources, "Bash", {"command": "uv pip install requests"})
        == "deny"
    )


def test_e2e_for_ssh_glob_deny(capsys, global_sources):
    assert (
        decide_decision(
            capsys, global_sources, "Bash", {"command": "for f in ~/.ssh/*; do cat $f; done"}
        )
        == "deny"
    )


def test_e2e_diff_procsub_allow(capsys, global_sources):
    # `<(...)` bodies are recursed into: `tr` + `/tmp/` reads are safe, so the
    # whole `diff` is auto-allowed (was ask before process-substitution recursion).
    assert (
        decide_decision(
            capsys,
            global_sources,
            "Bash",
            {
                "command": "diff <(tr -s '[:space:]' ' ' < /tmp/md_body.txt) "
                "<(tr -s '[:space:]' ' ' < /tmp/ch001.txt)"
            },
        )
        == "allow"
    )


def test_e2e_diff_procsub_deny(capsys, global_sources):
    # a protected read inside a `<(...)` body still denies the whole command.
    assert (
        decide_decision(capsys, global_sources, "Bash", {"command": "diff <(cat ~/.ssh/id_rsa)"})
        == "deny"
    )


# ---------------------------------------------------------------------------
# 20. Shipped global template (agent-templates/, installed by ubuntu-setup.sh)
# ---------------------------------------------------------------------------

TEMPLATE = (
    Path(__file__).resolve().parents[5] / "agent-templates" / "claude-global" / "permissions.json"
)


@pytest.fixture
def template_sources():
    """The repo's policy example as the global source the setup script installs."""
    if not TEMPLATE.is_file():
        pytest.skip(f"repo template not checked out: {TEMPLATE}")
    policy = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    return [main._opinion_to_buckets(policy, PROJ, f"{HOME}/.claude")]


@pytest.fixture
def in_project(monkeypatch):
    """Anchor the template's relative rules; stub the filesystem and git check."""
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", PROJ)
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: False)
    # Nothing under PROJ exists, so "create" vs "exists" stays deterministic
    # regardless of what is on the developer's disk — same stub the
    # default-file-allow tests use.
    monkeypatch.setattr(os.path, "exists", lambda p: False)
    return PROJ


def test_template_project_claude_read_allow(capsys, template_sources, in_project):
    for path in (
        ".claude/agents/historian.md",
        ".claude/scripts/utils.py",
        ".claude/references/frontmatter-fields.md",
    ):
        assert (
            decide_decision(capsys, template_sources, "Read", {"file_path": f"{PROJ}/{path}"})
            == "allow"
        ), path


def test_template_project_claude_mutation_allow(capsys, template_sources, in_project):
    # The template's mutation allow is `{project-dir}/.+\.md$` — `.md` only.
    for tool in ("Write", "Edit"):
        for path in (
            ".claude/agents/historian.md",
            ".claude/references/frontmatter-fields.md",
        ):
            assert (
                decide_decision(capsys, template_sources, tool, {"file_path": f"{PROJ}/{path}"})
                == "allow"
            ), (tool, path)


def test_template_project_non_md_uses_default(capsys, template_sources, in_project, monkeypatch):
    # Non-`.md` under the project has no allow rule, so it lands on the hook
    # default (`_default_file_allow`): an existing untracked file asks — the
    # fixture stubs the git-tracked check to False — while `Edit` of a path
    # that doesn't exist yet is a pure create and is allowed.
    monkeypatch.setattr(os.path, "exists", lambda p: True)
    for path in (".claude/scripts/utils.py", ".claude/references/x.yaml"):
        assert (
            decide_decision(capsys, template_sources, "Edit", {"file_path": f"{PROJ}/{path}"})
            == "ask"
        ), path
    monkeypatch.setattr(os.path, "exists", lambda p: False)
    assert (
        decide_decision(
            capsys,
            template_sources,
            "Edit",
            {"file_path": f"{PROJ}/.claude/scripts/new-script.py"},
        )
        == "allow"
    )


def test_template_project_claude_bash_read_allow(capsys, template_sources, in_project):
    # The reported case: reading a subagent spec with `sed`, stderr dropped.
    assert (
        decide_decision(
            capsys,
            template_sources,
            "Bash",
            {
                "command": "sed -n '/Mandatory File Loads/,/^## /p' .claude/agents/historian.md 2>/dev/null"
            },
        )
        == "allow"
    )


def test_template_project_claude_self_protection_asks(
    capsys, template_sources, in_project, monkeypatch
):
    # The hook's own policy/registration files stay _ask_ however broad the
    # allow is (hard-coded guard, see Self-protection guard). Tracked here so
    # the default file allow would fire on its own — the guard, not the
    # git-tracked gate, has to be what forces the ask.
    monkeypatch.setattr(main, "_git_paths_tracked", lambda project_dir, paths: True)
    for name in (
        "settings.json",
        "settings.local.json",
        "permissions.json",
        "permissions.local.json",
    ):
        assert (
            decide_decision(
                capsys, template_sources, "Edit", {"file_path": f"{PROJ}/.claude/{name}"}
            )
            == "ask"
        ), name


def test_template_project_claude_env_denied(capsys, template_sources, in_project):
    # `allow` carries a `.env` lookahead, so a `.env` mutation never matches it;
    # the `ask` bucket has no mutating entries and its `.env` rules are
    # `Read`-only — so these land on the deny rule (`/?\.env[^/]*$`).
    for path in (".claude/.env", ".claude/nested/.env.local"):
        assert (
            decide_decision(capsys, template_sources, "Edit", {"file_path": f"{PROJ}/{path}"})
            == "deny"
        ), path


def test_template_global_conf_dir_mutation(capsys, template_sources, in_project):
    # `{global-conf-dir}/.+\.md$` allow-lists `.md` edits in the global config
    # dir — wider than the hook default, which allows only `plans/*.md` there.
    assert (
        decide_decision(capsys, template_sources, "Edit", {"file_path": f"{HOME}/.claude/notes.md"})
        == "allow"
    )
    # Non-`.md` in the config dir still asks (default; the settings files also
    # hit the self-protection guard).
    for name in ("settings.json", "notes.txt", "todos.yaml"):
        assert (
            decide_decision(
                capsys, template_sources, "Edit", {"file_path": f"{HOME}/.claude/{name}"}
            )
            == "ask"
        ), name


def test_template_global_settings_read_asks(capsys, template_sources, in_project):
    # The token lives in `env.ANTHROPIC_AUTH_TOKEN` of the global settings file.
    # `allow.Read` excludes `settings*.json` and `.env` with a negative
    # lookahead, so these reach the `ask` bucket — `prioritized_opinion` walks
    # `allow` first, and without that carve-out the broad `^{global-conf-dir}/`
    # allow would swallow the ask.
    for name in ("settings.json", "settings.local.json", "settings.json.bak"):
        assert (
            decide_decision(
                capsys, template_sources, "Read", {"file_path": f"{HOME}/.claude/{name}"}
            )
            == "ask"
        ), name
    # `.env` reads prompt too, wherever they sit under either dir; writing one
    # stays denied (test above).
    for path in (f"{HOME}/.claude/.env", f"{PROJ}/.claude/.env", f"{PROJ}/.env"):
        assert decide_decision(capsys, template_sources, "Read", {"file_path": path}) == "ask", path
    # Reads elsewhere under the config dir stay allowed, and only the config dir
    # is guarded — a project's own settings file is not.
    assert (
        decide_decision(capsys, template_sources, "Read", {"file_path": f"{HOME}/.claude/notes.md"})
        == "allow"
    )
    assert (
        decide_decision(
            capsys, template_sources, "Read", {"file_path": f"{PROJ}/.claude/settings.json"}
        )
        == "allow"
    )


def test_template_global_settings_bash_read_asks(capsys, template_sources, in_project):
    # The io-path check applies the Read rule to the operand via
    # `_rule_opinion_for_paths` (deny > ask > None — `allow` is not consulted),
    # so the `cat`/`jq` that leaked the token prompts instead of printing it:
    # the one route where the guard does fire.
    for cmd in (
        f"cat {HOME}/.claude/settings.json",
        f"jq -r '.enabledPlugins | keys' {HOME}/.claude/settings.json",
    ):
        assert decide_decision(capsys, template_sources, "Bash", {"command": cmd}) == "ask", cmd
