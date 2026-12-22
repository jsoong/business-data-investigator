"""The page, the statuses and the exports (P1–P8, S5, T8). The model is scripted, so nothing here needs a key."""

import html
import json
import re

import pytest

from investigator import config, store
from investigator.app import create_app
from investigator.cli import main
from investigator.loop import ask
from investigator.model import LiveModel, ModelUnavailable, RequestRejected, ScriptedModel
from investigator.render import _steps, answer_page, fill
from investigator.simulate import RAW_JOIN
from scripted import AUGUST, BOTH, QUESTION, SEED_REPORT, SEPTEMBER, TOTALS, call, figures, query, reply, report

JUNE = ("2026-06-01", "2026-07-01")
SEGMENTS = query(
    "SELECT month, segment, (SELECT SUM(amount_cents) FROM orders JOIN customers USING (customer_id) WHERE segment = s.segment AND substr(order_date, 1, 7) = month) AS gross_cents, "
    "(SELECT COALESCE(SUM(r.amount_cents), 0) FROM refunds r JOIN orders USING (order_id) JOIN customers USING (customer_id) WHERE segment = s.segment AND substr(refund_date, 1, 7) = month) AS refunds_cents "
    "FROM (SELECT DISTINCT segment FROM customers) s, (SELECT '2026-08' AS month UNION SELECT '2026-09')"
)
SPLIT = figures("Q2", "segment", (AUGUST, "small", 5000, 1000), (AUGUST, "large", 5000, 0), (SEPTEMBER, "small", 5000, 3000), (SEPTEMBER, "large", 5000, 0))
RIGHT = figures("Q1", "total", (AUGUST, None, 10000, 1000), (SEPTEMBER, None, 10000, 3000))
BY_SEGMENT = [query(TOTALS), SEGMENTS, report(BOTH, RIGHT + SPLIT)]
WRONG = report(BOTH, figures("Q1", "total", (AUGUST, None, 10000, 1000), (SEPTEMBER, None, 10000, 2000)))


@pytest.fixture
def browser(runs, monkeypatch):
    monkeypatch.delenv(config.API_KEY_NAME, raising=False)
    return create_app().test_client()


@pytest.fixture
def post(browser, monkeypatch):
    """Ask through the page with these replies, and return the page that opens, as a person reads it."""

    def send(replies, **form):
        monkeypatch.setattr("investigator.app.LiveModel", lambda: ScriptedModel(replies))
        answer = browser.post("/ask", data={"question": QUESTION, **form}, follow_redirects=True)
        assert answer.status_code == 200
        return answer.text

    return send


def words(page):
    """The page's text, without tags, styles or scripts."""
    page = re.sub(r"<(style|script)>.*?</\1>", " ", page, flags=re.S)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page)).split())


def saved_page(run, exported=False):
    return answer_page(store.conversation(run), exported=exported)


# The question box


def test_the_first_page_has_a_box_five_suggestions_and_the_switch(browser):
    page = browser.get("/").text
    assert '<form method="post" action="/ask">' in page and 'name="question"' in page
    assert len(re.findall(r'<li><a href="/\?question=', page)) == 5
    assert re.findall(r'name="data" value="(\w+)"( checked)?', page) == [("seed", " checked"), ("extended", "")]
    assert f"Set {config.API_KEY_NAME}" in words(page)


def test_a_suggestion_fills_the_box_and_sets_the_switch(browser):
    link = html.unescape(re.findall(r'<li><a href="([^"]+)">What drove', browser.get("/").text)[0])
    page = browser.get(link).text
    assert "What drove the change in net sales from July to August 2026?</textarea>" in page
    assert 'value="extended" checked' in page


def test_the_switch_chooses_the_data_and_a_follow_up_ignores_it(browser, post):
    post(BY_SEGMENT)
    [first] = store.all_runs()
    post([report(BOTH, SPLIT)], parent=first, data="extended")
    [second] = set(store.all_runs()) - {first}
    assert (store.read(second)["parent"], store.read(second)["data"]) == (first, "seed")
    post([query(TOTALS), WRONG], data="extended")
    assert sorted(store.read(run)["data"] for run in store.all_runs()) == ["extended", "seed", "seed"]


@pytest.mark.parametrize("form", [{"question": "  "}, {"data": "other"}])
def test_an_empty_question_or_unknown_data_asks_nothing(browser, form):
    assert browser.post("/ask", data={"question": QUESTION, **form}).status_code == 400
    assert store.all_runs() == []


