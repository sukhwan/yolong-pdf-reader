"""core.layout tests."""
import unittest

from core.layout import MODE_CONTINUOUS, MODE_SINGLE, MODE_TWO, Layout, SingleScroll, fit_zoom, make_rows

A4 = (595, 842)


class RowsTest(unittest.TestCase):
    def test_single_scroll_maps_the_whole_document(self):
        s = SingleScroll([1000, 500, 900], 600)      # the second page fits the view
        self.assertEqual((s.starts, s.maxes, s.maximum), ([0, 1000, 1600], [400, 0, 300], 1900))
        for value, want in ((0, (0, 0)), (400, (0, 400)), (600, (0, 400)), (800, (1, 0)), (1000, (1, 0)),
                            (1600, (2, 0)), (1900, (2, 300))):
            self.assertEqual(s.at(value), want, value)

    def test_continuous_and_single(self):
        self.assertEqual(make_rows(3, MODE_CONTINUOUS), [[0], [1], [2]])
        self.assertEqual(make_rows(3, MODE_SINGLE), [[0], [1], [2]])

    def test_two_with_cover(self):
        self.assertEqual(make_rows(5, MODE_TWO, cover=True), [[0], [1, 2], [3, 4]])
        self.assertEqual(make_rows(4, MODE_TWO, cover=True), [[0], [1, 2], [3]])

    def test_two_without_cover(self):
        self.assertEqual(make_rows(5, MODE_TWO, cover=False), [[0, 1], [2, 3], [4]])
        self.assertEqual(make_rows(0, MODE_TWO), [])


class LayoutTest(unittest.TestCase):
    def test_stacking(self):
        sizes = [A4] * 3
        lay = Layout(sizes, make_rows(3, MODE_CONTINUOUS), 1.0, margin=10, gap=5)
        self.assertEqual(lay.rects[0], (10, 10, 595, 842))
        self.assertEqual(lay.rects[1][1], 10 + 842 + 5)
        self.assertEqual(lay.width, 595 + 20)
        self.assertEqual(lay.height, 3 * 842 + 2 * 5 + 20)

    def test_two_page_centering(self):
        sizes = [A4] * 3
        lay = Layout(sizes, make_rows(3, MODE_TWO, cover=True), 0.5, margin=10, gap=4)
        row_w = 595 + 4  # two pages * 0.5 + gap
        self.assertAlmostEqual(lay.width, row_w + 20)
        # the cover is centered in its row
        x0 = lay.rects[0][0]
        self.assertAlmostEqual(x0, 10 + (row_w - 297.5) / 2)
        self.assertEqual(lay.rects[2][0], lay.rects[1][0] + 297.5 + 4)
        self.assertEqual(lay.rects[1][1], lay.rects[2][1])

    def test_mixed_sizes_vertical_center(self):
        sizes = [(100, 200), (100, 100)]
        lay = Layout(sizes, [[0, 1]], 1.0, margin=0, gap=0)
        self.assertEqual(lay.rects[1][1], 50)

    def test_visible_rows(self):
        sizes = [(100, 100)] * 100
        lay = Layout(sizes, make_rows(100, MODE_CONTINUOUS), 1.0, margin=0, gap=10)
        # row height + gap = 110
        self.assertEqual(lay.row_at(0), 0)
        self.assertEqual(lay.row_at(225), 2)
        self.assertEqual(list(lay.visible_rows(225, 335)), [2, 3])
        self.assertEqual(list(lay.visible_rows(225, 335, extra=2)), [0, 1, 2, 3, 4, 5])
        self.assertEqual(list(lay.visible_rows(20_000, 30_000)), [99])
        self.assertEqual(lay.pages_in(range(2, 4)), [2, 3])

    def test_fit_zoom(self):
        sizes = [A4] * 3
        z = fit_zoom(sizes, [0], 595 + 24, 2000, "width", margin=12)
        self.assertAlmostEqual(z, 1.0)
        z = fit_zoom(sizes, [0], 2000, 842 + 24, "page", margin=12)
        self.assertAlmostEqual(z, 1.0)
        z = fit_zoom(sizes, [1, 2], 2 * 595 + 8 + 24, 5000, "width", margin=12, gap=8)
        self.assertAlmostEqual(z, 1.0)


if __name__ == "__main__":
    unittest.main()
