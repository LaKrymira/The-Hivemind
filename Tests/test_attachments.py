"""Offline checks at the boundary between the composer and the engine."""
import base64
import struct
import unittest
import zlib

from attachments import validate_images

# One synthetic 1×1 grayscale JPEG, including quantization and Huffman tables.
JPEG = base64.b64decode(
    "/9j/2wBDAAEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEB"
    "AQEBAQEBAQEBAQEBAQEBAQEBAQEBAQH/wAALCAABAAEBAREA/8QAJgABAAAAAAAA"
    "AAAAAAAAAAAAABABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQAAPwA//9k=")


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def png(width=1, height=1):
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    pixels = zlib.compress(bytes((1 + 4 * width) * height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", pixels) + chunk(b"IEND", b""))


def image(data, mime="image/png"):
    return {"mime": mime, "data": base64.b64encode(data).decode("ascii")}


class ImageAttachments(unittest.TestCase):
    def test_text_only_has_no_attachments(self):
        self.assertEqual(validate_images([]), ())

    def test_only_up_to_four_inline_images(self):
        one = image(png())
        self.assertEqual(validate_images([one] * 4), (one,) * 4)
        for invalid in (None, {}, (), "secret", [one] * 5, [None], [one, {}],
                        [dict(one, path="secret")], [dict(one, name="secret")],
                        [dict(one, mime="image/svg+xml")], [dict(one, mime=[])],
                        [dict(one, data=123)]):
            with self.subTest(value=invalid):
                with self.assertRaisesRegex(ValueError, "图片") as error:
                    validate_images(invalid)
                self.assertNotIn("secret", str(error.exception))
                self.assertNotIn(one["data"], str(error.exception))

    def test_requires_canonical_base64_without_data_url_or_whitespace(self):
        encoded = image(JPEG, "image/jpeg")["data"]
        # The last two spellings of the final byte, "k=" and "l=", decode
        # identically, but only "k=" has zero padding bits.
        for data in ("", "秘密", "data:image/jpeg;base64," + encoded, encoded + "\n",
                     encoded + "=", encoded.rstrip("="), encoded[:-2] + "l="):
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, "图片"):
                validate_images([dict(mime="image/jpeg", data=data)])

    def test_decoded_byte_limit_is_inclusive(self):
        raw = png()
        # A legal ancillary chunk makes the exact boundary independent of zlib versions.
        def padded(size):
            text = b"Test\0".ljust(size - len(raw) - 12, b"x")
            return image(raw[:-12] + chunk(b"tEXt", text) + raw[-12:])
        limit = padded(300_000)
        self.assertEqual(validate_images([limit]), (limit,))
        with self.assertRaisesRegex(ValueError, "图片"):
            validate_images([padded(300_001)])

    def test_png_must_match_declared_dimensions_and_chunk_checksums(self):
        for size in ((2048, 1), (1, 2048)):
            valid = image(png(*size))
            self.assertEqual(validate_images([valid]), (valid,))
        raw = png()
        header, end = raw[:33], raw[-12:]
        for data in (png(0), png(1, 0), png(2049), png(1, 2049),
                     b"<svg/>", raw[:8], raw[:-1], raw + raw, raw + b"private",
                     header + end, header + raw[8:], raw[:-13] + bytes([raw[-13] ^ 1]) + end,
                     header + chunk(b"IDAT", b"broken") + end,
                     header + chunk(b"IDAT", zlib.compress(bytes(10000))) + end,
                     header + chunk(b"IDAT", zlib.compress(bytes(5)) * 2) + end):
            with self.subTest(length=len(data)), self.assertRaisesRegex(ValueError, "图片"):
                validate_images([image(data)])

    def test_browser_png_may_split_the_pixel_stream_across_multiple_chunks(self):
        raw = png()
        data = raw[41:-16]
        split = raw[:33] + chunk(b"IDAT", data[:2]) + chunk(b"IDAT", data[2:]) + raw[-12:]
        valid = image(split)
        self.assertEqual(validate_images([valid]), (valid,))

    def test_mixed_images_keep_order_and_must_match_their_mime(self):
        first, second = image(JPEG, "image/jpeg"), image(png())
        result = validate_images([first, second])
        self.assertEqual(result, (first, second))
        first["data"] = ""
        self.assertEqual(result[0], image(JPEG, "image/jpeg"))
        for invalid in (image(JPEG), image(png(), "image/jpeg")):
            with self.assertRaisesRegex(ValueError, "图片"):
                validate_images([second, invalid])

    def test_jpeg_requires_tables_frame_dimensions_scan_and_a_single_end(self):
        frame = JPEG.index(b"\xff\xc0")
        scan = JPEG.index(b"\xff\xda")
        for raw in (b"", b"\xff\xd8\xff\xd9", JPEG[:frame] + JPEG[scan:],
                    JPEG[:2] + JPEG[frame:], JPEG[:scan] + JPEG[-2:],
                    JPEG[:4] + b"\xff\xff" + JPEG[6:],
                    JPEG[:frame+5] + b"\x00\x00" + JPEG[frame+7:],
                    JPEG[:frame+7] + b"\x08\x01" + JPEG[frame+9:],
                    JPEG[:-3] + JPEG[-2:], JPEG[:-1], JPEG + JPEG, JPEG + b"private"):
            with self.subTest(length=len(raw)), self.assertRaisesRegex(ValueError, "图片"):
                validate_images([image(raw, "image/jpeg")])