# The answer


def test_the_seed_answer_reads_in_the_agreed_order(post):
    text = words(post(BY_SEGMENT))
    parts = [
        "Net sales fell $20.00 in September 2026, to $70.00. Gross stayed at $100.00, and refunds rose from $10.00 to $30.00.",
        "“Sales” here means net sales : gross sales minus refunds.",
        "Amounts are in US dollars.",
        "August 2026: records dated 2026-08-05 to 2026-08-20",
        "Where the change came from",
        "What the records can’t show",
        "What to check next",
        "Checks",
        "Queries",
    ]
    places = [text.index(part) for part in parts]
    assert places == sorted(places)


def test_the_steps_go_from_one_net_to_the_other(post):
    chart = re.search(r"<svg.*?</svg>", post(BY_SEGMENT), re.S)[0]
    assert re.findall(r'<text class="amount"[^>]*>([^<]+)<', chart) == ["$90.00", "$0.00", "−$20.00", "$70.00"]
    heights = [float(height) for height in re.findall(r'<rect[^>]* height="([\d.]+)"', chart)]
    assert heights == pytest.approx([160, 1, 160 * 20 / 90, 160 * 70 / 90])


def test_the_steps_can_cross_zero():
    total = {"amounts": [{"net": 1200}, {"net": -300}], "change": {"gross": -1200}}
    steps = _steps({"table": [total], "periods": [{"name": "A"}, {"name": "B"}], "compared": ["A", "B"]})
    chart = fill("chart.html", steps=steps)
    assert re.findall(r'<text class="amount"[^>]*>([^<]+)<', chart) == ["$12.00", "−$12.00", "−$3.00", "−$3.00"]
    boxes = [float(number) for box in re.findall(r' y="([\d.]+)" height="([\d.]+)"', chart) for number in box]
    assert boxes == pytest.approx([30, 128, 30, 128, 158, 32, 158, 32])


def test_the_table_shows_zero_refunds_for_the_large_segment(post):
    row = re.search(r"<tr><th>large</th>.*?</tr>", post(BY_SEGMENT), re.S)[0]
    assert words(row) == "large $50.00 $0.00 $50.00 $50.00 $0.00 $50.00 $0.00 $0.00 $0.00"
    assert re.findall(r'href="#(Q\d)"', row) == ["Q2"] * 4  # net and changes are code's, so they have no link


def test_counts_sit_below_the_table_with_their_label(post):
    counting = query("SELECT COUNT(*) AS refund_count FROM refunds WHERE refund_date >= '2026-09-01'")
    count = {"label": "Refunds in September 2026", "value": 2, "unit": "refunds", "group": None, "query_id": "Q2", "column": "refund_count"}
    text = words(post([query(TOTALS), counting, report(BOTH, RIGHT, other_figures=[count])]))
    assert text.index("Refunds in September 2026: 2 refunds (traced, not recalculated, from Q2 )") > text.index("An amount with a link")


def test_a_count_names_its_group_and_no_export_holds_an_amount_from_its_label(post, browser):
    counting = query("SELECT 'small' AS segment, 2 AS refund_count")
    count = {"label": "Refunds, up $29.99", "value": 2, "unit": "refunds", "group": "small", "query_id": "Q2", "column": "refund_count"}
    page = post([query(TOTALS), counting, report(BOTH, RIGHT, other_figures=[count])])
    assert "Refunds, up [number removed] (small): 2 refunds" in words(page)
    [run] = store.all_runs()
    for shown in (page, *(browser.get(f"/export/{ending}/{run}").text for ending in ("html", "json"))):
        assert "29.99" not in shown


@pytest.mark.parametrize("run", store.all_runs())
def test_every_link_to_a_query_finds_it_even_from_an_earlier_question(run):
    page = saved_page(run)
    places = re.findall(r'<details id="(Q\d+)"', page)
    assert len(places) == len(set(places))
    assert set(re.findall(r'href="#([^"]*)"', page)) <= set(places)


def test_every_attempt_shows_its_purpose_sql_status_and_result():
    text = words(saved_page("simulated/seventh-attempt"))
    for part in ("Q2 · Failed · Model’s note, not checked: A failed query", "SELECT nope FROM orders", "Q6 · Refused", "Q7 · Over the limit, so not run", "row_count 2"):
        assert part in text


