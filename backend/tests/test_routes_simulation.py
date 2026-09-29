import time

from fastapi.testclient import TestClient

from backend.app.main import app

client = TestClient(app)

# Same fully-determined, hand-verifiable deal as test_simulation.py/
# test_opening_lead.py: South holds every spade, the other three seats are
# each pinned to one full outside suit via known cards -- the whole 52-card
# deal is fully specified, so results are deterministic.
SOUTH_ALL_SPADES = [f"S{r}" for r in "AKQJT98765432"]
NORTH_ALL_HEARTS = [f"H{r}" for r in "AKQJT98765432"]
EAST_ALL_DIAMONDS = [f"D{r}" for r in "AKQJT98765432"]
WEST_ALL_CLUBS = [f"C{r}" for r in "AKQJT98765432"]


def _base_payload(**overrides):
    payload = {
        "known_cards": {
            "S": SOUTH_ALL_SPADES,
            "N": NORTH_ALL_HEARTS,
            "E": EAST_ALL_DIAMONDS,
            "W": WEST_ALL_CLUBS,
        },
        "num_samples": 3,
    }
    payload.update(overrides)
    return payload


def _poll_until_done(analysis_id, job_id, timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        resp = client.get(f"/api/simulation/{analysis_id}/poll/{job_id}")
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] in ("done", "error", "cancelled"):
            return body
        time.sleep(0.05)
    raise TimeoutError("simulation generate job never finished")


def _generate_and_poll(**overrides):
    resp = client.post("/api/simulation/generate", json=_base_payload(**overrides))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    result = _poll_until_done(body["analysis_id"], body["job_id"])
    return body["analysis_id"], result


def _analyze_poll_until_done(analysis_id, job_id, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        resp = client.get(f"/api/simulation/{analysis_id}/analyze-poll/{job_id}")
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] in ("done", "error", "cancelled"):
            return body
        time.sleep(0.05)
    raise TimeoutError("simulation analyze job never finished")


def _analyze(analysis_id, contracts, vulnerability="none"):
    resp = client.post(
        f"/api/simulation/{analysis_id}/analyze-contracts",
        json={"contracts": contracts, "vulnerability": vulnerability},
    )
    return resp


def test_generate_and_poll_returns_a_deterministic_sample():
    analysis_id, result = _generate_and_poll()
    assert result["status"] == "done"
    assert result["sample_count"] == 3
    assert result["warning"] is None  # genuinely satisfied, not a fallback


def test_generate_reports_how_many_attempts_it_took():
    # Fully pinned deal -- every candidate is the same deal, so exactly
    # num_samples attempts are needed.
    analysis_id, result = _generate_and_poll(num_samples=3)
    assert result["attempts"] == 3


def test_generate_more_appends_deals_and_sums_attempts_and_time():
    analysis_id, first = _generate_and_poll(num_samples=3, events={"S": ["hcp"]})
    resp = client.post(f"/api/simulation/{analysis_id}/generate-more", json={"num_samples": 2})
    assert resp.status_code == 200, resp.text
    second = _poll_until_done(analysis_id, resp.json()["job_id"])
    assert second["status"] == "done"
    assert second["sample_count"] == 5
    assert second["attempts"] == 5
    assert second["elapsed_seconds"] >= first["elapsed_seconds"]
    # Events cover the whole combined set (South's fixed 10 HCP either way).
    assert second["events"][0]["value"] == 10.0


def test_generate_more_then_analyze_covers_every_deal():
    analysis_id, _ = _generate_and_poll(num_samples=1)
    contracts = [{"level": 4, "strain": "S", "doubled": "", "declarer": "S"}]
    job = _analyze(analysis_id, contracts).json()["job_id"]
    assert _analyze_poll_until_done(analysis_id, job)["rows"][0]["avg_tricks"] == 13.0

    more = client.post(f"/api/simulation/{analysis_id}/generate-more", json={"num_samples": 2}).json()
    _poll_until_done(analysis_id, more["job_id"])
    job = _analyze(analysis_id, contracts).json()["job_id"]
    result = _analyze_poll_until_done(analysis_id, job)
    assert result["status"] == "done"
    # Only the 2 new deals needed solving; all 3 are in the averages.
    assert result["rows"][0]["outcome_distribution"][0]["pct"] == 100.0


