from spritemine import object_spawn as spawn


def at(*columns):
    return [{"x": c, "y": 0} for c in columns]


def test_ordered_list_is_fully_reachable():
    assert spawn.unreachable(at(1, 2, 17, 40, 41, 200), False) == []


def test_screen_index_marks_empty_screens():
    assert spawn.screen_starts([0, 2, 2])[:4] == [0, None, 1, None]


def test_entry_after_a_later_screen_is_never_walked():
    # rows 13, 46, 55, 47: the order of the list in the 4-F2 bonus room. Row 47 belongs to screen 2 but sits behind a
    # screen 3 entry, so neither screen's walk gets to it.
    objects = [{"x": 8, "y": 13}, {"x": 9, "y": 46}, {"x": 9, "y": 55}, {"x": 6, "y": 47}]
    assert spawn.unreachable(objects, True) == [3]


def test_order_within_a_screen_does_not_matter():
    assert spawn.unreachable(at(5, 1, 20), False) == []
