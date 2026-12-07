#!/usr/bin/env python3

# MIT License
# Copyright (c) 2025 - 2026 _VIFEXTech

"""
Tests for CRC utilities.
"""

import os
import random
import sys
import unittest

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpbinject.utils.crc import CRC16_TABLE, crc16, crc16_update


def _reference_crc16(data, crc=0xFFFF):
    """CRC-16-CCITT computed bit by bit, independent of the table and of C code."""
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = (
                ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
            )
    return crc


class TestCRC16(unittest.TestCase):
    """Tests for CRC-16-CCITT calculation."""

    def test_empty_data(self):
        """Test CRC of empty data."""
        result = crc16(b"")
        self.assertEqual(result, 0xFFFF)

    def test_known_values(self):
        """Test CRC against known values."""
        # Test with simple data
        result = crc16(b"123456789")
        # CRC-16-CCITT of "123456789" with init 0xFFFF
        self.assertEqual(result, 0x29B1)

    def test_single_byte(self):
        """Test CRC of single byte."""
        result = crc16(b"\x00")
        self.assertIsInstance(result, int)
        self.assertGreaterEqual(result, 0)
        self.assertLessEqual(result, 0xFFFF)

    def test_consistency(self):
        """Test that same input produces same output."""
        data = b"test data for crc"
        result1 = crc16(data)
        result2 = crc16(data)
        self.assertEqual(result1, result2)

    def test_different_data_different_crc(self):
        """Test that different data produces different CRC."""
        result1 = crc16(b"data1")
        result2 = crc16(b"data2")
        self.assertNotEqual(result1, result2)

    def test_binary_data(self):
        """Test CRC with binary data."""
        data = bytes(range(256))
        result = crc16(data)
        self.assertIsInstance(result, int)
        self.assertGreaterEqual(result, 0)
        self.assertLessEqual(result, 0xFFFF)


class TestCrc16IsTheSameCrc(unittest.TestCase):
    """crc16 runs in C (binascii.crc_hqx); it must stay the same CRC."""

    def test_known_vector(self):
        self.assertEqual(crc16(b"123456789"), 0x29B1)

    def test_empty(self):
        self.assertEqual(crc16(b""), 0xFFFF)

    def test_matches_bitwise_reference(self):
        rng = random.Random(1234)
        sizes = list(range(0, 66)) + [rng.randint(66, 4096) for _ in range(60)]
        for n in sizes:
            data = bytes(rng.getrandbits(8) for _ in range(n))
            self.assertEqual(crc16(data), _reference_crc16(data), f"len={n}")

    def test_matches_lookup_table(self):
        """The table kept in utils.crc describes the same CRC."""
        data = bytes(range(256)) * 5
        crc = 0xFFFF
        for byte in data:
            crc = ((crc << 8) ^ CRC16_TABLE[(crc >> 8) ^ byte]) & 0xFFFF
        self.assertEqual(crc16(data), crc)

    def test_update_chains_segments(self):
        rng = random.Random(99)
        data = bytes(rng.getrandbits(8) for _ in range(1000))
        crc = 0xFFFF
        for i in range(0, len(data), 77):
            crc = crc16_update(crc, data[i : i + 77])
        self.assertEqual(crc, crc16(data))

    def test_update_with_arbitrary_start_value(self):
        rng = random.Random(7)
        for _ in range(50):
            start = rng.getrandbits(16)
            data = bytes(rng.getrandbits(8) for _ in range(rng.randint(0, 200)))
            self.assertEqual(crc16_update(start, data), _reference_crc16(data, start))

    def test_accepts_bytearray_and_memoryview(self):
        data = bytes(range(200))
        self.assertEqual(crc16(bytearray(data)), crc16(data))
        self.assertEqual(crc16(memoryview(data)), crc16(data))


if __name__ == "__main__":
    unittest.main()
