def suitable(asset_id, client_risk_band, product_risk_bands):
    band=product_risk_bands.get(asset_id)
    return band is not None and int(band)<=int(client_risk_band)
