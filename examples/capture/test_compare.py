import unittest

from compare import compare


def sample(frame):
    before = frame[0]
    frame[0] += 1
    return before


class CaptureTest(unittest.TestCase):
    def test_shared_frame_changes_the_second_read(self):
        frame = bytearray([8])
        self.assertEqual((sample(frame), sample(frame)), (8, 9))

    def test_separate_frames_start_with_the_same_byte(self):
        frame = bytearray([8])
        self.assertEqual(compare(frame, sample), (8, 8))
        self.assertEqual(frame, bytearray([8]))
