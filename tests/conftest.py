import pytest
from pms.accounts import generate_accounts
from pms.data import load_prices
from pms.simulation import simulate

@pytest.fixture(scope="session")
def market():
    return load_prices()

@pytest.fixture(scope="session")
def accounts():
    return generate_accounts(42)

@pytest.fixture(scope="session")
def result(market, accounts):
    return simulate(market, accounts)
