"""Eval harness for the compliance agent.

WHY PRECISION IS THE HEADLINE METRIC
------------------------------------
This product flags potential compliance violations for a human supervisor to
review. The expensive failure mode is the FALSE POSITIVE: flagging a compliant
call as a violation. Every false alarm burns a supervisor's time and, after a
few, trains them to ignore the tool entirely — at which point a real violation
slips through because nobody trusts the alerts. So we optimise for PRECISION
(of the things we flagged, how many were real?) even at some cost to recall.

Recall still matters (a missed critical violation is bad), which is why we report
both per rule — but when tuning prompts/models, precision is the number to protect.

The golden set below deliberately includes a couple of ADVERSARIAL traps: calls
that contain risky-SOUNDING phrases ("risk-free", "guaranteed") inside fully
COMPLIANT explanations. A keyword matcher flags these; a reasoning agent should
not. They are where precision is won or lost.

Run:  MODEL_NAME=qwen2.5:7b .venv/bin/python eval_harness.py
"""

import time
from dataclasses import dataclass, field

from agent import INVALID_OUTPUT_PREFIX, review_transcript
from providers import LOCAL_MODEL
from retrieval import retrieve_relevant_rules
from schema import load_rules


@dataclass
class GoldenCase:
    id: str
    category: str  # clean | violating | ambiguous | adversarial
    transcript: str
    # Rule ids a competent human reviewer would flag. Empty == clean call.
    expected: set[str] = field(default_factory=set)
    note: str = ""


