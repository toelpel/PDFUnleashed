from pdfunleashed.domain.ocr import level, reading_order, split_line, without_native

Q = [[0, 0], [100, 0], [100, 10], [0, 10]]


def column(x, width, top, n):
    return [(x, top + 14 * i, x + width, top + 14 * i + 10) for i in range(n)]


def test_two_columns_below_a_heading():
    head, left = [(50, 20, 500, 40)], column(50, 200, 60, 6)
    right, foot = column(300, 200, 60, 6), [(200, 700, 350, 710)]
    rects = [x for pair in zip(left, right, strict=True) for x in pair] + head + foot
    read = [rects[i] for i in reading_order(rects)]
    assert read == head + left + right + foot


def test_a_table_is_read_row_by_row():
    rects = [c for i in range(6) for c in ((50, 20 * i, 200, 20 * i + 10),
                                           (400, 20 * i, 440, 20 * i + 10))]  # fmt: skip
    assert reading_order(rects) == list(range(12))


def test_a_slightly_slanted_line_stays_together():
    assert reading_order([(200, 4, 300, 14), (0, 0, 100, 10), (0, 20, 100, 30)]) == [1, 0, 2]


def test_words_are_placed_even_if_the_recogniser_split_differently():
    words = split_line("ab cdef", Q, 0.9, [("abcdef", 0.9, Q)])
    assert [w["t"] for w in words] == ["ab", "cdef"]
    assert words[1]["q"][0][0] > words[0]["q"][1][0] and words[1]["q"][1][0] == 100


def test_numbers_are_looked_at_more_closely():
    assert level({"t": "Haus", "c": 0.98}) == "good"
    assert level({"t": "1'250.00", "c": 0.98}) == "unsure"
    assert level({"t": "März2025", "c": 1.0}) == "unsure"
    assert level({"t": "CH93", "c": 1.0}) == "good"
    assert level({"t": "Haus", "c": 0.5}) == "doubtful"
    assert level({"t": "Haus", "c": 0.5, "ok": True}) == "good"


def test_real_text_is_not_recognised_again():
    word = {"t": "x", "q": Q, "c": 1}
    assert without_native([word], [(0, 0, 60, 10)]) == []
    assert without_native([word], [(0, 20, 60, 30)]) == [word]
