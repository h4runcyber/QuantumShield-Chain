import dataclasses

import pytest

from qsc.security import (
    ALL_ATTACKS,
    audit_chain,
    format_report,
    nakamoto_probability,
    simulate_double_spend,
)
from qsc.security.attacks import Env, hashpower_double_spend
from qsc.security.cli import main as attack_cli
from qsc.transactions import COIN


@pytest.mark.parametrize("attack", ALL_ATTACKS, ids=lambda a: a.__name__)
def test_attack_outcome_as_expected(attack):
    result = attack()
    assert result.as_expected, result


def test_majority_attack_really_succeeds():
    r = hashpower_double_spend(0.7, confirmations=2, seed=3)
    assert not r.blocked and "geri alındı" in r.detail


@pytest.mark.parametrize("seed", range(3))
def test_small_attacker_loses(seed):
    r = hashpower_double_spend(0.1, confirmations=3, seed=seed)
    assert r.blocked


def test_report_format():
    text = format_report([a() for a in ALL_ATTACKS[:2]])
    assert "2/2" in text


# ---- olasılık -------------------------------------------------------------
@pytest.mark.parametrize(
    "q,z,expected",
    # Nakamoto (2008) makalesindeki tablo değerleri
    [(0.1, 0, 1.0), (0.1, 1, 0.2045873), (0.1, 5, 0.0009137), (0.3, 5, 0.1773523), (0.3, 10, 0.0416605)],
)
def test_nakamoto_paper_values(q, z, expected):
    assert nakamoto_probability(q, z) == pytest.approx(expected, abs=1e-6)


def test_majority_always_wins():
    assert nakamoto_probability(0.5, 10) == 1.0
    assert simulate_double_spend(0.6, 3, trials=500, seed=1) > 0.9


def test_more_confirmations_safer():
    vals = [simulate_double_spend(0.3, z, trials=4000, seed=2) for z in (1, 3, 6)]
    assert vals[0] > vals[1] > vals[2]
    assert vals[2] <= nakamoto_probability(0.3, 6) + 0.02


@pytest.mark.parametrize("q,z", [(0.1, 1), (0.3, 3), (0.4, 6)])
def test_simulation_matches_formula_when_tie_wins(q, z):
    sim = simulate_double_spend(q, z, trials=20_000, seed=5, must_overtake=False)
    assert sim == pytest.approx(nakamoto_probability(q, z), abs=0.03)


def test_invalid_q():
    with pytest.raises(ValueError):
        nakamoto_probability(1.5, 1)


# ---- denetim --------------------------------------------------------------
def test_audit_clean_chain():
    env = Env()
    env.chain.submit_transaction(env.tx(env.alice, env.bob, 2 * COIN, fee=10))
    env.clock.tick()
    env.chain.mine_block(env.bob.address)
    report = audit_chain(env.chain)
    assert report.ok, report.problems
    assert report.height == 3
    assert report.total_supply == report.max_supply  # ücretler yeni para yaratmaz


def test_audit_detects_state_inflation():
    env = Env()
    env.chain.state.balances[env.mallory.address] += 1000 * COIN
    report = audit_chain(env.chain)
    assert not report.ok
    assert any("arz" in p or "durumu" in p for p in report.problems)


def test_audit_detects_broken_link():
    env = Env()
    b = env.chain.blocks[2]
    env.chain.blocks[2] = dataclasses.replace(b, header=dataclasses.replace(b.header, prev_hash="00" * 32))
    assert not audit_chain(env.chain).ok


def test_attack_cli(capsys):
    assert attack_cli(["--trials", "200"]) == 0
    out = capsys.readouterr().out
    assert "14/14" in out and "formül" in out
