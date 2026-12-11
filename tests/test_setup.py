import codeintel


def test_setup() -> None:
    """Check that the project package is importable in the test environment."""
    assert codeintel.__name__ == "codeintel"
