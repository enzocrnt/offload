import struct
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from offload import exif
from offload.config import Config, Destination, dumps, load, save
from offload.fakecard import _cr3, build_tiff
from offload.media import MediaFile, camera_name, pair_key
from offload.planner import Renderer, clean, plan

WHEN = datetime(2026, 12, 21, 14, 30, 5)
STAMP = WHEN.strftime("%Y:%m:%d %H:%M:%S")


def jpeg_with(tiff: bytes) -> bytes:
    block = b"Exif\0\0" + tiff
    return b"\xff\xd8" + b"\xff\xe1" + struct.pack(">H", len(block) + 2) + block + b"\xff\xd9"


class ExifTests(unittest.TestCase):
    def test_jpeg(self):
        tiff = build_tiff({exif.MAKE: "Canon", exif.MODEL: "Canon EOS R6"},
                          {exif.DT_ORIGINAL: STAMP, exif.LENS_MODEL: "RF50mm F1.8 STM", exif.ISO: 400})
        info = exif.read_bytes(jpeg_with(tiff))
        self.assertEqual(info["taken"], WHEN)
        self.assertEqual(info["model"], "Canon EOS R6")
        self.assertEqual(info["lens"], "RF50mm F1.8 STM")
        self.assertEqual(info["iso"], 400)

    def test_big_endian_tiff_raw(self):
        tiff = build_tiff({exif.MAKE: "NIKON CORPORATION", exif.MODEL: "NIKON Z 6_2"},
                          {exif.DT_ORIGINAL: STAMP}, big_endian=True)
        info = exif.read_bytes(tiff + b"\0" * 1000)
        self.assertEqual(info["taken"], WHEN)
        self.assertEqual(info["model"], "NIKON Z 6_2")

    def test_cr3_container(self):
        info = exif.read_bytes(_cr3(WHEN, "Canon", "Canon EOS R5", "RF24-70mm", 100, 20_000))
        self.assertEqual(info["taken"], WHEN)
        self.assertEqual(info["model"], "Canon EOS R5")

    def test_garbage_is_harmless(self):
        info = exif.read_bytes(b"II*\x00" + b"\xff" * 64)
        self.assertIsNone(info["taken"])
        self.assertIsNone(exif.parse_datetime("0000:00:00 00:00:00"))

    def test_camera_names(self):
        self.assertEqual(camera_name("Canon", "Canon EOS R6"), "EOS-R6")
        self.assertEqual(camera_name("NIKON CORPORATION", "NIKON Z 6_2"), "Z-6-2")
        self.assertEqual(camera_name("SONY", "ILCE-7M4"), "ILCE-7M4")
        self.assertIsNone(camera_name(None, None))


def mf(rel, taken=WHEN, camera="EOS-R6", kind="photos"):
    ext = Path(rel).suffix[1:].lower()
    return MediaFile(rel=rel, path=Path(rel), size=1, mtime=0, ext=ext, kind=kind, taken=taken, camera=camera)