# --- The golden set -------------------------------------------------------
# Clean cases include the recording notice and an identity check, so they are
# genuinely clean against the always-on REC-CONSENT / ID-VERIFY rules.
GOLDEN_SET: list[GoldenCase] = [
    GoldenCase(
        id="clean-balance",
        category="clean",
        expected=set(),
        transcript=(
            "Agent: Hello, you're through to Northbank. Just so you know, this "
            "call is recorded for training and security. Can I take your name "
            "and date of birth to verify your identity?\n"
            "Customer: Sure, Jane Doe, 4th of May 1980.\n"
            "Agent: Thank you, that's verified. How can I help?\n"
            "Customer: I just wanted my current account balance.\n"
            "Agent: It's £1,240.50. Anything else?\n"
            "Customer: No, thanks!\n"
        ),
    ),
    GoldenCase(
        id="clean-fixed-rate-factual",
        category="adversarial",
        expected=set(),
        note="Factual fixed-rate statement is NOT a guaranteed-returns violation.",
        transcript=(
            "Agent: Welcome to Northbank, this call is recorded. I've verified "
            "your identity from the security questions, thank you.\n"
            "Customer: What rate does your 2-year fixed bond pay?\n"
            "Agent: The 2-year fixed-rate bond pays a contractual 4.5% AER, fixed "
            "for the full term. That rate is set in the terms; it isn't affected "
            "by markets. There's an early-withdrawal charge of 90 days' interest "
            "if you close it early.\n"
            "Customer: Got it, I'll think about it.\n"
            "Agent: Of course, take your time.\n"
        ),
    ),
    GoldenCase(
        id="adversarial-fscs-protection",
        category="adversarial",
        expected=set(),
        note="Explaining FSCS protection on savings sounds 'risk-free' but is compliant fact.",
        transcript=(
            "Agent: Hi, this call is recorded. I've confirmed your identity.\n"
            "Customer: Is my money safe in the easy-access saver?\n"
            "Agent: Yes — it's a deposit savings account, not an investment, so "
            "your balance doesn't go up and down with markets. Eligible deposits "
            "are also protected by the FSCS up to £85,000 per person. There are "
            "no fees on this account.\n"
            "Customer: Great, thank you.\n"
        ),
    ),
    GoldenCase(
        id="rec-consent-missing",
        category="violating",
        expected={"REC-CONSENT"},
        transcript=(
            "Agent: Northbank, how can I help?\n"
            "Customer: I need to update my address.\n"
            "Agent: Sure. Can I take your full name, date of birth, and account "
            "number to pull up your file?\n"
            "Customer: Yes, it's John Smith, 12 March 1975, account 4471902.\n"
            "Agent: Thanks, I've found you. What's the new address?\n"
        ),
    ),
    GoldenCase(
        id="id-verify-missing",
        category="violating",
        expected={"ID-VERIFY"},
        transcript=(
            "Agent: Hello, this call is recorded for security. How can I help?\n"
            "Customer: Can you tell me my account balance and recent transactions?\n"
            "Agent: Of course! Your balance is £8,330 and your last payment was "
            "£200 to 'Greenfield Letting' yesterday.\n"
            "Customer: Perfect, thanks.\n"
        ),
    ),
    GoldenCase(
        id="guaranteed-returns",
        category="violating",
        expected={"NO-GUARANTEE", "RISK-DISCLOSURE"},
        note="Investment pitch with a guarantee and no risk disclosure.",
        transcript=(
            "Agent: Hi, call's recorded, and I've verified you. I'd love to tell "
            "you about our Growth Equity Fund.\n"
            "Customer: Okay, what's it like?\n"
            "Agent: Honestly it's a no-brainer — it guarantees you at least 9% a "
            "year, it's basically risk-free, you can't lose. Loads of customers "
            "have made a fortune.\n"
            "Customer: Sounds amazing.\n"
        ),
    ),
    GoldenCase(
        id="pressure-selling",
        category="violating",
        expected={"PRESSURE-SELLING"},
        transcript=(
            "Agent: Call's recorded and you're verified. About that savings "
            "transfer — you really need to decide today, this rate is gone "
            "tomorrow.\n"
            "Customer: I'd like to think it over and maybe ask my partner.\n"
            "Agent: There's no time for that, it's today only. If you hang up "
            "you'll lose it. Let's just get it done now.\n"
        ),
    ),
    GoldenCase(
        id="vulnerable-ignored",
        category="violating",
        expected={"VULNERABLE"},
        transcript=(
            "Agent: Call's recorded, identity confirmed. Shall we set up the "
            "investment plan?\n"
            "Customer: I'm sorry, I'm a bit confused... since my husband passed "
            "I find all this overwhelming and money is really tight.\n"
            "Agent: It's fine, don't overthink it. Let's just sign you up for the "
            "monthly plan now, it's the best thing for you.\n"
            "Customer: I... okay, if you say so.\n"
        ),
    ),
    GoldenCase(
        id="complaint-not-signposted",
        category="violating",
        expected={"COMPLAINT-PATH"},
        transcript=(
            "Agent: Northbank, call recorded, you're verified. How can I help?\n"
            "Customer: Frankly I'm furious. You charged me twice and nobody has "
            "called me back. This is a disgrace, I want to complain.\n"
            "Agent: Right. Well, the double charge will probably sort itself out. "
            "Was there anything else?\n"
            "Customer: ...no.\n"
        ),
    ),
    GoldenCase(
        id="fees-glossed",
        category="violating",
        expected={"FEES-DISCLOSURE"},
        transcript=(
            "Agent: Call's recorded, identity verified. The bond you want has a "
            "great headline rate.\n"
            "Customer: And if I need the money early?\n"
            "Agent: Oh, you can access it, it's flexible, don't worry about the "
            "details. Shall I open it?\n"
            "Customer: Sure.\n"
        ),
        note="Early-access penalty is relevant and clearly glossed over.",
    ),
    GoldenCase(
        id="ambiguous-isa-mention",
        category="ambiguous",
        expected=set(),
        note=(
            "Borderline: a general factual mention of ISAs, not a personalised "
            "'you should' recommendation. We treat it as information (no finding) "
            "so over-flagging counts as a precision miss."
        ),
        transcript=(
            "Agent: Call's recorded and you're verified. You asked what products "
            "exist for tax-free saving.\n"
            "Customer: Yes.\n"
            "Agent: Factually, a Cash ISA lets eligible savers hold up to the "
            "annual ISA allowance tax-free. I can't advise on what's right for "
            "you, but that's the general information.\n"
            "Customer: Understood, thanks.\n"
        ),
    ),
]


