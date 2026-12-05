import pytest
from app.market.generator import generate_market_data
from app.market.pit_view import PointInTimeView

def test_view_owns_only_prefix_and_rejects_future_access():
    path=generate_market_data(seed=42,days=60)
    view=PointInTimeView(path,day=20)
    assert len(view.history("EQ01"))==21
    assert len(view.returns("EQ01"))==20
    assert not hasattr(view,"market_data")
    with pytest.raises(ValueError,match="look-ahead"):
        view.price("EQ01",21)