def test_removed_numbers_are_counted(post):
    text = words(post([query(TOTALS), report(BOTH, RIGHT, explanation=[{"sentence": "Refunds rose $30 in 2026.", "measure": "refunds"}])]))
    assert "Refunds rose [number removed] in 2026." in text
    assert "Numbers removed from its sentences: 1." in text


def test_a_planted_error_turns_one_check_red_and_holds_back_the_explanation():
    page = saved_page("simulated/raw-join")
    checks = [("Match", "pass", "Pass"), ("Recalculate", "fail", "Fail"), ("Add up", "pass", "Pass")]
    assert re.findall(r'<tr><td>([\w ]+)</td><td class="(\w+)">(\w+)</td><td>', page) == checks
    assert "total gross in September 2026 $187.00 $137.00" in words(page)
    assert "Refunds rose while gross stayed level" not in page and "<svg" not in page


# P10: a deliberate mistake


def test_the_raw_join_stands_beside_the_right_totals_and_is_labeled(browser):
    assert '<a href="/raw-join">' in browser.get("/").text
    page = browser.get("/raw-join").text
    text = words(page)
    assert "Deliberate mistake" in text and "Raw join (wrong on purpose) Right totals" in text
    assert "A common mistake says net sales rose $30.00. They really fell $20.00." in text
    assert "August 2026 $100.00 $10.00 $90.00 $100.00 $10.00 $90.00" in text
    assert "September 2026 $150.00 $30.00 $120.00 $100.00 $30.00 $70.00" in text
    assert "Change +$50.00 +$20.00 +$30.00 $0.00 +$20.00 −$20.00" in text
    wrong = re.findall(r'<td class="number[^"]* fail">([^<]+)<', page)
    assert wrong == ["$150.00", "$120.00", "+$50.00", "+$30.00"]  # only the raw join's side is marked


def test_the_checks_catch_the_same_raw_join_in_an_answer(post):
    raw = figures("Q1", "total", (AUGUST, None, 10000, 1000), (SEPTEMBER, None, 15000, 3000))
    text = words(post([query(RAW_JOIN), report(BOTH, raw)]))
    assert "Simulated Check failed" in text and "total gross in September 2026 $150.00 $100.00" in text


# T8: every status and every stop reason

BAD_FORMAT = reply("end_turn", {"type": "text", "text": "{}"})
ONE_MEASURE = report(BOTH, [item for item in RIGHT if item["measure"] == "refunds"])
JUNE_TOTALS = figures("Q1", "total", (JUNE, None, 0, 0))
ENDINGS = {
    "every check passed": ([query(TOTALS), SEED_REPORT], "Checked", "Numbers removed from its sentences: 0."),
    "a check failed": ([query(TOTALS), WRONG], "Check failed", "total refunds in September 2026 $20.00 $30.00"),
    "never reports": ([query(TOTALS)] * 9, "Incomplete", "The model used all 9 calls without giving a report."),
    "totals missing twice": ([query(TOTALS), ONE_MEASURE, ONE_MEASURE], "Incomplete", "The report still lacks total gross from 2026-08-01"),
    "max_tokens": ([query(TOTALS), reply("max_tokens")], "Incomplete", "cut off at the limit of 16,000 tokens"),
    "refusal": ([query(TOTALS), reply("refusal")], "Incomplete", "The model declined to answer."),
    "model_context_window_exceeded": ([query(TOTALS), reply("model_context_window_exceeded")], "Incomplete", "The conversation grew too long"),
    "pause_turn": ([query(TOTALS), reply("pause_turn")], "Incomplete", "The model paused before it finished."),
    "a new stop reason": ([query(TOTALS), reply("something_new")], "Incomplete", "this app doesn't know: something_new"),
    "a rejected request": ([query(TOTALS), RequestRejected("The API rejected the request (400): bad")], "Incomplete", "rejected the request (400)"),
    "an outage": ([query(TOTALS), ModelUnavailable("The API is having an outage (529): busy")], "Model unavailable", "The API is having an outage (529)"),
    "end_turn with a wrong format twice": ([query(TOTALS), BAD_FORMAT, BAD_FORMAT], "Invalid report", "The report's format was still wrong."),
    "schema_enforcement_failed": ([query(TOTALS), *[reply("schema_enforcement_failed", call("SELECT 1"))] * 2], "Invalid report", "couldn't make it match the schema"),
    "nothing recorded": ([query(TOTALS), report([JUNE], JUNE_TOTALS)], "No records", "Nothing is recorded in June 2026."),
}
NO_ANSWER = {
    "Incomplete": "No answer: the question stopped before there was a report",
    "Model unavailable": "No saved answer is shown in its place.",
    "Invalid report": "the model’s report was in the wrong format twice, so none of its figures are shown",
}