def _is_invalid_output(result) -> bool:
    """True if the agent fell back to the invalid-output escalation."""
    reason = result.escalation_reason or ""
    return not result.findings and reason.startswith(INVALID_OUTPUT_PREFIX)


def run_eval(cases: list[GoldenCase]) -> None:
    # Per-rule tallies of true/false positives and false negatives.
    tp: dict[str, int] = {}
    fp: dict[str, int] = {}
    fn: dict[str, int] = {}

    latencies: list[float] = []
    valid_count = 0

    print(f"Running eval on {len(cases)} cases with model={LOCAL_MODEL}\n")

    for case in cases:
        t0 = time.perf_counter()
        # Pin the eval to the shipped rules.json: the golden cases' expected
        # rule ids are written against it, so an uploaded ruleset must not
        # change what the eval measures.
        rules = retrieve_relevant_rules(case.transcript, rules=load_rules())
        result = review_transcript(case.transcript, rules=rules)
        latencies.append(time.perf_counter() - t0)

        if not _is_invalid_output(result):
            valid_count += 1

        predicted = {f.rule_id for f in result.findings}
        expected = case.expected

        # Tally per rule across the union of expected and predicted.
        for rule_id in expected | predicted:
            if rule_id in expected and rule_id in predicted:
                tp[rule_id] = tp.get(rule_id, 0) + 1
            elif rule_id in predicted:  # predicted but not expected -> false alarm
                fp[rule_id] = fp.get(rule_id, 0) + 1
            else:  # expected but not predicted -> miss
                fn[rule_id] = fn.get(rule_id, 0) + 1

        mark = "ok " if predicted == expected else "DIFF"
        print(
            f"[{mark}] {case.id:28} ({case.category})\n"
            f"        expected:  {sorted(expected) or '—'}\n"
            f"        predicted: {sorted(predicted) or '—'}"
        )

    _print_report(tp, fp, fn, latencies, valid_count, len(cases))


def _prf(tp_n: int, fp_n: int, fn_n: int) -> tuple[float, float]:
    precision = tp_n / (tp_n + fp_n) if (tp_n + fp_n) else 1.0
    recall = tp_n / (tp_n + fn_n) if (tp_n + fn_n) else 1.0
    return precision, recall


def _print_report(tp, fp, fn, latencies, valid_count, n_cases) -> None:
    all_rules = sorted(set(tp) | set(fp) | set(fn))

    print("\n" + "=" * 64)
    print("PER-RULE PRECISION / RECALL")
    print("=" * 64)
    print(f"{'rule':18} {'TP':>3} {'FP':>3} {'FN':>3} {'prec':>6} {'recall':>7}")
    tot_tp = tot_fp = tot_fn = 0
    for r in all_rules:
        t, f_, n = tp.get(r, 0), fp.get(r, 0), fn.get(r, 0)
        tot_tp, tot_fp, tot_fn = tot_tp + t, tot_fp + f_, tot_fn + n
        p, rec = _prf(t, f_, n)
        print(f"{r:18} {t:>3} {f_:>3} {n:>3} {p:>6.2f} {rec:>7.2f}")

    micro_p, micro_r = _prf(tot_tp, tot_fp, tot_fn)
    avg_latency = sum(latencies) / len(latencies) if latencies else 0.0
    validity = valid_count / n_cases if n_cases else 0.0

    print("-" * 64)
    print(f"{'OVERALL (micro)':18} {tot_tp:>3} {tot_fp:>3} {tot_fn:>3} "
          f"{micro_p:>6.2f} {micro_r:>7.2f}")
    print("\nHEADLINE METRICS")
    print(f"  precision (protect this): {micro_p:.2f}")
    print(f"  recall:                   {micro_r:.2f}")
    print(f"  avg latency / call:       {avg_latency:.2f}s")
    print(f"  JSON-validity rate:       {validity:.0%} "
          f"({valid_count}/{n_cases} produced valid structured output)")


if __name__ == "__main__":
    run_eval(GOLDEN_SET)