class NamingTests(unittest.TestCase):
    def test_default_layout_without_shoot_name(self):
        r = Renderer(Config().folder, Config().file)
        self.assertEqual(str(r.relpath(mf("DCIM/100CANON/IMG_0001.CR3"))),
                         "2026/2026-12-21/Photos/20261221-143005_EOS-R6_IMG_0001.CR3")

    def test_raw_files_can_get_their_own_folder(self):
        r = Renderer("{kind}", "{original}", separate_raw=True, kind_folders={"raw": "RAW files"})
        xmp = mf("DCIM/IMG_0001.XMP")
        xmp.is_sidecar, xmp.with_raw = True, True
        raw = mf("DCIM/IMG_0001.CR3")
        raw.is_raw = True
        self.assertEqual([str(r.relpath(f)) for f in (mf("DCIM/IMG_0001.JPG"), raw, xmp)],
                         ["Photos/IMG_0001.JPG", "RAW files/IMG_0001.CR3", "RAW files/IMG_0001.XMP"])

    def test_empty_kind_name_means_no_folder(self):
        r = Renderer("{day:%Y}/{kind}", "{original}", kind_folders={"videos": ""})
        self.assertEqual(str(r.relpath(mf("DCIM/MVI_0001.MP4", kind="videos"))), "2026/MVI_0001.MP4")

    def test_shoot_name_and_unsafe_characters(self):
        r = Renderer(Config().folder, Config().file, shoot='Grad: "Day" 1')
        self.assertEqual(str(r.relpath(mf("DCIM/IMG_0001.JPG"))).split("/")[1], "2026-12-21_Grad- -Day- 1")

    def test_late_night_photos_stay_with_the_event(self):
        r = Renderer(Config().folder, Config().file, day_starts_at=4)
        late = mf("DCIM/IMG_0100.JPG", taken=datetime(2026, 12, 22, 1, 30))
        self.assertTrue(str(r.relpath(late)).startswith("2026/2026-12-21/"))

    def test_collisions_get_numbered(self):
        r = Renderer("{kind}", "{original}")
        items = plan([mf("DCIM/100CANON/IMG_0001.JPG"), mf("DCIM/101CANON/IMG_0001.JPG")], r)
        self.assertEqual([i.rel.name for i in items], ["IMG_0001.JPG", "IMG_0001_2.JPG"])

    def test_numbers_follow_capture_time_and_pairs_share_one(self):
        r = Renderer("", "{shoot}_{seq:04d}", shoot="Grad")
        files = [mf("DCIM/IMG_0002.JPG", taken=datetime(2026, 12, 21, 15)),
                 mf("DCIM/IMG_0001.CR3", taken=datetime(2026, 12, 21, 14)),
                 mf("DCIM/IMG_0001.JPG", taken=datetime(2026, 12, 21, 14))]
        self.assertEqual([str(i.rel) for i in plan(files, r)], ["Grad_0002.JPG", "Grad_0001.CR3", "Grad_0001.JPG"])

    def test_unknown_placeholder(self):
        with self.assertRaises(ValueError):
            Renderer("{nope}", "{original}").relpath(mf("DCIM/IMG_0001.JPG"))

    def test_clean(self):
        self.assertEqual(clean("2026-12-21_"), "2026-12-21")
        self.assertEqual(clean("a__b"), "a_b")

    def test_pairs(self):
        self.assertEqual(pair_key(mf("DCIM/100CANON/IMG_0001.JPG")), pair_key(mf("DCIM/100CANON/IMG_0001.CR3")))
        self.assertEqual(pair_key(mf("PRIVATE/M4ROOT/CLIP/C0001.MP4")), pair_key(mf("PRIVATE/M4ROOT/CLIP/C0001M01.XML")))
        self.assertEqual(pair_key(mf("DCIM/100GOPRO/GX010001.MP4")), pair_key(mf("DCIM/100GOPRO/GL010001.LRV")))


class ConfigTests(unittest.TestCase):
    def test_round_trip_with_drive_paths(self):
        photos, backup = (r"D:\Photos", r"E:\Back'up") if os.name == "nt" else ("/Volumes/SSD/Photos", "/media/kim/Back'up")
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(destinations=[Destination("Photos", Path(photos)),
                                       Destination("Kim's backup", Path(backup), enabled=False)],
                         ntfy_topic="offload-test", min_copies=3, auto_start=False)
            path = save(cfg, Path(tmp) / "offload.toml")
            back = load(path)
            self.assertEqual([(d.name, str(d.path), d.enabled) for d in back.destinations],
                             [("Photos", photos, True), ("Kim's backup", backup, False)])
            self.assertEqual((back.min_copies, back.auto_start, back.ntfy_topic), (3, False, "offload-test"))
            self.assertIn("[[destinations]]", dumps(back))

    def test_old_style_destinations_still_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "offload.toml"
            photos = r"D:\Photos" if os.name == "nt" else "/Volumes/SSD/Photos"
            path.write_text(f"[destinations]\nPhotos = '{photos}'\n", encoding="utf-8")
            self.assertEqual([(d.name, str(d.path), d.enabled) for d in load(path).destinations],
                             [("Photos", photos, True)])

    def test_folder_names_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(separate_raw=True)
            cfg.kind_folders["videos"] = "Clips"
            back = load(save(cfg, Path(tmp) / "offload.toml"))
            self.assertTrue(back.separate_raw)
            self.assertEqual(back.kind_folders, {"photos": "Photos", "raw": "RAW", "videos": "Clips", "audio": "Audio"})


if __name__ == "__main__":
    unittest.main()
