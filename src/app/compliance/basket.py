from app.schemas.contracts import Basket

def validate_basket_scope(basket: Basket):
    return all(order.client_id==basket.client_id for order in basket.orders)
