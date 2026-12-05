import pytest
from app.market.pit_view import PointInTimeView

def test_point_in_time_view_never_exposes_a_future_bar():
    view=PointInTimeView({"asset":[100,101,102,103]},day=1)
    assert view.price("asset",1)==101
    with pytest.raises(ValueError,match="look-ahead"):
        view.price("asset",2)