@pytest.mark.parametrize("ending", ENDINGS)
def test_each_status_and_stop_reason_shows_its_own_message(post, ending):
    replies, status, message = ENDINGS[ending]
    page = post(replies)
    text = words(page)
    assert text.count(f"Simulated {status}") == 1
    assert message in text
    assert ("Its failure is simulated too." in text) == (status not in ("Checked", "No records"))
    assert "Q1 · Worked" in text  # the queries that ran are always there
    if status in NO_ANSWER:
        assert NO_ANSWER[status] in text
    if status not in ("Checked", "Check failed"):
        assert "$" not in text
    if status in NO_ANSWER:
        assert "There is no report to follow up." in text and 'name="parent"' not in page
    else:
        assert 'name="parent"' in page


def test_an_answer_with_one_empty_period_names_it(post):
    text = words(post([query(TOTALS), report([JUNE, AUGUST], [*JUNE_TOTALS, *RIGHT[:2]])]))
    assert "Nothing is recorded in June 2026." in text and "Gross was $100.00" in text


# Labels, keys and safety


def test_without_a_key_a_question_and_a_follow_up_say_so(browser, post):
    page = browser.post("/ask", data={"question": QUESTION}, follow_redirects=True).text
    assert "Live Model unavailable" in words(page) and f"No API key. Set {config.API_KEY_NAME}" in words(page)


def test_a_saved_run_opens_as_replayed_exports_and_asks_for_a_key_to_go_on(browser, post, monkeypatch):
    post(BY_SEGMENT)
    [run] = store.all_runs()
    assert f"/replay/{run}" in browser.get("/").text
    page = browser.get(f"/replay/{run}").text
    assert "Replayed Checked" in words(page) and "the results are the same as before" in words(page)
    assert "This is a simulated run." in words(page)  # because that is what was replayed
    for ending in ("html", "json"):
        export = browser.get(f"/export/{ending}/{run}")
        assert export.status_code == 200 and f'filename="{run}.{ending}"' in export.headers["Content-Disposition"]
        assert f'href="/export/{ending}/{run}"' in page
    monkeypatch.setattr("investigator.app.LiveModel", LiveModel)
    text = words(browser.post("/ask", data={"question": "And by segment?", "parent": run}, follow_redirects=True).text)
    assert "Model unavailable" in text and "No API key" in text


def test_a_replay_that_differs_says_where(browser, post):
    post(BY_SEGMENT)
    [run] = store.all_runs()
    saved = store.read(run)
    saved["queries"][0]["rows"][0][1] = 1
    store.save(saved, config.RUNS, run)
    assert "This replay differs from the saved run in: queries[0].rows[0][1]" in words(browser.get(f"/replay/{run}").text)


def test_html_from_the_model_or_the_person_shows_as_text(post, browser):
    attack = "<script>alert('x')</script>"
    sentences = {
        "explanation": [{"sentence": attack, "measure": "net"}],
        "unknowns": [{"unknown": attack, "evidence": attack, "topic": "x"}],
        "next_check": attack,
        "reading": {"metric": "net", "periods": [{"start": start, "end": end} for start, end in BOTH], "assumptions": [{"assumption": attack, "topic": "x"}]},
    }
    odd = query(f"""SELECT '<script>alert(''x'')</script>' AS "<b>" """, attack)
    page = post([query(TOTALS), odd, report(BOTH, RIGHT, **sentences)], question=attack)
    for shown in (page, browser.get("/").text, browser.get(f"/export/html/{store.all_runs()[0]}").text):
        assert "<script>alert" not in shown and "<b>\"" not in shown
        assert "&lt;script&gt;alert(" in shown
    assert page.count("&lt;script&gt;") >= 9


def test_half_a_character_from_the_model_does_not_break_the_page(post):
    assert "\\ud800" in post([query(TOTALS), report(BOTH, RIGHT, next_check="Half: \ud800")])


def test_another_site_cannot_ask_a_question_or_read_the_page(browser):
    assert browser.post("/ask", data={"question": QUESTION}, headers={"Origin": "https://example.com"}).status_code == 403
    assert browser.get("/", headers={"Host": "example.com"}).status_code == 400
    assert browser.post("/ask", data={"question": QUESTION}, headers={"Origin": "http://localhost"}).status_code == 303
    assert len(store.all_runs()) == 1


