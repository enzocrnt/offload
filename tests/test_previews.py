import io
import struct
import time
import unittest

from offload import thumbs
from offload.cards import card_for_path
from offload.config import Config, Destination
from offload.fakecard import make_fake_card
from offload.job import Job
from tests.test_copy_and_jobs import Temp

try:
    from PIL import Image
except ImportError:
    Image = None


def small_jpeg(w=64, h=48) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 80, 40)).save(buf, "JPEG")
    return buf.getvalue()


def jpeg_with_exif_thumb(thumb: bytes) -> bytes:
    e = "<"
    ifd0 = struct.pack(e + "H", 1) + struct.pack(e + "HH", 0x010F, 2) + struct.pack(e + "I", 4) + b"Abc\0"
    ifd1_at = 8 + len(ifd0) + 4
    ifd0 += struct.pack(e + "I", ifd1_at)
    thumb_at = ifd1_at + 2 + 2 * 12 + 4
    ifd1 = (struct.pack(e + "H", 2) + struct.pack(e + "HHII", 0x0201, 4, 1, thumb_at)
            + struct.pack(e + "HHII", 0x0202, 4, 1, len(thumb)) + struct.pack(e + "I", 0))
    block = b"Exif\0\0" + b"II*\0" + struct.pack(e + "I", 8) + ifd0 + ifd1 + thumb
    return b"\xff\xd8\xff\xe1" + struct.pack(">H", len(block) + 2) + block + b"\xff\xd9"


def wait_for(tid: str, seconds: float = 20) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if thumbs.has(tid):
            return True
        time.sleep(0.05)
    return False


class PreviewTests(Temp):
    def test_exif_thumbnail_is_found(self):
        thumb = b"\xff\xd8" + b"tiny preview" + b"\xff\xd9"
        self.assertEqual(thumbs.exif_thumbnail(jpeg_with_exif_thumb(thumb)), thumb)
        self.assertIsNone(thumbs.exif_thumbnail(b"\xff\xd8\xff\xd9"))

    @unittest.skipUnless(Image, "needs Pillow")
    def test_jpeg_size_and_previews_hidden_in_raw_files(self):
        big, small = small_jpeg(640, 480), small_jpeg(160, 120)
        self.assertEqual(thumbs.jpeg_size(big), (640, 480))
        raw = b"II*\0" + b"\0" * 500 + small + b"\0" * 300 + big + b"\0" * 100
        found = thumbs.embedded_jpegs(raw)
        self.assertEqual([(w, h) for w, h, _ in found], [(640, 480), (160, 120)])
        src = self.tmp / "IMG_0001.CR2"
        src.write_bytes(raw)
        self.assertTrue(thumbs.make("a" * 16, src, "cr2", "photos"))
        with Image.open(thumbs.path_for("a" * 16)) as img:
            self.assertEqual(img.size, (640, 480))

    @unittest.skipUnless(Image, "needs Pillow")
    def test_big_photo_is_scaled_down(self):
        src = self.tmp / "IMG_0002.JPG"
        src.write_bytes(small_jpeg(3000, 2000))
        self.assertTrue(thumbs.make("b" * 16, src, "jpg", "photos"))
        with Image.open(thumbs.path_for("b" * 16)) as img:
            self.assertEqual(max(img.size), thumbs.SIZE)

    def test_offload_makes_previews_of_each_shot(self):
        card = card_for_path(make_fake_card(self.tmp / "EOS_DIGITAL", photos=2, raw_mb=0.2, videos=1))
        cfg = Config(destinations=[Destination("Photos", self.tmp / "A")], min_copies=1)
        job = Job(card, cfg, previews=True).run()
        recent = job.snapshot()["recent"]
        self.assertEqual([(e["kind"], e["files"]) for e in recent],
                         [("photos", ["CR3", "JPG"]), ("photos", ["CR3", "JPG"]), ("videos", ["MP4"])])
        self.assertTrue(all(e["thumb"] for e in recent))
        self.assertEqual(recent[0]["info"]["camera"], "EOS-R6")
        if Image:
            self.assertTrue(wait_for(recent[0]["thumb"]))
        if thumbs.capabilities()["videos"]:
            self.assertTrue(wait_for(recent[-1]["thumb"]))


if __name__ == "__main__":
    unittest.main()
