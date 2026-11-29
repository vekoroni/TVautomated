"""REL-01: macro-only guard plus shared net-return equivalence, no market I/O."""
import math

import pytest

from macro_board.cycle_option_compat import net_return_on_premium_raw as macro_return
from domain.option_valuation import (
    entry_cost_usd_per_share,
    exit_proceeds_usd_per_share,
    net_return_on_premium_raw as shared_return,
)


def previous_macro_formula(model, bid, ask, multiple):
    """Frozen valid-input formula from final-governance release 00ea11a."""
    extra_haircut = (multiple - 1.0) * (ask - bid) / 2.0
    return exit_proceeds_usd_per_share(model - extra_haircut, bid=bid, ask=ask) / entry_cost_usd_per_share(ask) - 1.0


@pytest.mark.parametrize('model', [0., .001, .1, 1., 12., 100.])
@pytest.mark.parametrize('bid,ask', [(0., .01), (0., 10.), (9., 10.), (10., 10.), (.001, .002)])
@pytest.mark.parametrize('multiple', [0., .5, 1., 2., 3., 10.])
def test_valid_quotes_match_shared_and_prior_formula(model, bid, ask, multiple):
    expected = shared_return(model, bid=bid, ask=ask, exit_spread_multiple=multiple)
    old = previous_macro_formula(model, bid, ask, multiple)
    actual = macro_return(model, bid=bid, ask=ask, exit_spread_multiple=multiple)
    assert math.isfinite(actual)
    assert abs(actual - expected) <= 1e-9
    assert abs(actual - old) <= 1e-9


@pytest.mark.parametrize('model,bid,ask', [
    (None, 9., 10.), (float('nan'), 9., 10.), (float('inf'), 9., 10.),
    (-1., 9., 10.), (True, 9., 10.), (12., None, 10.),
    (12., float('nan'), 10.), (12., -1., 10.), (12., 11., 10.),
    (12., True, 10.), (12., 0., 0.), (12., 0., None), (12., 0., True),
])
def test_macro_missing_invalid_evidence_guard_stays_unassessed(model, bid, ask):
    assert macro_return(model, bid=bid, ask=ask) is None


def test_missing_bid_is_an_intentional_macro_only_guard():
    assert shared_return(12., bid=None, ask=10.) is not None
    assert macro_return(12., bid=None, ask=10.) is None


@pytest.mark.parametrize('multiple', [-1., float('nan'), float('inf'), 'bad', True, None])
def test_invalid_stress_is_rejected_before_quote_guard(multiple):
    with pytest.raises(ValueError):
        macro_return(None, bid=None, ask=None, exit_spread_multiple=multiple)
