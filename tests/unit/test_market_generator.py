from app.market.generator import ASSETS, seeded_prices

def test_seeded_synthetic_prices_are_reproducible():
    first=seeded_prices(seed=17,days=20)
    second=seeded_prices(seed=17,days=20)
    assert tuple(first)==ASSETS
    assert first==second
    assert all(len(prices)==21 for prices in first.values())
