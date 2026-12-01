# VAT rates as fractions
VAT = {"DE": 0.19, "FR": 0.20, "UA": 0.20, "US": 0.0}


def rate_for(country):
    return VAT.get(country, 0.0)
