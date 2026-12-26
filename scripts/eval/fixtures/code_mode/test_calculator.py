from calculator import average


def test_average_regular():
    assert average([2, 4, 6]) == 4


def test_average_empty():
    assert average([]) == 0.0