def test_an_unknown_run_and_one_outside_the_folder_are_not_found(browser, tmp_path, monkeypatch):
    (tmp_path / "secret.json").write_text('{"exchanges": [], "parent": null}', encoding="utf-8")
    monkeypatch.chdir(tmp_path)  # a path is looked up from the current folder too, but only for a command
    for run in ("nope", "secret.json", "../secret", "%2e%2e/secret", (tmp_path / "secret").as_posix()):
        assert browser.get(f"/run/{run}", follow_redirects=True).status_code == 404, run  # “//” redirects to “/” first, as on Linux
        assert browser.post("/ask", data={"question": "x", "parent": run}).status_code == 404, run


def test_a_follow_up_that_cannot_be_asked_says_why(browser, post):
    post([reply("refusal")])
    answer = browser.post("/ask", data={"question": "x", "parent": store.all_runs()[0]})
    assert answer.status_code == 409 and "without a report" in answer.text


def test_the_page_listens_on_this_computer_only_and_without_debug(monkeypatch):
    seen = []
    monkeypatch.setattr("flask.Flask.run", lambda app, host, port, debug: seen.append((host, port, debug)))
    assert main(["serve", "--port", "8123"]) == 0
    assert seen == [("127.0.0.1", 8123, False)]


# Exports


def exported(run, folder):
    assert main(["export", run, "--out", str(folder)]) == 0
    return {path.suffix: path.read_text(encoding="utf-8") for path in folder.iterdir()}


def test_the_seed_report_shows_the_difference_and_gives_no_reason(tmp_path, monkeypatch):
    monkeypatch.delenv(config.API_KEY_NAME, raising=False)
    files = exported("demo/3-refunds", tmp_path)
    assert set(files) == {".html", ".json"}
    text = words(files[".html"])
    assert "Refunds rose $20.00 in September 2026, to $30.00." in text
    document = json.loads(files[".json"])
    # The demo is recorded again now and then, so its sentences come from the saved run and not from here.
    said = [item["sentence"] for item in document["answer"]["explanation"]] + [item["unknown"] for item in document["answer"]["unknowns"]]
    assert all(" ".join(sentence.split()) in text for sentence in said)
    assert any(re.search(r"\b(no|not|don.t)\b.*\b(reasons?|why)\b", sentence, re.I) for sentence in said)
    for name in ("question", "definitions", "answer", "queries", "figures", "checks"):
        assert document[name], name
    assert document["answer"]["assumptions"] and document["answer"]["explanation"] and document["queries"][0]["rows"]
    assert "exchanges" not in document and "report" not in document


def test_an_exported_follow_up_holds_the_queries_it_cites(tmp_path):
    files = exported("demo/2-segments", tmp_path)
    [earlier] = json.loads(files[".json"])["earlier_questions"]
    assert earlier["queries"] == store.read("demo/1-net-sales")["queries"]
    cited = {item["query_id"] for item in json.loads(files[".json"])["figures"]}
    assert cited and all(f'<details id="{query_id}"' in files[".html"] for query_id in cited)


@pytest.mark.parametrize("run", ["demo/1-net-sales", "demo/2-segments", "simulated/raw-join", "simulated/outage"])
def test_an_export_stands_alone_and_says_what_the_page_says(run, tmp_path):
    page, alone = words(saved_page(run)), exported(run, tmp_path)[".html"]
    assert not re.search(r'<form|href="/|src=|https?://|@import|url\(', alone)
    screen_only = page[page.index("Ask a follow-up" if "Ask a follow-up" in page else "There is no report") : page.index("Export as data (JSON)") + len("Export as data (JSON)")]
    assert words(alone) == " ".join(page.replace(screen_only, "").replace("· Ask a new question ", "").split())


def test_an_export_of_a_failed_answer_leaves_out_the_explanation(tmp_path):
    assert all("Refunds rose while gross stayed level" not in text for text in exported("simulated/raw-join", tmp_path).values())


def test_exporting_an_unknown_run_exits_with_2(tmp_path):
    assert main(["export", "nope", "--out", str(tmp_path)]) == 2


def test_ask_is_what_the_page_saves(post):
    post(BY_SEGMENT)
    saved = store.read(store.all_runs()[0])
    again = ask(QUESTION, ScriptedModel(BY_SEGMENT))
    assert (saved["answer"], saved["figures"]) == (again["answer"], again["figures"])