def test_generate_more_before_generate_is_a_404():
    resp = client.post("/api/simulation/nope/generate-more", json={})
    assert resp.status_code == 404
    assert "generate deals first" in resp.json()["detail"]


def test_generate_reports_how_long_it_took():
    analysis_id, result = _generate_and_poll(num_samples=3)
    assert isinstance(result["elapsed_seconds"], float)
    assert 0 <= result["elapsed_seconds"] < 10


def test_setup_request_defaults_to_500_samples_and_10_million_attempts():
    from backend.app.api.schemas import SimulationSetupRequest

    request = SimulationSetupRequest()
    assert request.num_samples == 500
    assert request.max_attempts == 10_000_000


def test_generate_reports_event_results_boolean_and_numeric():
    analysis_id, result = _generate_and_poll(
        num_samples=2, events={"S": ["hcp", "spades>=5"]}
    )
    events_by_expr = {e["expression"]: e for e in result["events"]}
    assert events_by_expr["hcp"]["is_boolean"] is False
    assert events_by_expr["hcp"]["value"] == 10.0  # South's AKQJ of spades
    assert events_by_expr["spades>=5"]["is_boolean"] is True
    assert events_by_expr["spades>=5"]["value"] == 1.0


def test_generate_rejects_invalid_global_constraints():
    resp = client.post(
        "/api/simulation/generate", json=_base_payload(global_constraints="this is not valid(((")
    )
    assert resp.status_code == 422
    assert "global_constraints" in str(resp.json()["detail"])


def test_generate_accepts_a_valid_global_constraint():
    # South is all spades (10 HCP: AKQJ), North all hearts (10 HCP: AKQJ)
    # -- a fully pinned deal, so this cross-seat constraint is trivially
    # satisfied.
    analysis_id, result = _generate_and_poll(global_constraints="hcp(north)+hcp(south)==20")
    assert result["status"] == "done"
    assert result["sample_count"] == 3


def test_generate_rejects_a_card_known_to_more_than_one_seat():
    resp = client.post(
        "/api/simulation/generate",
        json=_base_payload(known_cards={"N": ["SA"], "E": ["SA"]}),
    )
    assert resp.status_code == 422
    assert "SA" in resp.json()["detail"]["errors"][0]["message"] or "♠A" in resp.json()["detail"]["errors"][0]["message"]


def test_generate_rejects_an_unparseable_event_expression():
    resp = client.post(
        "/api/simulation/generate",
        json=_base_payload(events={"S": ["this is not valid((("]}),
    )
    assert resp.status_code == 422
    assert resp.json()["detail"]["errors"][0]["field"] == "events.S[0]"


def test_generate_reports_global_event_results():
    # South is all spades (10 HCP: AKQJ), North all hearts (10 HCP: AKQJ).
    analysis_id, result = _generate_and_poll(
        num_samples=2, global_events=["hcp(north)+hcp(south)"]
    )
    assert len(result["global_events"]) == 1
    entry = result["global_events"][0]
    assert entry["expression"] == "hcp(north)+hcp(south)"
    assert entry["is_boolean"] is False
    assert entry["value"] == 20.0


def test_generate_rejects_an_unparseable_global_event_expression():
    resp = client.post(
        "/api/simulation/generate",
        json=_base_payload(global_events=["this is not valid((("]),
    )
    assert resp.status_code == 422
    assert resp.json()["detail"]["errors"][0]["field"] == "global_events[0]"


def test_analyze_contracts_end_to_end_with_deterministic_scores():
    analysis_id, _ = _generate_and_poll(num_samples=1)
    resp = _analyze(analysis_id, [{"level": 4, "strain": "S", "doubled": "", "declarer": "S"}])
    assert resp.status_code == 200, resp.text
    job_id = resp.json()["job_id"]
    result = _analyze_poll_until_done(analysis_id, job_id)
    assert result["status"] == "done"
    rows = result["rows"]
    assert len(rows) == 1
    assert rows[0]["avg_tricks"] == 13.0
    assert rows[0]["make_rate"] == 1.0
    assert rows[0]["avg_score"] == 510.0  # 120 + 300 game bonus + 3*30 overtricks
    assert rows[0]["avg_imp"] is None
    assert rows[0]["avg_mp"] is None


