def uniform_shock_to_limit(current_loss, portfolio_value, loss_limit):
    if portfolio_value<=0 or loss_limit<current_loss: raise ValueError("invalid reverse-stress inputs")
    return (loss_limit-current_loss)/portfolio_value
