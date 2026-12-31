import pytest


@pytest.fixture
def client():
    # Standalone tests do not need a running Flask application.
    from webserver import app

    return app.test_client()
