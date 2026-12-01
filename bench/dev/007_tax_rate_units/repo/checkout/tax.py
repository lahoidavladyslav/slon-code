def tax_amount(net, rate_percent):
    """Tax for a net amount; rate is given in percent, e.g. 19 for 19%."""
    return net * rate_percent / 100