def test_analyze_contracts_imp_and_mp_populate_for_two_rows():
    analysis_id, _ = _generate_and_poll(num_samples=1)
    resp = _analyze(
        analysis_id,
        [
            {"level": 4, "strain": "S", "doubled": "", "declarer": "S"},
            {"level": 7, "strain": "NT", "doubled": "", "declarer": "S"},
        ],
    )
    job_id = resp.json()["job_id"]
    result = _analyze_poll_until_done(analysis_id, job_id)
    rows = result["rows"]
    assert rows[0]["avg_score"] > rows[1]["avg_score"]
    assert rows[0]["avg_imp"] > 0
    assert rows[0]["avg_mp"] > 50.0


def test_analyze_contracts_second_call_reuses_cached_dd_tables_and_is_fast():
    # The point of the whole deferred-solving design: solving happens once,
    # on the FIRST analyze call for an analysis -- a second call (even with
    # different contracts) should reuse the cached tables rather than
    # re-solving, completing in effectively one poll cycle.
    analysis_id, _ = _generate_and_poll(num_samples=1)
    first = _analyze(analysis_id, [{"level": 4, "strain": "S", "doubled": "", "declarer": "S"}])
    _analyze_poll_until_done(analysis_id, first.json()["job_id"])

    second = _analyze(analysis_id, [{"level": 3, "strain": "NT", "doubled": "", "declarer": "S"}])
    assert second.status_code == 200
    # The job should already report "running" (not "solving") immediately,
    # since dd_tables were already cached by the first call.
    poll_resp = client.get(f"/api/simulation/{analysis_id}/analyze-poll/{second.json()['job_id']}")
    assert poll_resp.json()["status"] in ("running", "done")
    result = _analyze_poll_until_done(analysis_id, second.json()["job_id"])
    assert result["rows"][0]["avg_tricks"] == 0.0  # 3NT can't make a trick against 4 solid outside suits


def test_analyze_contracts_pass_row_is_all_zero():
    analysis_id, _ = _generate_and_poll(num_samples=1)
    resp = _analyze(
        analysis_id,
        [
            {"level": 4, "strain": "S", "doubled": "", "declarer": "S"},
            {"level": 0},
        ],
    )
    result = _analyze_poll_until_done(analysis_id, resp.json()["job_id"])
    pass_row = result["rows"][1]
    assert pass_row["avg_tricks"] == 0.0
    assert pass_row["avg_score"] == 0.0
    assert pass_row["make_rate"] == 0.0


def test_analyze_contracts_rejects_pass_only():
    analysis_id, _ = _generate_and_poll(num_samples=1)
    resp = _analyze(analysis_id, [{"level": 0}])
    assert resp.status_code == 422
    assert "PASS" in resp.json()["detail"]


def test_analyze_contracts_rejects_more_than_six_contracts():
    analysis_id, _ = _generate_and_poll(num_samples=1)
    contracts = [{"level": 3, "strain": "NT", "declarer": "S"} for _ in range(7)]
    resp = _analyze(analysis_id, contracts)
    assert resp.status_code == 422


def test_analyze_contracts_before_generate_gives_a_clear_404():
    resp = _analyze("doesnotexist", [{"level": 3, "strain": "NT", "declarer": "S"}])
    assert resp.status_code == 404
    assert "generate deals first" in resp.json()["detail"]


def test_poll_unknown_job_gives_404():
    analysis_id, _ = _generate_and_poll(num_samples=1)
    resp = client.get(f"/api/simulation/{analysis_id}/poll/doesnotexist")
    assert resp.status_code == 404


def test_analyze_poll_unknown_job_gives_404():
    analysis_id, _ = _generate_and_poll(num_samples=1)
    resp = client.get(f"/api/simulation/{analysis_id}/analyze-poll/doesnotexist")
    assert resp.status_code == 404
