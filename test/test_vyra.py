from app.main import app


def test_app_is_created():
    assert app is not None


def test_openapi_schema_is_available():
    schema = app.openapi()
    assert "paths" in schema
