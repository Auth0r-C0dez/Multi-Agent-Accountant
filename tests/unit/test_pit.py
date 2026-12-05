import pytest
from app.market.pit_view import PointInTimeView

def test_point_in_time_view_blocks_future():
    view=PointInTimeView({"A":[1,2,3]},1)
    assert view.price("A",1)==2
    with pytest.raises(ValueError): view.price("A",2)
