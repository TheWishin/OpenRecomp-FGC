"""test_window_layout at 1280x720; a file of its own, so that both run side by side."""
import unittest

from test_window_layout import layouts

Layout720 = type("Layout720", (unittest.TestCase,), layouts((1280, 720)))


if __name__ == "__main__":
    unittest.main()
