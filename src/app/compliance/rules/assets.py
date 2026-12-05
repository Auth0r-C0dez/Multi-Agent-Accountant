def eligible(asset_id, eligible_assets, restricted_assets):
    return asset_id in eligible_assets and asset_id not in restricted_assets


def not_restricted(asset_id, restricted_assets):
    return asset_id not in restricted_assets


def not_client_restricted(asset_id, client_restricted_assets):
    return asset_id not in client_restricted_assets
